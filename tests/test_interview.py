"""离线单测：面试引擎（假模型、不联网、不需要真实 Key）。"""

from __future__ import annotations

from typing import Any

import pytest

from src.contracts import ErrorCode, fail, ok
from src.history_store import create_session_record, load_session
from src.interview import (
    DIMENSIONS,
    MAX_FOLLOW_UPS_PER_MAIN,
    InterviewEngine,
    finish_interview,
    generate_report,
    start_interview,
    submit_answer,
)
from src.prompts import get_system_prompt

JOB = "Python 后端开发实习生（虚构岗位）：要求熟悉 Python 与 SQL，能说明项目中的个人职责。"
RESUME = "【虚构脱敏简历】林同学，课程项目独立完成图书借阅接口与 SQLite 表结构，未提供真实公司或联系方式。"
ENVELOPE_KEYS = {"state", "data", "error_code", "message"}


class FakeLLM:
    """按顺序返回预设信封，并记录每次调用，便于断言。"""

    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def chat_json(
        self,
        messages: list[dict[str, str]],
        *,
        schema: Any = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "messages": list(messages),
                "schema": schema,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if not self.responses:
            raise AssertionError("FakeLLM 没有预设更多响应")
        outcome = self.responses.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


def _dims(
    job: float = 80.0,
    logic: float = 80.0,
    skill: float = 80.0,
    evidence: float = 80.0,
) -> dict[str, float]:
    return {
        "job_match": job,
        "expression_logic": logic,
        "professional_skill": skill,
        "authenticity_evidence": evidence,
    }


def _interviewer(
    question: str,
    *,
    opening: str = "",
    follow_up: bool = False,
    reason: str = "",
    focus: str = "专业能力",
) -> dict[str, Any]:
    return ok(
        {
            "content": {
                "opening": opening,
                "should_follow_up": follow_up,
                "reason": reason,
                "question": question,
                "focus_dimension": focus,
            }
        }
    )


def _feedback(
    *, dims: dict[str, float] | None = None, comment: str = "回答有具体行动，但缺少验证结果。"
) -> dict[str, Any]:
    return ok(
        {
            "content": {
                "comment": comment,
                "dimension_scores": dims or _dims(),
                "rubric_reasons": ["回答与岗位要求相关", "缺少可核实的测试结果"],
                "evidence": ["我加了库存状态检查", "没有做并发测试"],
                "suggested_answer": "补充实际测试范围与观察结果；没有数据不要编造。",
                "confidence": "medium",
            }
        }
    )


def _report(
    *, summary: str = "整体职责清楚，结果证据有待补充。"
) -> dict[str, Any]:
    return ok(
        {
            "content": {
                "summary": summary,
                "strengths": ["能说明个人职责"],
                "gaps": ["缺少结果证据"],
                "actionable_advice": ["每段经历准备一条行动—结果—验证证据链"],
                "insufficient_info": ["未提供真实上线情况"],
            }
        }
    )


def _start(fake: FakeLLM, tmp_path, **overrides):
    return start_interview(
        JOB,
        RESUME,
        question_count=3,
        client=fake,
        sessions_dir=tmp_path,
        **overrides,
    )


# ---------------------------------------------------------------------------
# 开场 + 保存
# ---------------------------------------------------------------------------


def test_start_interview_returns_envelope_question_and_persists(tmp_path) -> None:
    fake = FakeLLM([_interviewer("你在图书项目里独立负责哪一部分？", opening="你好，本次有 3 道主问题。", focus="岗位匹配")])
    result = _start(fake, tmp_path)

    assert set(result) == ENVELOPE_KEYS
    assert result["state"] == "success"
    data = result["data"]
    assert data["completed"] is False
    assert data["opening"] == "你好，本次有 3 道主问题。"
    assert data["question"]["question_id"] == "q1"
    assert data["question"]["kind"] == "main"
    assert data["question"]["parent_question_id"] is None
    assert data["question"]["focus_dimension"] == "岗位匹配"

    record = data["record"]
    state = record["interview_state"]
    assert state["status"] == "interviewing"
    assert state["current_index"] == 0
    assert state["question_count"] == 3
    assert state["answers"] == []
    assert state["scores"] == []
    assert state["opening_message"] == "你好，本次有 3 道主问题。"
    assert state["prompt_version"] == "v3"
    assert record["display_status"] == "in_progress"

    # 已保存为 F8 会话，重新读取仍符合契约。
    loaded = load_session(data["session_id"], sessions_dir=tmp_path)
    assert loaded["state"] == "success"
    assert loaded["data"]["record"]["interview_state"]["questions"][0]["question_id"] == "q1"

    # 模型调用使用 interviewer Prompt，并带上岗位、简历与面试参数。
    assert fake.calls[0]["schema"].__name__ == "_InterviewerOut"
    assert fake.calls[0]["messages"][0]["content"] == get_system_prompt("interviewer", "v3")
    user_content = fake.calls[0]["messages"][-1]["content"]
    assert JOB in user_content and RESUME in user_content
    assert "主问题数量=3" in user_content


def test_start_interview_rejects_invalid_arguments_without_model_calls(tmp_path) -> None:
    fake = FakeLLM([])
    cases = [
        start_interview("", RESUME, client=fake, sessions_dir=tmp_path),
        start_interview(JOB, RESUME, question_count=2, client=fake, sessions_dir=tmp_path),
        start_interview(JOB, RESUME, question_count=9, client=fake, sessions_dir=tmp_path),
        start_interview(
            JOB, RESUME, feedback_mode="sometimes", client=fake, sessions_dir=tmp_path
        ),
        start_interview(
            JOB, RESUME, session_id="../escape", client=fake, sessions_dir=tmp_path
        ),
    ]
    for result in cases:
        assert set(result) == ENVELOPE_KEYS
        assert result["state"] == "error"
        assert result["error_code"] == ErrorCode.INPUT_INVALID.value
        assert result["message"].strip()
    assert fake.calls == []
    assert list(tmp_path.glob("*.json")) == []


def test_unknown_prompt_version_is_config_error(tmp_path) -> None:
    fake = FakeLLM([])
    result = start_interview(
        JOB, RESUME, prompt_version="v9", client=fake, sessions_dir=tmp_path
    )
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.CONFIG_ERROR.value
    assert fake.calls == []


def test_start_interview_model_failure_returns_error_and_saves_nothing(tmp_path) -> None:
    fake = FakeLLM([fail(ErrorCode.TIMEOUT, "模型服务响应超时，请稍后重试。")])
    result = start_interview(JOB, RESUME, client=fake, sessions_dir=tmp_path)
    assert set(result) == ENVELOPE_KEYS
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.TIMEOUT.value
    assert "超时" in result["message"]
    assert list(tmp_path.glob("*.json")) == []


def test_start_interview_empty_opening_is_invalid_model_output(tmp_path) -> None:
    fake = FakeLLM([_interviewer("问题一", opening="")])
    result = start_interview(JOB, RESUME, client=fake, sessions_dir=tmp_path)
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.INVALID_MODEL_OUTPUT.value
    assert list(tmp_path.glob("*.json")) == []


# ---------------------------------------------------------------------------
# 多轮流程：主问题、追问、收尾
# ---------------------------------------------------------------------------


def test_full_immediate_interview_flow_scores_and_report(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你独立负责的部分。", opening="你好，开始面试。", focus="岗位匹配"),
            _feedback(),
            _interviewer("问题二：借阅时如何避免重复借出？"),
            _feedback(),
            _interviewer("问题三：你如何验证实现正确？", focus="真实性与证据"),
            _feedback(),
            _interviewer("（主问题已问完，不应被展示）"),
            _report(),
        ]
    )
    started = _start(fake, tmp_path)
    record = started["data"]["record"]

    first = submit_answer(record, "我独立写了借阅接口，用 SQLite 建表。", client=fake, sessions_dir=tmp_path)
    assert first["state"] == "success"
    assert first["data"]["completed"] is False
    assert first["data"]["feedback"] is not None
    assert first["data"]["question"]["question_id"] == "q2"
    assert first["data"]["question"]["kind"] == "main"

    second = submit_answer(first["data"]["record"], "我加了库存状态检查。", client=fake, sessions_dir=tmp_path)
    assert second["state"] == "success"
    assert second["data"]["question"]["question_id"] == "q3"
    assert second["data"]["record"]["interview_state"]["current_index"] == 2

    final = submit_answer(second["data"]["record"], "我用课程脚本做了接口测试，但没有并发数据。", client=fake, sessions_dir=tmp_path)
    assert final["state"] == "success"
    data = final["data"]
    assert data["completed"] is True
    assert data["question"] is None
    assert data["report"] is not None
    report = data["report"]
    assert report["total_score"] == 80.0
    assert set(report["dimension_scores"]) == set(DIMENSIONS)
    assert report["evidence_refs"] == ["q1", "q2", "q3"]
    assert report["summary"].strip()

    state = data["record"]["interview_state"]
    assert state["status"] == "completed"
    assert state["report_ref"] == data["session_id"]
    assert state["scores"] == [80.0, 80.0, 80.0]
    assert len(data["record"]["question_feedbacks"]) == 3
    assert data["record"]["display_status"] == "completed"
    assert len(state["questions"]) == 3

    # 模型调用顺序：开场 → (反馈→下一问)×2 → 反馈 → 下一问判定 → 报告
    schemas = [call["schema"].__name__ for call in fake.calls]
    assert schemas == [
        "_InterviewerOut",
        "_FeedbackOut",
        "_InterviewerOut",
        "_FeedbackOut",
        "_InterviewerOut",
        "_FeedbackOut",
        "_InterviewerOut",
        "_ReportOut",
    ]

    # 完成后再提交应被拒绝；已保存记录可读取。
    again = submit_answer(final["data"]["record"], "再答一次", client=fake, sessions_dir=tmp_path)
    assert again["state"] == "error"
    assert again["error_code"] == ErrorCode.INPUT_INVALID.value
    loaded = load_session(data["session_id"], sessions_dir=tmp_path)
    assert loaded["state"] == "success"
    assert loaded["data"]["record"]["evaluation_report"]["total_score"] == 80.0


def test_follow_up_question_has_parent_and_keeps_main_count(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你独立负责的部分。", opening="你好，开始面试。", focus="岗位匹配"),
            _feedback(),
            _interviewer("追问：请具体说明“一些代码”指什么。", follow_up=True, reason="回答过于空泛"),
            _feedback(),
            _report(),
        ]
    )
    started = _start(fake, tmp_path)
    first = submit_answer(
        started["data"]["record"],
        "我负责借阅接口，大概写了一些代码。",
        client=fake,
        sessions_dir=tmp_path,
    )
    assert first["state"] == "success"
    data = first["data"]
    assert data["completed"] is False
    follow_up = data["question"]
    assert follow_up["question_id"] == "q2"
    assert follow_up["kind"] == "follow_up"
    assert follow_up["parent_question_id"] == "q1"
    assert follow_up["reason"] == "回答过于空泛"
    state = data["record"]["interview_state"]
    assert state["current_index"] == 1
    assert sum(1 for q in state["questions"] if q["kind"] == "main") == 1

    finished = finish_interview(data["record"], client=fake, sessions_dir=tmp_path)
    assert finished["state"] == "success"
    assert finished["data"]["completed"] is True
    finished_record = finished["data"]["record"]
    # q2 尚未回答，提前结束时只为已回答的 q1 评分。
    assert len(finished_record["question_feedbacks"]) == 1
    assert finished_record["interview_state"]["scores"] == [80.0]
    assert finished["data"]["report"]["total_score"] == 80.0


def test_weighted_score_is_computed_from_dimensions(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你的项目。", opening="你好。", focus="岗位匹配"),
            _feedback(dims=_dims(90, 80, 70, 60)),
            _interviewer("追问：请补充你的具体行动。", follow_up=True, reason="缺少细节"),
            _report(),
        ]
    )
    started = _start(fake, tmp_path)
    first = submit_answer(
        started["data"]["record"],
        "我独立写了借阅和归还接口，但只做了课程演示。",
        client=fake,
        sessions_dir=tmp_path,
    )
    finished = finish_interview(first["data"]["record"], client=fake, sessions_dir=tmp_path)
    report = finished["data"]["report"]
    # 90*0.35 + 80*0.25 + 70*0.30 + 60*0.10 = 78.5
    assert report["total_score"] == 78.5
    assert report["dimension_scores"] == {
        "岗位匹配": 90.0,
        "表达逻辑": 80.0,
        "专业能力": 70.0,
        "真实性与证据": 60.0,
    }


def test_deferred_feedback_is_generated_at_finish(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你独立负责的部分。", opening="你好，结束后统一反馈。", focus="岗位匹配"),
            _interviewer("问题二：借阅时如何避免重复借出？"),
            _interviewer("问题三：你如何验证实现正确？"),
            _interviewer("（无需下一问）"),
            _feedback(),
            _feedback(),
            _feedback(),
            _report(),
        ]
    )
    started = start_interview(
        JOB,
        RESUME,
        question_count=3,
        feedback_mode="deferred",
        client=fake,
        sessions_dir=tmp_path,
    )
    record = started["data"]["record"]

    first = submit_answer(record, "回答一：我负责借阅接口。", client=fake, sessions_dir=tmp_path)
    assert first["state"] == "success"
    assert first["data"]["feedback"] is None
    assert first["data"]["record"]["question_feedbacks"] == []
    assert first["data"]["record"]["interview_state"]["scores"] == [None]
    assert first["data"]["question"]["question_id"] == "q2"

    second = submit_answer(first["data"]["record"], "回答二：我加了状态检查。", client=fake, sessions_dir=tmp_path)
    assert second["data"]["feedback"] is None
    assert second["data"]["record"]["question_feedbacks"] == []

    final = submit_answer(second["data"]["record"], "回答三：我用课程脚本测试过。", client=fake, sessions_dir=tmp_path)
    assert final["state"] == "success"
    data = final["data"]
    assert data["completed"] is True
    assert data["feedback"] is None
    assert data["report"] is not None
    assert len(data["record"]["question_feedbacks"]) == 3
    assert data["record"]["interview_state"]["scores"] == [80.0, 80.0, 80.0]

    # 前三次模型调用是面试官，之后才是评阅官与复盘顾问。
    assert [call["schema"].__name__ for call in fake.calls][:4] == [
        "_InterviewerOut",
        "_InterviewerOut",
        "_InterviewerOut",
        "_InterviewerOut",
    ]
    assert [call["schema"].__name__ for call in fake.calls][4:] == [
        "_FeedbackOut",
        "_FeedbackOut",
        "_FeedbackOut",
        "_ReportOut",
    ]


def test_answer_failure_does_not_commit_partial_state(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你的项目。", opening="你好。"),
            _feedback(),
            fail(ErrorCode.UPSTREAM_ERROR, "模型服务暂时不可用，请稍后重试。"),
        ]
    )
    started = _start(fake, tmp_path)
    record = started["data"]["record"]
    result = submit_answer(record, "我已经回答了第一题。", client=fake, sessions_dir=tmp_path)

    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.UPSTREAM_ERROR.value
    # 反馈已成功生成但下一问失败：状态没有部分提交。
    loaded = load_session(started["data"]["session_id"], sessions_dir=tmp_path)
    assert loaded["state"] == "success"
    state = loaded["data"]["record"]["interview_state"]
    assert state["answers"] == []
    assert state["current_index"] == 0
    assert loaded["data"]["record"]["question_feedbacks"] == []


def test_empty_answer_is_rejected_without_model_call_or_write(tmp_path) -> None:
    fake = FakeLLM([_interviewer("问题一：请说明你的项目。", opening="你好。")])
    started = _start(fake, tmp_path)
    record = started["data"]["record"]
    calls_before = len(fake.calls)
    result = submit_answer(record, "   ", client=fake, sessions_dir=tmp_path)
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.INPUT_INVALID.value
    assert len(fake.calls) == calls_before
    loaded = load_session(started["data"]["session_id"], sessions_dir=tmp_path)
    assert loaded["data"]["record"]["interview_state"]["answers"] == []


# ---------------------------------------------------------------------------
# 提前结束 / 无回答 / 有状态封装
# ---------------------------------------------------------------------------


def test_finish_without_answers_returns_insufficient_info_without_llm_call() -> None:
    record = create_session_record(
        job_profile=JOB,
        resume=RESUME,
        feedback_mode="deferred",
        question_count=3,
    )
    fake = FakeLLM([])
    result = finish_interview(record, client=fake, save=False)
    assert result["state"] == "success"
    assert fake.calls == []
    report = result["data"]["report"]
    assert report["total_score"] is None
    assert report["insufficient_info"]
    assert result["data"]["record"]["interview_state"]["status"] == "completed"


def test_generate_report_alias_matches_finish(tmp_path) -> None:
    fake = FakeLLM([_interviewer("问题一：请说明你的项目。", opening="你好。")])
    started = _start(fake, tmp_path)
    result = generate_report(started["data"]["record"], client=fake, sessions_dir=tmp_path, save=False)
    assert result["state"] == "success"
    assert result["data"]["report"]["total_score"] is None


def test_engine_can_resume_by_session_id(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你的项目。", opening="你好。", focus="岗位匹配"),
            _feedback(),
            _interviewer("问题二：你如何验证实现正确？"),
        ]
    )
    engine = InterviewEngine(fake, sessions_dir=tmp_path)
    started = engine.start(JOB, RESUME, question_count=3)
    assert started["state"] == "success"
    session_id = started["data"]["session_id"]

    submitted = engine.submit(session_id, "我独立写了借阅接口。")
    assert submitted["state"] == "success"
    assert submitted["data"]["question"]["question_id"] == "q2"
    loaded = engine.load(session_id)
    assert loaded["data"]["record"]["interview_state"]["current_index"] == 1
    assert loaded["data"]["record"]["interview_state"]["questions"][1]["question_id"] == "q2"

    missing = engine.submit("s_missing_session", "回答")
    assert missing["state"] == "error"
    assert missing["error_code"] == ErrorCode.NOT_FOUND.value


def test_prompt_version_is_recorded_and_selectable(tmp_path) -> None:
    fake = FakeLLM([_interviewer("问题一：请说明你的项目。", opening="你好。")])
    result = start_interview(
        JOB,
        RESUME,
        question_count=3,
        client=fake,
        sessions_dir=tmp_path,
        prompt_version="v1",
    )
    assert result["state"] == "success"
    assert result["data"]["record"]["interview_state"]["prompt_version"] == "v1"
    assert fake.calls[0]["messages"][0]["content"] == get_system_prompt("interviewer", "v1")


def test_prompt_version_stays_fixed_through_followup_feedback_and_report(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你的项目。", opening="你好。", focus="岗位匹配"),
            _feedback(),
            _interviewer("追问：请具体说明你独立完成了哪些类或函数？", follow_up=True, reason="回答空泛"),
            _report(),
        ]
    )
    started = start_interview(
        JOB,
        RESUME,
        question_count=3,
        client=fake,
        sessions_dir=tmp_path,
        prompt_version="v1",
    )
    assert started["state"] == "success"
    first = submit_answer(
        started["data"]["record"],
        "我负责借阅接口，大概写了一些代码。",
        client=fake,
        sessions_dir=tmp_path,
    )
    assert first["state"] == "success"
    assert first["data"]["feedback"]["prompt_version"] == "v1"
    assert first["data"]["question"]["kind"] == "follow_up"
    assert first["data"]["record"]["interview_state"]["prompt_version"] == "v1"

    for call, role in zip(fake.calls, ["interviewer", "evaluator", "interviewer"]):
        assert call["messages"][0]["content"] == get_system_prompt(role, "v1")

    finished = finish_interview(
        first["data"]["record"], client=fake, sessions_dir=tmp_path
    )
    assert finished["state"] == "success"
    assert finished["data"]["report"]["prompt_version"] == "v1"
    assert finished["data"]["record"]["interview_state"]["prompt_version"] == "v1"
    assert fake.calls[3]["messages"][0]["content"] == get_system_prompt("coach", "v1")


def test_prompt_version_mismatch_is_rejected_without_switching(tmp_path) -> None:
    fake = FakeLLM([_interviewer("问题一：请说明你的项目。", opening="你好。")])
    started = _start(fake, tmp_path, prompt_version="v1")
    record = started["data"]["record"]
    calls_before = len(fake.calls)

    mismatch = submit_answer(
        record,
        "我已经回答了第一题。",
        client=fake,
        sessions_dir=tmp_path,
        prompt_version="v3",
    )
    assert mismatch["state"] == "error"
    assert mismatch["error_code"] == ErrorCode.CONFIG_ERROR.value
    assert "不一致" in mismatch["message"]
    assert len(fake.calls) == calls_before

    loaded = load_session(started["data"]["session_id"], sessions_dir=tmp_path)
    assert loaded["data"]["record"]["interview_state"]["answers"] == []

    finish_mismatch = finish_interview(
        record, client=fake, save=False, prompt_version="v2"
    )
    assert finish_mismatch["state"] == "error"
    assert finish_mismatch["error_code"] == ErrorCode.CONFIG_ERROR.value
    assert len(fake.calls) == calls_before


def test_new_engine_resume_uses_session_prompt_version(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你的项目。", opening="你好。", focus="岗位匹配"),
            _feedback(),
            _interviewer("问题二：你如何验证实现正确？"),
            _report(),
        ]
    )
    engine = InterviewEngine(fake, sessions_dir=tmp_path, prompt_version="v1")
    started = engine.start(JOB, RESUME, question_count=3)
    assert started["state"] == "success"
    session_id = started["data"]["session_id"]
    assert started["data"]["record"]["interview_state"]["prompt_version"] == "v1"

    mismatched = InterviewEngine(fake, sessions_dir=tmp_path, prompt_version="v3")
    rejected = mismatched.submit(session_id, "回答一")
    assert rejected["state"] == "error"
    assert rejected["error_code"] == ErrorCode.CONFIG_ERROR.value
    assert len(fake.calls) == 1

    resumed = InterviewEngine(fake, sessions_dir=tmp_path)
    submitted = resumed.submit(session_id, "回答一")
    assert submitted["state"] == "success"
    assert submitted["data"]["feedback"]["prompt_version"] == "v1"
    assert submitted["data"]["question"]["question_id"] == "q2"
    assert fake.calls[1]["messages"][0]["content"] == get_system_prompt("evaluator", "v1")
    assert fake.calls[2]["messages"][0]["content"] == get_system_prompt("interviewer", "v1")

    finished = resumed.finish(session_id)
    assert finished["state"] == "success"
    assert finished["data"]["report"]["prompt_version"] == "v1"
    assert fake.calls[3]["messages"][0]["content"] == get_system_prompt("coach", "v1")


def test_deferred_feedback_and_report_keep_session_prompt_version(tmp_path) -> None:
    fake = FakeLLM(
        [
            _interviewer("问题一：请说明你的项目。", opening="你好。"),
            _interviewer("问题二：请说明你的具体行动。"),
            _interviewer("问题三：请说明验证方式。"),
            _interviewer("（无需下一问）"),
            _feedback(),
            _feedback(),
            _feedback(),
            _report(),
        ]
    )
    started = start_interview(
        JOB,
        RESUME,
        question_count=3,
        feedback_mode="deferred",
        client=fake,
        sessions_dir=tmp_path,
        prompt_version="v1",
    )
    record = started["data"]["record"]
    final: dict[str, Any] = {}
    for answer in ["回答一", "回答二", "回答三"]:
        final = submit_answer(record, answer, client=fake, sessions_dir=tmp_path)
        assert final["state"] == "success"
        record = final["data"]["record"]

    assert final["data"]["completed"] is True
    feedbacks = record["question_feedbacks"]
    assert len(feedbacks) == 3
    assert all(feedback["prompt_version"] == "v1" for feedback in feedbacks)
    assert record["evaluation_report"]["prompt_version"] == "v1"
    assert fake.calls[1]["messages"][0]["content"] == get_system_prompt("interviewer", "v1")
    assert fake.calls[4]["messages"][0]["content"] == get_system_prompt("evaluator", "v1")
    assert fake.calls[7]["messages"][0]["content"] == get_system_prompt("coach", "v1")


def test_follow_up_limit_constant_is_documented() -> None:
    assert MAX_FOLLOW_UPS_PER_MAIN == 1
