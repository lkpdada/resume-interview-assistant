"""阶段 7 回归补充：状态机、反馈模式、追问、提前结束、存储与读回一致性。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from src.contracts import ErrorCode, fail, ok
from src.history_store import list_sessions, load_session
from src.interview import InterviewEngine, finish_interview, start_interview, submit_answer


JOB = "【虚构脱敏岗位】后端开发实习生：要求掌握Python基础、SQL查询与课程项目经验。"
RESUME = "【虚构脱敏简历】林同学，课程项目独立完成了图书借阅接口与SQLite表结构，无真实联系方式。"
RESUME_B = "【虚构脱敏简历】周同学，课程销售数据看板项目负责SQL清洗与指标口径，无真实联系方式。"


class ScriptedLLM:
    def __init__(self, responses: list[dict[str, Any]]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def chat_json(self, messages: list[dict[str, str]], *, schema: Any = None, temperature: float = 0.2, max_tokens: int | None = None) -> dict[str, Any]:
        self.calls.append({"messages": list(messages), "schema": getattr(schema, "__name__", str(schema))})
        return self.responses.pop(0)


def _ok(content: dict[str, Any]) -> dict[str, Any]:
    return ok({"content": content, "model": "offline-regression-fake", "finish_reason": "stop", "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}})


def _iv(question: str, opening: str = "", follow: bool = False, reason: str = "") -> dict[str, Any]:
    return _ok({"opening": opening, "should_follow_up": follow, "reason": reason, "question": question, "focus_dimension": "岗位匹配"})


def _fb(dims: dict[str, float] | None = None) -> dict[str, Any]:
    return _ok(
        {
            "comment": "说明了课程项目中的具体行动，但缺少可核实的验证结果。",
            "dimension_scores": dims or {"job_match": 80, "expression_logic": 80, "professional_skill": 80, "authenticity_evidence": 80},
            "rubric_reasons": ["职责清楚", "缺少验证结果"],
            "evidence": ["课程项目中的具体行动"],
            "suggested_answer": "补充真实测试范围，没有数据不要编造。",
            "confidence": "medium",
        }
    )


def _report() -> dict[str, Any]:
    return _ok(
        {
            "summary": "整体能说明课程项目行动，结果证据仍需补充。",
            "strengths": ["能说明个人职责"],
            "gaps": ["缺少可核实的验证结果"],
            "actionable_advice": ["为项目补充真实的验证方式与观察结果"],
            "insufficient_info": ["未提供上线结果与实际测试数据"],
        }
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_follow_up_limit_enforced_at_runtime_when_model_asks_again(tmp_path: Path) -> None:
    fake = ScriptedLLM(
        [
            _iv("问题一：请说明你独立负责的部分。", opening="你好，开始面试。"),
            _fb(),
            _iv("追问：请具体说明你写了哪些接口。", follow=True, reason="回答空泛"),
            _fb(),
            # 第二次仍由模型请求追问；运行时必须忽略并推进下一个主问题。
            _iv("再次追问：请继续补充细节。", follow=True, reason="模型仍想追问"),
            _report(),
        ]
    )
    started = start_interview(JOB, RESUME, question_count=3, client=fake, sessions_dir=tmp_path)
    assert started["state"] == "success"
    first = submit_answer(started["data"]["record"], "【虚构回答】我负责借阅接口，写了一些代码。", client=fake, sessions_dir=tmp_path)
    assert first["state"] == "success"
    assert first["data"]["question"]["kind"] == "follow_up"
    assert first["data"]["question"]["parent_question_id"] == "q1"

    second = submit_answer(first["data"]["record"], "【虚构回答】我做了库存检查，但没有并发控制。", client=fake, sessions_dir=tmp_path)
    assert second["state"] == "success"
    next_q = second["data"]["question"]
    assert next_q["kind"] == "main"
    assert next_q["parent_question_id"] is None
    questions = second["data"]["record"]["interview_state"]["questions"]
    followups = [q for q in questions if q["kind"] == "follow_up"]
    assert len(followups) == 1
    finished = finish_interview(second["data"]["record"], client=fake, sessions_dir=tmp_path)
    assert finished["state"] == "success" and finished["data"]["completed"] is True


def test_early_finish_marks_no_zero_for_unanswered_and_reports_insufficient(tmp_path: Path) -> None:
    fake = ScriptedLLM(
        [
            _iv("请说明你的项目。", opening="你好，开始即时面试。"),
            _fb(),
            _iv("请说明你如何验证实现。"),
            _report(),
        ]
    )
    started = start_interview(JOB, RESUME, question_count=3, feedback_mode="immediate", client=fake, sessions_dir=tmp_path)
    assert started["state"] == "success"
    first = submit_answer(started["data"]["record"], "【虚构回答】我负责借阅接口并做了课程脚本测试。", client=fake, sessions_dir=tmp_path)
    assert first["data"]["record"]["interview_state"]["scores"] == [80.0]
    finished = finish_interview(first["data"]["record"], client=fake, sessions_dir=tmp_path)
    assert finished["state"] == "success"
    record = finished["data"]["record"]
    report = record["evaluation_report"]
    assert len(report_feedbacks := record["question_feedbacks"]) == 1
    assert report_feedbacks[0]["question_id"] == "q1"
    assert record["interview_state"]["scores"] == [80.0]
    assert report["total_score"] == 80.0
    assert all(value != 0 for value in record["interview_state"]["scores"])
    assert report["insufficient_info"]
    assert report["evidence_refs"] == ["q1"]


def _immediate_three_responses() -> list[dict[str, Any]]:
    return [
        _iv("问题一：请说明负责的部分。", opening="你好，开始即时面试。"),
        _fb(),
        _iv("问题二：如何验证？"),
        _fb(),
        _iv("问题三：如何改进？"),
        _fb(),
        _iv("无需下一问。"),
        _report(),
    ]


def test_completed_interview_rejects_duplicate_submit_without_mutation_or_calls(tmp_path: Path) -> None:
    fake = ScriptedLLM(_immediate_three_responses())
    started = start_interview(JOB, RESUME, question_count=3, client=fake, sessions_dir=tmp_path)
    record = started["data"]["record"]
    for answer in ["【虚构回答】负责接口。", "【虚构回答】做了课程脚本测试。", "【虚构回答】改进异常提示。"]:
        response = submit_answer(record, answer, client=fake, sessions_dir=tmp_path)
        assert response["state"] == "success"
        record = response["data"]["record"]
    assert record["interview_state"]["status"] == "completed"
    path = tmp_path / f"{record['record_id']}.json"
    before = _digest(path)
    calls_before = len(fake.calls)
    duplicate = submit_answer(record, "【虚构回答】重复提交。", client=fake, sessions_dir=tmp_path)
    assert duplicate["state"] == "error" and duplicate["error_code"] == ErrorCode.INPUT_INVALID.value
    assert len(fake.calls) == calls_before
    assert _digest(path) == before
    loaded = load_session(record["record_id"], sessions_dir=tmp_path)
    assert len(loaded["data"]["record"]["interview_state"]["answers"]) == 3
    assert len(loaded["data"]["record"]["question_feedbacks"]) == 3
    assert loaded["data"]["record"]["evaluation_report"]["total_score"] == 80.0


def test_deferred_mode_restart_never_shows_early_feedback_and_replay_is_consistent(tmp_path: Path) -> None:
    fake = ScriptedLLM(
        [
            _iv("问题一：请解释指标口径。", opening="你好，结束后统一反馈。"),
            _iv("问题二：怎样清洗数据？"),
            _iv("问题三：如何展示结果？"),
            _iv("无需下一问。"),
            _fb({"job_match": 78, "expression_logic": 75, "professional_skill": 70, "authenticity_evidence": 60}),
            _fb(),
            _fb(),
            _report(),
        ]
    )
    engine = InterviewEngine(client=fake, sessions_dir=tmp_path, prompt_version="v3")
    started = engine.start(JOB, RESUME, feedback_mode="deferred", question_count=3)
    assert started["state"] == "success"
    session_id = started["data"]["session_id"]
    mid = engine.submit(session_id, "【虚构回答】先约定已完成订单口径再核对总额。")
    assert mid["state"] == "success"
    assert mid["data"]["feedback"] is None
    assert mid["data"]["record"]["question_feedbacks"] == []
    assert mid["data"]["record"]["interview_state"]["scores"] == [None]
    assert mid["data"]["record"]["interview_state"]["feedback_mode"] == "deferred"

    engine_after_restart = InterviewEngine(client=fake, sessions_dir=tmp_path)
    loaded_mid = engine_after_restart.load(session_id)
    assert loaded_mid["state"] == "success"
    assert loaded_mid["data"]["record"]["interview_state"]["feedback_mode"] == "deferred"
    assert loaded_mid["data"]["record"]["question_feedbacks"] == []
    resumed = engine_after_restart.submit(session_id, "【虚构回答】我清洗重复订单并标记缺失值。")
    final = engine_after_restart.submit(session_id, "【虚构回答】用折线看趋势，用条形比较分类。")
    assert resumed["state"] == "success" and final["state"] == "success"
    assert final["data"]["completed"] is True and final["data"]["feedback"] is None
    assert len(final["data"]["record"]["question_feedbacks"]) == 3
    assert final["data"]["record"]["interview_state"]["scores"] == [73.0, 80.0, 80.0]
    session_file = tmp_path / f"{session_id}.json"
    before_replay = _digest(session_file)
    replay = InterviewEngine(client=fake, sessions_dir=tmp_path).load(session_id)["data"]["record"]
    assert replay["question_feedbacks"] == final["data"]["record"]["question_feedbacks"]
    assert replay["evaluation_report"] == final["data"]["report"]
    assert replay["interview_state"]["feedback_mode"] == "deferred"
    assert _digest(session_file) == before_replay


def test_two_sessions_do_not_mix_and_history_summary_hides_full_resume(tmp_path: Path) -> None:
    fake_a = ScriptedLLM(
        [
            _iv("请说明后端接口。", opening="你好，开始即时面试。"),
            _fb(),
            _iv("请说明测试。"),
            _report(),
        ]
    )
    fake_b = ScriptedLLM([_iv("请说明指标口径。", opening="你好，结束后统一反馈。")])
    engine_a = InterviewEngine(client=fake_a, sessions_dir=tmp_path)
    engine_b = InterviewEngine(client=fake_b, sessions_dir=tmp_path)
    a = engine_a.start(JOB, RESUME, feedback_mode="immediate", question_count=3)
    b = engine_b.start("【虚构岗位】数据分析实习生，要求SQL与指标口径。", RESUME_B, feedback_mode="deferred", question_count=4)
    assert a["state"] == "success" and b["state"] == "success"
    aid, bid = a["data"]["session_id"], b["data"]["session_id"]
    assert aid != bid
    path_b = tmp_path / f"{bid}.json"
    before_b = _digest(path_b)
    advance = engine_a.submit(aid, "【虚构回答】我负责借阅接口并做了课程脚本测试。")
    assert advance["state"] == "success"
    assert _digest(path_b) == before_b
    loaded_a = load_session(aid, sessions_dir=tmp_path)["data"]["record"]
    loaded_b = load_session(bid, sessions_dir=tmp_path)["data"]["record"]
    assert loaded_a["feedback_mode"] == "immediate" and len(loaded_a["interview_state"]["answers"]) == 1
    assert loaded_b["feedback_mode"] == "deferred" and loaded_b["interview_state"]["answers"] == []
    listing = list_sessions(sessions_dir=tmp_path)
    assert listing["state"] == "success" and listing["data"]["count"] == 2
    items = listing["data"]["sessions"]
    assert {item["record_id"] for item in items} == {aid, bid}
    assert all("resume_snapshot" not in item for item in items)
    assert "真实联系方式" not in json.dumps(items, ensure_ascii=False)
    assert all(item["feedback_mode"] in {"immediate", "deferred"} for item in items)
    # 对进行中A继续收尾，回看B仍完全一致。
    finished = finish_interview(loaded_a, client=fake_a, sessions_dir=tmp_path)
    assert finished["state"] == "success"
    assert _digest(path_b) == before_b


def test_timeout_after_feedback_does_not_commit_and_retry_commits_once(tmp_path: Path) -> None:
    fake = ScriptedLLM(
        [
            _iv("请说明你的项目。", opening="你好，开始即时面试。"),
            _fb(),
            fail(ErrorCode.TIMEOUT, "模型服务响应超时，请稍后重试。"),
            _fb(),
            _iv("下一题：请说明验证方式。"),
            _report(),
        ]
    )
    started = start_interview(JOB, RESUME, question_count=3, client=fake, sessions_dir=tmp_path)
    record = started["data"]["record"]
    path = tmp_path / f"{record['record_id']}.json"
    before = _digest(path)
    failed = submit_answer(record, "【虚构回答】我负责接口实现和课程测试。", client=fake, sessions_dir=tmp_path)
    assert failed["state"] == "error" and failed["error_code"] == ErrorCode.TIMEOUT.value
    assert _digest(path) == before
    after_fail = load_session(record["record_id"], sessions_dir=tmp_path)["data"]["record"]
    assert after_fail["interview_state"]["answers"] == []
    assert after_fail["question_feedbacks"] == []
    assert after_fail["interview_state"]["scores"] == []
    retry = submit_answer(record, "【虚构回答】我负责接口实现和课程测试。", client=fake, sessions_dir=tmp_path)
    assert retry["state"] == "success"
    assert len(retry["data"]["record"]["interview_state"]["answers"]) == 1
    assert len(retry["data"]["record"]["question_feedbacks"]) == 1
    finished = finish_interview(retry["data"]["record"], client=fake, sessions_dir=tmp_path)
    assert finished["state"] == "success"
    assert len(list(tmp_path.glob("*.json"))) == 1


def test_corrupt_neighbor_is_isolated_and_valid_session_reopens_identically(tmp_path: Path) -> None:
    fake = ScriptedLLM([_iv("请说明项目。", opening="你好，开始面试。")])
    started = start_interview(JOB, RESUME, question_count=3, client=fake, sessions_dir=tmp_path)
    sid = started["data"]["session_id"]
    valid_path = tmp_path / f"{sid}.json"
    valid_before = valid_path.read_bytes()
    broken = tmp_path / "broken.json"
    broken.write_bytes(b"{not-json")
    broken_before = broken.read_bytes()
    loaded = load_session(sid, sessions_dir=tmp_path)
    assert loaded["state"] == "success"
    assert loaded["data"]["record"] == started["data"]["record"]
    assert valid_path.read_bytes() == valid_before
    invalid = load_session("broken", sessions_dir=tmp_path)
    assert invalid["state"] == "error" and invalid["error_code"] == ErrorCode.STORAGE_ERROR.value
    assert broken.read_bytes() == broken_before
    listing = list_sessions(sessions_dir=tmp_path)
    assert listing["state"] == "success"
    assert [item["record_id"] for item in listing["data"]["sessions"]] == [sid]
    assert listing["data"]["invalid_files"] == [
        {"file": "broken.json", "reason": "文件不可读或不符合契约"}
    ]
