"""跨模块公共契约 v0.1（成员 1 维护）。

这里定义的是第一阶段可落地的“最小字段集”，用于成员 2/3/4/5 并行开发。
除 Envelope 外，业务模型默认允许扩展字段；新增字段必须先和接口人确认，
不能删除、改名或改变本文件已有字段的含义。
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CONTRACT_VERSION = "0.1"


class ErrorCode(StrEnum):
    """统一错误码。响应中的 error_code 始终是这里的字符串值。"""

    INPUT_INVALID = "INPUT_INVALID"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    PARSE_FAILED = "PARSE_FAILED"
    CONFIG_ERROR = "CONFIG_ERROR"
    TIMEOUT = "TIMEOUT"
    RATE_LIMITED = "RATE_LIMITED"
    UPSTREAM_ERROR = "UPSTREAM_ERROR"
    INVALID_MODEL_OUTPUT = "INVALID_MODEL_OUTPUT"
    NOT_FOUND = "NOT_FOUND"
    STORAGE_ERROR = "STORAGE_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class FeedbackMode(StrEnum):
    IMMEDIATE = "immediate"
    DEFERRED = "deferred"


T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):
    """所有公共接口的统一响应信封：恰好四个顶层字段。"""

    model_config = ConfigDict(extra="forbid")

    state: Literal["success", "error"]
    data: T | None = None
    error_code: ErrorCode | None = None
    message: str = ""

    @model_validator(mode="after")
    def _check_consistency(self) -> "Envelope[T]":
        if self.state == "success" and self.error_code is not None:
            raise ValueError("success 响应不能同时携带 error_code")
        if self.state == "error" and self.error_code is None:
            raise ValueError("error 响应必须携带 error_code")
        if self.state == "error" and not self.message.strip():
            raise ValueError("error 响应必须给出可读的 message")
        return self


EnvelopeDict = dict[str, Any]


def ok(data: Any = None, message: str = "ok") -> EnvelopeDict:
    """生成成功信封。data 必须是可 JSON 序列化的普通 Python 数据。"""

    return Envelope[Any](
        state="success", data=data, error_code=None, message=message
    ).model_dump(mode="json")


def fail(
    code: ErrorCode | str, message: str, data: Any = None
) -> EnvelopeDict:
    """生成失败信封；安全相关的调用方不要把密钥写进 message/data。"""

    return Envelope[Any](
        state="error",
        data=data,
        error_code=ErrorCode(code),
        message=message,
    ).model_dump(mode="json")


class ContractModel(BaseModel):
    # extra="allow"：v0.1 允许负责人追加字段，不静默丢弃已有扩展。
    model_config = ConfigDict(
        extra="allow", str_strip_whitespace=True, protected_namespaces=()
    )


Score = Annotated[float, Field(ge=0, le=100)]


class MatchItem(ContractModel):
    requirement: str = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)
    gap: str | None = None
    risk: str | None = None


class RewritePair(ContractModel):
    original: str = Field(min_length=1)
    suggested: str = Field(min_length=1)
    pending_facts: list[str] = Field(default_factory=list)


class ResumeAnalysis(ContractModel):
    """成员 3（resume.py）输出给成员 1/2/4 的最小对象。"""

    resume_summary: str = Field(min_length=1)
    jd_requirements: list[str] = Field(default_factory=list)
    match_items: list[MatchItem] = Field(default_factory=list)
    rewrite_pairs: list[RewritePair] = Field(default_factory=list)
    missing_info: list[str] = Field(default_factory=list)
    status: Literal["ok", "partial", "error"] = "ok"
    error: str | None = None

    @model_validator(mode="after")
    def _error_needs_reason(self) -> "ResumeAnalysis":
        if self.status == "error" and not (self.error or "").strip():
            raise ValueError("status=error 时必须给出 error")
        return self


class QuestionItem(ContractModel):
    """questions[] 的最小元素；成员 2 可以向后追加字段。"""

    question_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    kind: Literal["main", "follow_up"] = "main"
    parent_question_id: str | None = None


class InterviewState(ContractModel):
    """成员 2 维护的会话状态；前端成员 4 只按字段渲染。"""

    session_id: str = Field(min_length=1)
    job_profile: str = Field(min_length=1)
    resume_points: list[str] = Field(default_factory=list)
    feedback_mode: FeedbackMode
    status: str = Field(default="initialized", min_length=1)
    question_count: int = Field(default=5, ge=3, le=8)
    current_index: int = Field(default=0, ge=0)
    questions: list[QuestionItem] = Field(default_factory=list)
    answers: list[str] = Field(default_factory=list)
    scores: list[Score | None] = Field(default_factory=list)
    report_ref: str | None = None
    error: str | None = None


class QuestionFeedback(ContractModel):
    """F7 逐题反馈；score=None 表示未评分，绝不能用 0 冒充。"""

    question_id: str = Field(min_length=1)
    comment: str = Field(min_length=1)
    score: Score | None = None
    dimension_scores: dict[str, float | None] = Field(default_factory=dict)
    rubric_reasons: list[str] = Field(min_length=1)
    evidence: list[str] = Field(default_factory=list)
    suggested_answer: str | None = None
    confidence: Literal["high", "medium", "low"] | None = None

    @field_validator("rubric_reasons")
    @classmethod
    def _reasons_must_be_nonblank(cls, value: list[str]) -> list[str]:
        if not any(item.strip() for item in value):
            raise ValueError("rubric_reasons 至少需要一条非空理由")
        return value


class EvaluationReport(ContractModel):
    """F6 综合报告；无法给出总分时 total_score=None 并说明 insufficient_info。"""

    total_score: Score | None = None
    dimension_scores: dict[str, float | None] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)
    actionable_advice: list[str] = Field(default_factory=list)
    insufficient_info: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _missing_score_needs_explanation(self) -> "EvaluationReport":
        if self.total_score is None and not any(
            item.strip() for item in self.insufficient_info
        ):
            raise ValueError("total_score=None 时必须在 insufficient_info 中说明原因")
        return self


RECORD_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$"


class SessionRecord(ContractModel):
    """F8 单场会话落盘对象：data/sessions/{record_id}.json。"""

    record_id: str = Field(pattern=RECORD_ID_PATTERN)
    created_at: datetime
    job_profile_snapshot: str = Field(min_length=1)
    resume_snapshot: str = Field(min_length=1)
    feedback_mode: FeedbackMode
    interview_state: InterviewState
    question_feedbacks: list[QuestionFeedback] = Field(default_factory=list)
    evaluation_report: EvaluationReport | None = None
    display_status: str = Field(default="in_progress", min_length=1)

    @field_validator("created_at")
    @classmethod
    def _created_at_needs_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at 必须是带时区的 ISO 8601 时间")
        return value

    @model_validator(mode="after")
    def _check_session_identity(self) -> "SessionRecord":
        if self.interview_state.session_id != self.record_id:
            raise ValueError("record_id 必须等于 interview_state.session_id")
        if self.interview_state.feedback_mode != self.feedback_mode:
            raise ValueError("feedback_mode 必须与 interview_state.feedback_mode 一致")
        return self
