from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from src.contracts import (
    CONTRACT_VERSION,
    Envelope,
    ErrorCode,
    EvaluationReport,
    QuestionFeedback,
    fail,
    ok,
)
from src.history_store import create_session_record


def test_envelope_helpers_have_exact_public_fields_and_consistent_state() -> None:
    success = ok({"value": 1})
    assert set(success) == {"state", "data", "error_code", "message"}
    assert success == {
        "state": "success",
        "data": {"value": 1},
        "error_code": None,
        "message": "ok",
    }
    error = fail(ErrorCode.INPUT_INVALID, "请输入简历")
    assert set(error) == {"state", "data", "error_code", "message"}
    assert error["state"] == "error"
    assert error["error_code"] == "INPUT_INVALID"
    assert error["message"] == "请输入简历"
    with pytest.raises(ValidationError):
        Envelope(state="success", error_code=ErrorCode.INPUT_INVALID)
    with pytest.raises(ValidationError):
        Envelope(state="error", data=None)


def test_contract_version_and_missing_scores_are_not_zero() -> None:
    assert CONTRACT_VERSION == "0.1"
    feedback = QuestionFeedback(
        question_id="q1", comment="尚未收到有效回答", score=None, rubric_reasons=["无回答"]
    )
    assert feedback.score is None
    with pytest.raises(ValidationError):
        EvaluationReport(total_score=None)
    report = EvaluationReport(total_score=None, insufficient_info=["没有有效回答"])
    assert report.total_score is None
    with pytest.raises(ValidationError):
        QuestionFeedback(
            question_id="q1", comment="未回答", score=101, rubric_reasons=["超出范围"]
        )


def test_session_record_roundtrip_and_identity_rules() -> None:
    created = datetime(2026, 12, 1, 8, 30, tzinfo=timezone.utc)
    record = create_session_record(
        job_profile="  Python 后端实习\n熟悉 FastAPI ",
        resume="虚构样例：课程项目，不含真实个人简历。",
        feedback_mode="deferred",
        question_count=6,
        resume_points=["课程项目"],
        session_id="s_contract_001",
        created_at=created,
    )
    restored = type(record).model_validate_json(record.model_dump_json())
    assert restored == record
    assert restored.job_profile_snapshot == "Python 后端实习\n熟悉 FastAPI"
    assert restored.interview_state.question_count == 6
    with pytest.raises(ValidationError):
        create_session_record(
            job_profile="岗位",
            resume="简历",
            question_count=9,
            session_id="s_contract_002",
        )
    with pytest.raises(ValidationError):
        create_session_record(
            job_profile="岗位",
            resume="简历",
            session_id="../越界",
        )


def test_session_record_rejects_naive_datetime_and_mismatched_snapshot_fields() -> None:
    with pytest.raises(ValidationError):
        create_session_record(
            job_profile="岗位",
            resume="简历",
            session_id="s_contract_003",
            created_at=datetime(2026, 12, 1, 8, 30),
        )
    record = create_session_record(
        job_profile="岗位",
        resume="简历",
        session_id="s_contract_004",
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
    )
    data = record.model_dump(mode="json")
    data["record_id"] = "s_other"
    with pytest.raises(ValidationError):
        type(record).model_validate(data)
