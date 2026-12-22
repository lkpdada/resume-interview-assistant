"""本地会话持久化 v0.1（F8，成员 1 维护）。

每场面试保存为独立 JSON 文件：data/sessions/{record_id}.json。
只读写本项目数据目录中的普通文件；不访问网络、不做跨设备同步。
写入使用同目录临时文件 + 原子替换，尽量防止程序中断产生半份 JSON。

公共函数统一返回 contracts.Envelope 四字段字典，绝不抛 SDK/IO 异常给界面。
"""

from __future__ import annotations

import json
import os
import re
import tempfile
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from src.contracts import (
    RECORD_ID_PATTERN,
    EnvelopeDict,
    ErrorCode,
    InterviewState,
    SessionRecord,
    fail,
    ok,
)

DEFAULT_SESSIONS_DIR = Path(__file__).resolve().parents[1] / "data" / "sessions"
_RECORD_ID_RE = re.compile(RECORD_ID_PATTERN)


def new_session_id(now: datetime | None = None) -> str:
    """生成仅含字母、数字、下划线的本地唯一 ID（UTC 时间 + 随机后缀）。"""

    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    stamp = moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S_%fZ")
    return f"s_{stamp}_{uuid4().hex[:8]}"


def create_session_record(
    *,
    job_profile: str,
    resume: str,
    feedback_mode: str = "immediate",
    question_count: int = 5,
    resume_points: Sequence[str] = (),
    session_id: str | None = None,
    created_at: datetime | None = None,
) -> SessionRecord:
    """构造一场尚未开始的 F8 会话对象；字段校验交给 contracts。

    该函数是给成员 4 做页面样例和成员 2 做状态流转起点用的便捷工厂。
    不调用模型、不写入磁盘；保存请再调用 save_session。
    """

    record_id = session_id or new_session_id(created_at)
    state = InterviewState(
        session_id=record_id,
        job_profile=job_profile,
        resume_points=list(resume_points),
        feedback_mode=feedback_mode,
        question_count=question_count,
    )
    return SessionRecord(
        record_id=record_id,
        created_at=created_at or datetime.now(timezone.utc),
        job_profile_snapshot=job_profile,
        resume_snapshot=resume,
        feedback_mode=state.feedback_mode,
        interview_state=state,
    )


def _sessions_root(sessions_dir: Path | str | None) -> Path:
    return Path(sessions_dir) if sessions_dir is not None else DEFAULT_SESSIONS_DIR


def _record_path(record_id: Any, sessions_dir: Path | str | None) -> Path:
    if not isinstance(record_id, str) or _RECORD_ID_RE.fullmatch(record_id) is None:
        raise ValueError("record_id 不合法")
    root = _sessions_root(sessions_dir)
    # pattern 已禁止路径分隔符，这里再核对解析后的父目录以防符号链接逃逸。
    candidate = (root / f"{record_id}.json").resolve()
    if candidate.parent != root.resolve():
        raise ValueError("record_id 指向数据目录之外")
    return candidate


def _coerce_record(record: SessionRecord | Mapping[str, Any]) -> SessionRecord:
    if isinstance(record, SessionRecord):
        return record
    if isinstance(record, Mapping):
        return SessionRecord.model_validate(dict(record))
    raise TypeError("record 必须是 SessionRecord 或字典")


def _validation_fields(exc: ValidationError) -> str:
    """只返回出错字段路径，不回显输入数据或密钥。"""

    locations: list[str] = []
    for item in exc.errors():
        loc = ".".join(str(part) for part in item.get("loc", ()))
        if loc and loc not in locations:
            locations.append(loc)
    return "、".join(locations[:5]) or "未知字段"


def save_session(
    record: SessionRecord | Mapping[str, Any],
    *,
    sessions_dir: Path | str | None = None,
    overwrite: bool = True,
) -> EnvelopeDict:
    """校验后保存会话到独立 JSON；默认覆盖同一 record_id 的旧快照。"""

    try:
        model = _coerce_record(record)
    except ValidationError as exc:
        return fail(
            ErrorCode.INPUT_INVALID,
            f"会话记录校验失败（{_validation_fields(exc)}），未写入。",
        )
    except (TypeError, ValueError):
        return fail(ErrorCode.INPUT_INVALID, "会话记录必须是有效的 SessionRecord。")

    try:
        target = _record_path(model.record_id, sessions_dir)
    except ValueError as exc:
        return fail(ErrorCode.INPUT_INVALID, f"{exc}，未写入。")
    except OSError:
        return fail(ErrorCode.STORAGE_ERROR, "无法访问本地会话目录，未写入。")

    if not overwrite and target.exists():
        return fail(ErrorCode.STORAGE_ERROR, "会话记录已存在，未覆盖原文件。")

    temporary: str | None = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            model.model_dump(mode="json"),
            ensure_ascii=False,
            indent=2,
        )
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=target.parent,
            prefix=f".{model.record_id}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = handle.name
            handle.write(payload)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, target)
        temporary = None
    except OSError:
        return fail(
            ErrorCode.STORAGE_ERROR,
            "保存会话失败，请检查磁盘空间和目录权限；原文件未被替换。",
        )
    finally:
        if temporary is not None:
            try:
                os.remove(temporary)
            except OSError:
                pass

    return ok(
        {
            "record_id": model.record_id,
            "saved": True,
            "overwritten": False if not overwrite else None,
        }
    )


def load_session(
    record_id: str,
    *,
    sessions_dir: Path | str | None = None,
) -> EnvelopeDict:
    """按 record_id 读取并重新校验记录；损坏文件只返回 STORAGE_ERROR。"""

    try:
        target = _record_path(record_id, sessions_dir)
    except ValueError:
        return fail(ErrorCode.INPUT_INVALID, "record_id 含有非法字符或路径，无法读取。")
    except OSError:
        return fail(ErrorCode.STORAGE_ERROR, "无法访问本地会话目录，读取失败。")

    try:
        if not target.exists():
            return fail(ErrorCode.NOT_FOUND, "未找到该会话记录，可能尚未保存或已被移除。")
        if not target.is_file():
            return fail(ErrorCode.STORAGE_ERROR, "目标路径不是普通会话文件，未读取。")
        raw = target.read_text(encoding="utf-8")
    except FileNotFoundError:
        return fail(ErrorCode.NOT_FOUND, "未找到该会话记录，可能尚未保存或已被移除。")
    except (OSError, UnicodeDecodeError):
        return fail(ErrorCode.STORAGE_ERROR, "读取会话文件失败或文本编码损坏，原文件未被修改。")

    try:
        record = SessionRecord.model_validate_json(raw)
    except (ValidationError, ValueError):
        return fail(
            ErrorCode.STORAGE_ERROR,
            "会话文件已损坏或不符合 v0.1 契约，已拒绝加载，原文件未被修改。",
        )
    return ok({"record": record.model_dump(mode="json")})


def list_sessions(*, sessions_dir: Path | str | None = None) -> EnvelopeDict:
    """列出可读会话的轻量摘要，按创建时间倒序；问题文件不会让列表崩溃。"""

    root = _sessions_root(sessions_dir)
    try:
        if not root.exists():
            return ok({"sessions": [], "count": 0, "invalid_files": []})
        if not root.is_dir():
            return fail(ErrorCode.STORAGE_ERROR, "会话存储路径不是目录，无法列出记录。")
        paths = list(root.iterdir())
    except OSError:
        return fail(ErrorCode.STORAGE_ERROR, "无法访问本地会话目录，列出记录失败。")

    sessions: list[dict[str, Any]] = []
    invalid_files: list[dict[str, str]] = []
    for path in paths:
        if path.suffix != ".json" or not path.is_file():
            continue
        if path.is_symlink():
            invalid_files.append({"file": path.name, "reason": "不支持符号链接"})
            continue
        stem = path.stem
        if _RECORD_ID_RE.fullmatch(stem) is None:
            invalid_files.append({"file": path.name, "reason": "文件名不符合 record_id 规范"})
            continue
        try:
            record = SessionRecord.model_validate_json(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValidationError, ValueError):
            invalid_files.append({"file": path.name, "reason": "文件不可读或不符合契约"})
            continue
        state = record.interview_state
        report = record.evaluation_report
        sessions.append(
            {
                "record_id": record.record_id,
                "created_at": record.created_at.isoformat(),
                "display_status": record.display_status,
                "feedback_mode": record.feedback_mode.value,
                "job_profile_snapshot": record.job_profile_snapshot,
                "question_count": state.question_count,
                "answered_count": len(state.answers),
                "has_report": report is not None,
                "total_score": report.total_score if report is not None else None,
            }
        )

    sessions.sort(key=lambda item: (item["created_at"], item["record_id"]), reverse=True)
    invalid_files.sort(key=lambda item: item["file"])
    return ok(
        {
            "sessions": sessions,
            "count": len(sessions),
            "invalid_files": invalid_files,
        }
    )


__all__ = [
    "DEFAULT_SESSIONS_DIR",
    "create_session_record",
    "list_sessions",
    "load_session",
    "new_session_id",
    "save_session",
]
