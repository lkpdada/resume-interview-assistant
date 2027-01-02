"""模拟面试引擎（成员 2 维护）：开场→提问→追问→反馈→复盘。

设计要点：
- 所有公共函数返回 contracts.Envelope 四字段字典，不把 SDK 异常抛给界面；
- 模型调用统一走 LLMClient.chat_json，并按 Pydantic schema 二次校验；
- 主问题数量由 InterviewState.question_count 控制（3–8），追问追加为
  kind="follow_up" 的 QuestionItem，每个主问题最多追问 MAX_FOLLOW_UPS_PER_MAIN 次；
- 即时反馈在每题回答后生成；结束后统一反馈在完成时一次性生成；
- 分数由本模块按维度权重计算，模型只填维度分和文字分析，避免总分与分项不一致；
- 会话记录可自动保存到 data/sessions/（F8），保存失败时返回统一错误信封。

接口约定：
    start_interview(job_profile, resume, ...) -> Envelope
    submit_answer(record, answer, ...) -> Envelope
    finish_interview(record, ...) / generate_report(record, ...) -> Envelope
    InterviewEngine(...).start()/submit()/finish() 支持按 session_id 读写会话。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, Field, ValidationError

from src.contracts import (
    EnvelopeDict,
    ErrorCode,
    EvaluationReport,
    FeedbackMode,
    QuestionFeedback,
    QuestionItem,
    SessionRecord,
    fail,
    ok,
)
from src.history_store import (
    create_session_record,
    load_session,
    save_session,
)
from src.prompts import (
    CURRENT_VERSION,
    build_feedback_messages,
    build_next_question_messages,
    build_opening_messages,
    build_report_messages,
    get_template,
)
from src.safety import guard_input, guard_model_output

# 四个评分维度与权重：权重之和为 1，总分由维度分加权后取一位小数。
DIMENSIONS: tuple[str, ...] = ("岗位匹配", "表达逻辑", "专业能力", "真实性与证据")
DIMENSION_WEIGHTS: dict[str, float] = {
    "岗位匹配": 0.35,
    "表达逻辑": 0.25,
    "专业能力": 0.30,
    "真实性与证据": 0.10,
}
MAX_FOLLOW_UPS_PER_MAIN = 1

_DIMENSION_FIELDS = {
    "job_match": "岗位匹配",
    "expression_logic": "表达逻辑",
    "professional_skill": "专业能力",
    "authenticity_evidence": "真实性与证据",
}
_FOCUS_ALIASES = {key: value for key, value in _DIMENSION_FIELDS.items()}

SchemaT = TypeVar("SchemaT", bound=BaseModel)


# ---------------------------------------------------------------------------
# 模型输出 schema（与 prompts.py 中约定的 JSON 字段一致）
# ---------------------------------------------------------------------------


class _InterviewerOut(BaseModel):
    opening: str = ""
    should_follow_up: bool = False
    reason: str = ""
    question: str = Field(min_length=1)
    focus_dimension: str = ""


class _DimensionScoresOut(BaseModel):
    job_match: float = Field(ge=0, le=100)
    expression_logic: float = Field(ge=0, le=100)
    professional_skill: float = Field(ge=0, le=100)
    authenticity_evidence: float = Field(ge=0, le=100)


class _FeedbackOut(BaseModel):
    comment: str = Field(min_length=1)
    dimension_scores: _DimensionScoresOut
    rubric_reasons: list[str] = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)
    suggested_answer: str | None = None
    confidence: Literal["high", "medium", "low"] = "medium"


class _ReportOut(BaseModel):
    summary: str = ""
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    actionable_advice: list[str] = Field(default_factory=list)
    insufficient_info: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------


def _clean_list(items: Sequence[Any]) -> list[str]:
    cleaned: list[str] = []
    for item in items:
        text = str(item).strip()
        if text:
            cleaned.append(text)
    return cleaned


def _normalise_focus(value: str) -> str:
    text = str(value or "").strip()
    if text in DIMENSIONS:
        return text
    return _FOCUS_ALIASES.get(text, "")


def _coerce_record(record: SessionRecord | Mapping[str, Any]) -> SessionRecord:
    if isinstance(record, SessionRecord):
        return record
    if isinstance(record, Mapping):
        return SessionRecord.model_validate(dict(record))
    raise TypeError("record 必须是 SessionRecord 或字典")


def _default_client() -> Any:
    from src.llm_client import LLMClient

    return LLMClient()


def _check_prompt_version(version: str) -> EnvelopeDict | None:
    try:
        for role in ("interviewer", "evaluator", "coach"):
            get_template(role, version)
    except KeyError:
        return fail(
            ErrorCode.CONFIG_ERROR,
            f"Prompt 版本 {version} 不存在，请检查 src/prompts.py。",
        )
    return None


def _resolve_prompt_version(
    record: SessionRecord, requested: str | None
) -> tuple[str | None, EnvelopeDict | None]:
    """确定本次调用使用的 Prompt 版本。

    - 会话已写入 prompt_version 时，以会话固定值为准；
    - 调用方不传版本（None）时沿用会话版本，绝不静默切到 CURRENT_VERSION；
    - 调用方显式传入不同版本时返回 CONFIG_ERROR，避免对照实验和历史标注失真；
    - 旧会话缺少该字段时，才回退到调用方版本或 CURRENT_VERSION。
    """

    if requested is not None:
        error = _check_prompt_version(str(requested))
        if error is not None:
            return None, error

    stored = getattr(record.interview_state, "prompt_version", None)
    stored_text = str(stored).strip() if stored is not None else ""
    if stored_text:
        error = _check_prompt_version(stored_text)
        if error is not None:
            return None, error
        if requested is not None and str(requested) != stored_text:
            return None, fail(
                ErrorCode.CONFIG_ERROR,
                f"Prompt 版本不一致：会话已固定为 {stored_text}，"
                f"调用方传入 {requested}。请沿用会话版本或不传版本参数。",
            )
        return stored_text, None

    resolved = str(requested) if requested is not None else CURRENT_VERSION
    error = _check_prompt_version(resolved)
    if error is not None:
        return None, error
    return resolved, None


def _model_json(
    client: Any,
    messages: Sequence[Mapping[str, str]],
    schema: type[SchemaT],
    *,
    temperature: float = 0.2,
) -> tuple[SchemaT | None, EnvelopeDict | None]:
    """调用 chat_json 并做错误归一化与 schema 二次校验。"""

    try:
        raw = client.chat_json(messages, schema=schema, temperature=temperature)
    except Exception:  # noqa: BLE001 - 边界统一转为可读错误，不暴露内部异常
        return None, fail(
            ErrorCode.INTERNAL_ERROR, "面试引擎调用模型失败，请稍后重试或联系组长。"
        )
    if not isinstance(raw, Mapping):
        return None, fail(ErrorCode.INTERNAL_ERROR, "模型调用返回结构异常。")
    if raw.get("state") != "success":
        code_value = raw.get("error_code")
        try:
            code = ErrorCode(str(code_value))
        except ValueError:
            code = ErrorCode.INTERNAL_ERROR
        message = str(raw.get("message") or "").strip() or "模型调用失败，请稍后重试。"
        return None, fail(code, message)

    data = raw.get("data")
    content = data.get("content") if isinstance(data, Mapping) else None
    try:
        parsed = schema.model_validate(content)
    except (ValidationError, TypeError):
        return None, fail(
            ErrorCode.INVALID_MODEL_OUTPUT,
            f"模型返回的 JSON 不符合 {schema.__name__} 约定字段，请重试或检查 Prompt。",
        )
    protected_texts = [
        str(message.get("content", ""))
        for message in messages
        if message.get("role") == "system"
    ]
    output_guard = guard_model_output(
        parsed.model_dump(mode="json"), protected_texts=protected_texts
    )
    if output_guard.blocked:
        return None, output_guard.to_error_envelope()
    return parsed, None


def _question_id(questions: Sequence[QuestionItem]) -> str:
    existing = {item.question_id for item in questions}
    index = len(questions) + 1
    while f"q{index}" in existing:
        index += 1
    return f"q{index}"


def _root_question_id(
    question: QuestionItem, lookup: Mapping[str, QuestionItem]
) -> str:
    """返回当前问题所属的主问题编号，用于统计追问预算。"""

    node = question
    seen: set[str] = set()
    while node.kind == "follow_up" and node.parent_question_id:
        if node.question_id in seen:
            break
        seen.add(node.question_id)
        parent = lookup.get(node.parent_question_id)
        if parent is None:
            break
        node = parent
    return node.question_id


def _save_or_error(
    record: SessionRecord,
    *,
    sessions_dir: Path | str | None,
    save: bool,
) -> EnvelopeDict | None:
    if not save:
        return None
    result = save_session(record, sessions_dir=sessions_dir, overwrite=True)
    if result.get("state") == "success":
        return None
    return result


def _public_record(record: SessionRecord) -> dict[str, Any]:
    return record.model_dump(mode="json")


# ---------------------------------------------------------------------------
# 开始面试
# ---------------------------------------------------------------------------


def start_interview(
    job_profile: str,
    resume: str,
    *,
    feedback_mode: str = "immediate",
    question_count: int = 5,
    resume_points: Sequence[str] = (),
    session_id: str | None = None,
    client: Any | None = None,
    sessions_dir: Path | str | None = None,
    save: bool = True,
    prompt_version: str | None = None,
) -> EnvelopeDict:
    """创建会话，生成开场白和第一个主问题。

    成功时 data 包含 session_id、record、opening、question、completed=False。
    prompt_version 不传时使用 CURRENT_VERSION；开始后版本写入会话并固定下来。
    """

    resolved_version = (
        str(prompt_version) if prompt_version is not None else CURRENT_VERSION
    )
    version_error = _check_prompt_version(resolved_version)
    if version_error is not None:
        return version_error

    safety_notice = ""
    if isinstance(job_profile, str):
        profile_guard = guard_input(job_profile, field="job_profile")
        if profile_guard.blocked:
            return profile_guard.to_error_envelope()
        if profile_guard.redacted:
            safety_notice = profile_guard.message
        job_profile = profile_guard.text
    if isinstance(resume, str):
        resume_guard = guard_input(resume, field="resume")
        if resume_guard.blocked:
            return resume_guard.to_error_envelope()
        if resume_guard.redacted:
            safety_notice = resume_guard.message
        resume = resume_guard.text
    try:
        raw_points = list(resume_points)
    except TypeError:
        raw_points = resume_points
    if isinstance(raw_points, list):
        checked_points: list[Any] = []
        for index, point in enumerate(raw_points):
            if isinstance(point, str):
                point_guard = guard_input(point, field=f"resume_points[{index}]")
                if point_guard.blocked:
                    return point_guard.to_error_envelope()
                if point_guard.redacted:
                    safety_notice = point_guard.message
                checked_points.append(point_guard.text)
            else:
                checked_points.append(point)
        resume_points = checked_points

    try:
        record = create_session_record(
            job_profile=job_profile,
            resume=resume,
            feedback_mode=feedback_mode,
            question_count=question_count,
            resume_points=list(resume_points),
            session_id=session_id,
        )
    except (ValidationError, TypeError, ValueError):
        return fail(
            ErrorCode.INPUT_INVALID,
            "面试参数无效：请检查岗位描述、简历、反馈模式、题目数量（3–8）或会话 ID。",
        )

    state = record.interview_state
    messages = build_opening_messages(
        job_profile=record.job_profile_snapshot,
        resume=record.resume_snapshot,
        question_count=state.question_count,
        feedback_mode=state.feedback_mode.value,
        resume_points=state.resume_points,
        version=resolved_version,
    )
    client_obj = client or _default_client()
    output, error = _model_json(client_obj, messages, _InterviewerOut)
    if error is not None:
        return error
    assert output is not None

    opening = output.opening.strip()
    if not opening:
        return fail(
            ErrorCode.INVALID_MODEL_OUTPUT,
            "模型没有返回有效的开场白，请重试或调整 Prompt。",
        )
    question_text = output.question.strip()
    if not question_text:
        return fail(
            ErrorCode.INVALID_MODEL_OUTPUT,
            "模型没有返回有效的面试问题，请重试或调整 Prompt。",
        )

    question = QuestionItem(
        question_id="q1",
        text=question_text,
        kind="main",
        parent_question_id=None,
        focus_dimension=_normalise_focus(output.focus_dimension),
        reason="",
    )
    state.status = "interviewing"
    state.questions = [question]
    state.current_index = 0
    state.answers = []
    state.scores = []
    state.report_ref = None
    state.error = None
    # InterviewState 允许扩展字段，前端可按需渲染开场白与 Prompt 版本。
    state.opening_message = opening
    state.prompt_version = resolved_version
    record.display_status = "in_progress"

    save_error = _save_or_error(record, sessions_dir=sessions_dir, save=save)
    if save_error is not None:
        return save_error
    return ok(
        {
            "session_id": record.record_id,
            "record": _public_record(record),
            "opening": opening,
            "question": question.model_dump(mode="json"),
            "completed": False,
        },
        message=safety_notice or "ok",
    )


# ---------------------------------------------------------------------------
# 逐题反馈
# ---------------------------------------------------------------------------


def _generate_feedback(
    record: SessionRecord,
    question: QuestionItem,
    answer: str,
    client: Any,
    prompt_version: str,
) -> tuple[QuestionFeedback | None, EnvelopeDict | None]:
    state = record.interview_state
    messages = build_feedback_messages(
        job_profile=record.job_profile_snapshot,
        resume=record.resume_snapshot,
        question=question.text,
        answer=answer,
        version=prompt_version,
    )
    output, error = _model_json(client, messages, _FeedbackOut)
    if error is not None:
        return None, error
    assert output is not None

    dimension_scores = {
        label: round(float(getattr(output.dimension_scores, key)), 1)
        for key, label in _DIMENSION_FIELDS.items()
    }
    total = round(
        sum(dimension_scores[name] * weight for name, weight in DIMENSION_WEIGHTS.items()),
        1,
    )
    suggested = output.suggested_answer
    suggested_text = suggested.strip() if isinstance(suggested, str) else None
    if suggested_text == "":
        suggested_text = None
    try:
        feedback = QuestionFeedback(
            question_id=question.question_id,
            comment=output.comment.strip(),
            score=min(100.0, max(0.0, total)),
            dimension_scores=dimension_scores,
            rubric_reasons=_clean_list(output.rubric_reasons),
            evidence=_clean_list(output.evidence),
            suggested_answer=suggested_text,
            confidence=output.confidence,
            prompt_version=prompt_version,
        )
    except ValidationError:
        return None, fail(
            ErrorCode.INVALID_MODEL_OUTPUT,
            "模型返回的逐题反馈缺少有效评分理由或评语，请重试。",
        )
    # 记录所属会话与岗位快照，方便复盘时追溯。
    feedback.session_id = state.session_id
    return feedback, None


# ---------------------------------------------------------------------------
# 下一问：追问或主问题
# ---------------------------------------------------------------------------


def _next_question(
    record: SessionRecord,
    current_question: QuestionItem,
    client: Any,
    prompt_version: str,
) -> tuple[QuestionItem | None, EnvelopeDict | None]:
    state = record.interview_state
    questions = list(state.questions)
    lookup = {item.question_id: item for item in questions}
    main_asked = sum(1 for item in questions if item.kind == "main")
    root_id = _root_question_id(current_question, lookup)
    follow_up_count = sum(
        1
        for item in questions
        if item.kind == "follow_up" and _root_question_id(item, lookup) == root_id
    )
    follow_up_allowed = follow_up_count < MAX_FOLLOW_UPS_PER_MAIN
    if main_asked >= state.question_count and not follow_up_allowed:
        return None, None

    messages = build_next_question_messages(
        job_profile=record.job_profile_snapshot,
        resume=record.resume_snapshot,
        questions=[item.model_dump(mode="json") for item in questions],
        answers=state.answers,
        current_question_id=current_question.question_id,
        question_count=state.question_count,
        main_asked=main_asked,
        follow_up_allowed=follow_up_allowed,
        follow_up_count=follow_up_count,
        max_follow_ups_per_main=MAX_FOLLOW_UPS_PER_MAIN,
        feedback_mode=state.feedback_mode.value,
        resume_points=state.resume_points,
        version=prompt_version,
    )
    output, error = _model_json(client, messages, _InterviewerOut)
    if error is not None:
        return None, error
    assert output is not None

    question_text = output.question.strip()
    if not question_text:
        return None, fail(
            ErrorCode.INVALID_MODEL_OUTPUT,
            "模型没有返回有效的下一问题，请重试或调整 Prompt。",
        )

    if output.should_follow_up and follow_up_allowed:
        kind = "follow_up"
        parent_id = current_question.question_id
    elif main_asked < state.question_count:
        kind = "main"
        parent_id = None
    else:
        return None, None

    next_item = QuestionItem(
        question_id=_question_id(questions),
        text=question_text,
        kind=kind,
        parent_question_id=parent_id,
        focus_dimension=_normalise_focus(output.focus_dimension),
        reason=output.reason.strip(),
    )
    return next_item, None


# ---------------------------------------------------------------------------
# 综合报告
# ---------------------------------------------------------------------------


def _empty_report(prompt_version: str) -> EvaluationReport:
    return EvaluationReport(
        total_score=None,
        dimension_scores={name: None for name in DIMENSIONS},
        strengths=[],
        gaps=["尚未完成任何作答，无法判断具体表现。"],
        evidence_refs=[],
        actionable_advice=["先完成至少一道问题，再生成复盘报告。"],
        insufficient_info=["尚无有效回答，未计算总分与维度分。"],
        summary="本场面试没有可评估的回答。",
        prompt_version=prompt_version,
    )


def _generate_report(
    record: SessionRecord,
    feedbacks: Sequence[QuestionFeedback],
    client: Any,
    prompt_version: str,
) -> tuple[EvaluationReport | None, EnvelopeDict | None]:
    state = record.interview_state
    answers = list(state.answers)
    questions = list(state.questions)
    if not answers:
        return _empty_report(prompt_version), None

    qa_pairs = [
        {
            "question_id": questions[index].question_id,
            "question": questions[index].text,
            "answer": answers[index],
        }
        for index in range(min(len(answers), len(questions)))
    ]

    dimension_scores: dict[str, float | None] = {}
    for name in DIMENSIONS:
        values = [
            float(feedback.dimension_scores[name])
            for feedback in feedbacks
            if isinstance(feedback.dimension_scores.get(name), (int, float))
        ]
        dimension_scores[name] = (
            round(sum(values) / len(values), 1) if values else None
        )
    scored = [feedback.score for feedback in feedbacks if feedback.score is not None]
    total_score = round(sum(scored) / len(scored), 1) if scored else None

    messages = build_report_messages(
        job_profile=record.job_profile_snapshot,
        resume=record.resume_snapshot,
        qa_pairs=qa_pairs,
        feedbacks=[feedback.model_dump(mode="json") for feedback in feedbacks],
        total_score=total_score,
        dimension_scores=dimension_scores,
        version=prompt_version,
    )
    output, error = _model_json(client, messages, _ReportOut)
    if error is not None:
        return None, error
    assert output is not None

    insufficient_info = _clean_list(output.insufficient_info)
    if total_score is None and not insufficient_info:
        insufficient_info = ["有效评分不足，未生成总分。"]
    report = EvaluationReport(
        total_score=total_score,
        dimension_scores=dimension_scores,
        strengths=_clean_list(output.strengths),
        gaps=_clean_list(output.gaps),
        evidence_refs=[item.question_id for item in feedbacks],
        actionable_advice=_clean_list(output.actionable_advice),
        insufficient_info=insufficient_info,
        summary=output.summary.strip(),
        prompt_version=prompt_version,
    )
    return report, None


def _finalize(
    record: SessionRecord,
    client: Any,
    prompt_version: str,
) -> tuple[EvaluationReport | None, EnvelopeDict | None]:
    """生成缺失的逐题反馈与综合报告，并写入 record（不落盘）。"""

    state = record.interview_state
    questions = list(state.questions)
    answers = list(state.answers)

    by_id = {feedback.question_id: feedback for feedback in record.question_feedbacks}
    for index in range(min(len(questions), len(answers))):
        question = questions[index]
        if question.question_id not in by_id:
            feedback, error = _generate_feedback(
                record, question, answers[index], client, prompt_version
            )
            if error is not None:
                return None, error
            assert feedback is not None
            by_id[question.question_id] = feedback

    ordered: list[QuestionFeedback] = []
    answered_ids: set[str] = set()
    for question in questions[: len(answers)]:
        feedback = by_id.get(question.question_id)
        if feedback is not None:
            ordered.append(feedback)
            answered_ids.add(question.question_id)
    # 保留调用方可能追加的额外反馈（例如迁移旧数据），避免静默丢弃。
    ordered.extend(
        feedback for qid, feedback in by_id.items() if qid not in answered_ids
    )
    record.question_feedbacks = ordered
    record.interview_state.scores = [
        by_id[question.question_id].score
        if question.question_id in by_id
        else None
        for question in questions[: len(answers)]
    ]

    report, error = _generate_report(record, ordered, client, prompt_version)
    if error is not None:
        return None, error
    assert report is not None
    record.evaluation_report = report
    record.interview_state.status = "completed"
    record.interview_state.report_ref = record.record_id
    record.interview_state.error = None
    record.display_status = "completed"
    return report, None


# ---------------------------------------------------------------------------
# 提交回答
# ---------------------------------------------------------------------------


def submit_answer(
    record: SessionRecord | Mapping[str, Any],
    answer: str,
    *,
    client: Any | None = None,
    sessions_dir: Path | str | None = None,
    save: bool = True,
    prompt_version: str | None = None,
) -> EnvelopeDict:
    """记录当前问题的回答，生成即时反馈与下一问；最后一题自动收尾。

    成功时 data 包含 record、feedback（即时模式下为当前题反馈，否则 None）、
    question（下一问，结束为 None）、completed、report（结束时有值）。
    prompt_version 默认沿用会话固定版本；显式传入不同版本会返回 CONFIG_ERROR。
    任何模型调用失败都不会写入部分状态，调用方可安全重试同一回答。
    """

    try:
        original = _coerce_record(record)
    except (ValidationError, TypeError, ValueError):
        return fail(ErrorCode.INPUT_INVALID, "会话记录不符合契约，无法提交回答。")

    resolved_version, version_error = _resolve_prompt_version(original, prompt_version)
    if version_error is not None:
        return version_error
    assert resolved_version is not None
    if not isinstance(answer, str) or not answer.strip():
        return fail(ErrorCode.INPUT_INVALID, "回答不能为空，请输入你的作答内容。")

    answer_guard = guard_input(answer, field="answer")
    if answer_guard.blocked:
        return answer_guard.to_error_envelope()

    working = original.model_copy(deep=True)
    state = working.interview_state
    state.prompt_version = resolved_version
    if state.status == "completed":
        return fail(ErrorCode.INPUT_INVALID, "本场面试已完成，请查看评估报告。")
    if state.status != "interviewing":
        return fail(ErrorCode.INPUT_INVALID, "面试尚未开始或当前状态无法提交回答。")
    if state.current_index >= len(state.questions):
        return fail(ErrorCode.INPUT_INVALID, "当前没有待回答的问题。")
    if len(state.answers) != state.current_index:
        return fail(
            ErrorCode.INPUT_INVALID,
            "会话状态不一致：回答数量与当前题号不匹配，请重新载入会话。",
        )

    current_question = state.questions[state.current_index]
    answer_text = answer_guard.text.strip()
    state.answers.append(answer_text)
    state.scores.append(None)
    client_obj = client or _default_client()

    current_feedback: QuestionFeedback | None = None
    if state.feedback_mode == FeedbackMode.IMMEDIATE:
        feedback, error = _generate_feedback(
            working,
            current_question,
            answer_text,
            client_obj,
            resolved_version,
        )
        if error is not None:
            return error
        assert feedback is not None
        working.question_feedbacks.append(feedback)
        state.scores[state.current_index] = feedback.score
        current_feedback = feedback

    next_question, error = _next_question(
        working, current_question, client_obj, resolved_version
    )
    if error is not None:
        return error

    report: EvaluationReport | None = None
    if next_question is not None:
        state.questions.append(next_question)
        state.current_index = len(state.questions) - 1
        state.status = "interviewing"
    else:
        report, error = _finalize(working, client_obj, resolved_version)
        if error is not None:
            return error

    save_error = _save_or_error(working, sessions_dir=sessions_dir, save=save)
    if save_error is not None:
        return save_error

    return ok(
        {
            "session_id": working.record_id,
            "record": _public_record(working),
            "feedback": (
                current_feedback.model_dump(mode="json")
                if current_feedback is not None
                else None
            ),
            "question": (
                next_question.model_dump(mode="json")
                if next_question is not None
                else None
            ),
            "completed": working.interview_state.status == "completed",
            "report": (
                working.evaluation_report.model_dump(mode="json")
                if working.evaluation_report is not None
                else None
            ),
        },
        message=answer_guard.message if answer_guard.redacted else "ok",
    )


# ---------------------------------------------------------------------------
# 结束面试 / 生成报告
# ---------------------------------------------------------------------------


def finish_interview(
    record: SessionRecord | Mapping[str, Any],
    *,
    client: Any | None = None,
    sessions_dir: Path | str | None = None,
    save: bool = True,
    prompt_version: str | None = None,
) -> EnvelopeDict:
    """结束面试并返回综合报告；可提前结束，未作答部分会写入信息不足说明。

    prompt_version 默认沿用会话固定版本；显式传入不同版本会返回 CONFIG_ERROR。
    """

    try:
        original = _coerce_record(record)
    except (ValidationError, TypeError, ValueError):
        return fail(ErrorCode.INPUT_INVALID, "会话记录不符合契约，无法生成报告。")

    resolved_version, version_error = _resolve_prompt_version(original, prompt_version)
    if version_error is not None:
        return version_error
    assert resolved_version is not None

    if (
        original.interview_state.status == "completed"
        and original.evaluation_report is not None
    ):
        return ok(
            {
                "session_id": original.record_id,
                "record": _public_record(original),
                "report": original.evaluation_report.model_dump(mode="json"),
                "question": None,
                "completed": True,
            }
        )

    working = original.model_copy(deep=True)
    working.interview_state.prompt_version = resolved_version
    client_obj = client or _default_client()
    report, error = _finalize(working, client_obj, resolved_version)
    if error is not None:
        return error
    save_error = _save_or_error(working, sessions_dir=sessions_dir, save=save)
    if save_error is not None:
        return save_error

    assert report is not None
    return ok(
        {
            "session_id": working.record_id,
            "record": _public_record(working),
            "report": report.model_dump(mode="json"),
            "question": None,
            "completed": True,
        }
    )


def generate_report(
    record: SessionRecord | Mapping[str, Any], **kwargs: Any
) -> EnvelopeDict:
    """finish_interview 的语义别名，供界面按“生成报告”动作调用。"""

    return finish_interview(record, **kwargs)


# ---------------------------------------------------------------------------
# 有状态封装：可按 session_id 读写 F8 会话文件
# ---------------------------------------------------------------------------


class InterviewEngine:
    """便捷封装；适合界面层按 session_id 连续调用。

    也可以直接使用模块级函数并自行持有 SessionRecord 字典。
    """

    def __init__(
        self,
        client: Any | None = None,
        *,
        sessions_dir: Path | str | None = None,
        save: bool = True,
        prompt_version: str | None = None,
    ) -> None:
        self.client = client
        self.sessions_dir = sessions_dir
        self.save = save
        self.prompt_version = prompt_version

    def start(
        self,
        job_profile: str,
        resume: str,
        *,
        feedback_mode: str = "immediate",
        question_count: int = 5,
        resume_points: Sequence[str] = (),
        session_id: str | None = None,
    ) -> EnvelopeDict:
        return start_interview(
            job_profile,
            resume,
            feedback_mode=feedback_mode,
            question_count=question_count,
            resume_points=resume_points,
            session_id=session_id,
            client=self.client,
            sessions_dir=self.sessions_dir,
            save=self.save,
            prompt_version=self.prompt_version,
        )

    def _resolve(
        self, record_or_id: SessionRecord | Mapping[str, Any] | str
    ) -> tuple[SessionRecord | Mapping[str, Any] | None, EnvelopeDict | None]:
        if isinstance(record_or_id, str):
            loaded = load_session(record_or_id, sessions_dir=self.sessions_dir)
            if loaded.get("state") != "success":
                return None, loaded
            return loaded["data"]["record"], None
        return record_or_id, None

    def submit(
        self, record_or_id: SessionRecord | Mapping[str, Any] | str, answer: str
    ) -> EnvelopeDict:
        record, error = self._resolve(record_or_id)
        if error is not None:
            return error
        assert record is not None
        return submit_answer(
            record,
            answer,
            client=self.client,
            sessions_dir=self.sessions_dir,
            save=self.save,
            prompt_version=self.prompt_version,
        )

    def finish(
        self, record_or_id: SessionRecord | Mapping[str, Any] | str
    ) -> EnvelopeDict:
        record, error = self._resolve(record_or_id)
        if error is not None:
            return error
        assert record is not None
        return finish_interview(
            record,
            client=self.client,
            sessions_dir=self.sessions_dir,
            save=self.save,
            prompt_version=self.prompt_version,
        )

    def load(self, session_id: str) -> EnvelopeDict:
        """读取会话并返回统一信封（与 history_store.load_session 一致）。"""

        return load_session(session_id, sessions_dir=self.sessions_dir)


__all__ = [
    "DIMENSIONS",
    "DIMENSION_WEIGHTS",
    "MAX_FOLLOW_UPS_PER_MAIN",
    "InterviewEngine",
    "finish_interview",
    "generate_report",
    "start_interview",
    "submit_answer",
]
