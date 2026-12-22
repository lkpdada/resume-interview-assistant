from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src import history_store
from src.history_store import (
    create_session_record,
    list_sessions,
    load_session,
    save_session,
)


def _record(identifier: str, *, when: datetime | None = None, mode: str = "immediate"):
    return create_session_record(
        job_profile="后端开发实习生\n要求熟悉 Python 与 SQL",
        resume="虚构脱敏样例：做过课程图书管理项目，负责后端接口。",
        feedback_mode=mode,
        question_count=5,
        resume_points=["负责后端接口"],
        session_id=identifier,
        created_at=when or datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
    )


def test_save_and_load_roundtrip_as_utf8_json(tmp_path: Path) -> None:
    record = _record("s_demo_001", mode="deferred")
    saved = save_session(record, sessions_dir=tmp_path)
    assert saved["state"] == "success"
    assert saved["error_code"] is None
    assert saved["data"]["record_id"] == "s_demo_001"
    assert saved["data"]["saved"] is True

    path = tmp_path / "s_demo_001.json"
    raw = path.read_text(encoding="utf-8")
    assert "虚构脱敏样例" in raw  # 中文不转成 ASCII 转义，便于人工核对
    assert json.loads(raw)["feedback_mode"] == "deferred"
    assert [item.name for item in tmp_path.iterdir()] == ["s_demo_001.json"]

    loaded = load_session("s_demo_001", sessions_dir=tmp_path)
    assert loaded["state"] == "success"
    assert loaded["error_code"] is None
    assert loaded["data"]["record"] == record.model_dump(mode="json")
    assert loaded["data"]["record"]["interview_state"]["questions"] == []


def test_save_overwrites_same_record_but_never_touches_another(tmp_path: Path) -> None:
    first = _record("s_demo_001")
    second = _record("s_demo_002")
    assert save_session(first, sessions_dir=tmp_path)["state"] == "success"
    assert save_session(second, sessions_dir=tmp_path)["state"] == "success"
    before = (tmp_path / "s_demo_002.json").read_text(encoding="utf-8")

    first.display_status = "completed"
    assert save_session(first, sessions_dir=tmp_path)["state"] == "success"
    loaded = load_session("s_demo_001", sessions_dir=tmp_path)
    assert loaded["data"]["record"]["display_status"] == "completed"
    assert (tmp_path / "s_demo_002.json").read_text(encoding="utf-8") == before
    assert not list(tmp_path.glob("*.tmp"))

    refused = _record("s_demo_001")
    refused.display_status = "refused-overwrite"
    result = save_session(refused, sessions_dir=tmp_path, overwrite=False)
    assert result["state"] == "error"
    assert result["error_code"] == "STORAGE_ERROR"
    still = load_session("s_demo_001", sessions_dir=tmp_path)
    assert still["data"]["record"]["display_status"] == "completed"


def test_load_missing_and_invalid_ids_are_readable_errors(tmp_path: Path) -> None:
    missing = load_session("s_missing", sessions_dir=tmp_path)
    assert missing["state"] == "error"
    assert missing["error_code"] == "NOT_FOUND"
    for identifier in ("../secret", "..\\secret", "a/b", "a.json", "", "x" * 129):
        result = load_session(identifier, sessions_dir=tmp_path)
        assert result["state"] == "error"
        assert result["error_code"] == "INPUT_INVALID"
    # 写入非法 ID 也不会在目录外生成文件
    bad = _record("s_valid").model_dump(mode="json")
    bad["record_id"] = "../escape"
    result = save_session(bad, sessions_dir=tmp_path)
    assert result["state"] == "error"
    assert result["error_code"] == "INPUT_INVALID"
    assert not (tmp_path.parent / "escape.json").exists()


def test_empty_or_absent_store_lists_empty(tmp_path: Path) -> None:
    not_created = tmp_path / "not-yet"
    result = list_sessions(sessions_dir=not_created)
    assert result == {
        "state": "success",
        "data": {"sessions": [], "count": 0, "invalid_files": []},
        "error_code": None,
        "message": "ok",
    }
    assert not not_created.exists()


def test_list_is_newest_first_and_ignores_temporary_files(tmp_path: Path) -> None:
    base = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    old = _record("s_old", when=base)
    new = _record("s_new", when=base + timedelta(minutes=5), mode="deferred")
    new.interview_state.answers.append("回答一")
    new.interview_state.scores.append(None)
    for record in (old, new):
        assert save_session(record, sessions_dir=tmp_path)["state"] == "success"
    (tmp_path / ".s_new.123.tmp").write_text("{not-json", encoding="utf-8")
    result = list_sessions(sessions_dir=tmp_path)
    assert result["state"] == "success"
    assert result["data"]["count"] == 2
    assert [item["record_id"] for item in result["data"]["sessions"]] == ["s_new", "s_old"]
    summary = result["data"]["sessions"][0]
    assert summary["feedback_mode"] == "deferred"
    assert summary["answered_count"] == 1
    assert summary["total_score"] is None
    assert summary["has_report"] is False
    assert result["data"]["invalid_files"] == []


def test_corrupt_file_is_preserved_and_does_not_break_list(tmp_path: Path) -> None:
    good = _record("s_good")
    assert save_session(good, sessions_dir=tmp_path)["state"] == "success"
    broken = tmp_path / "s_broken.json"
    broken.write_text("{ 这不是完整 JSON", encoding="utf-8")
    before = broken.read_text(encoding="utf-8")

    loaded = load_session("s_broken", sessions_dir=tmp_path)
    assert loaded["state"] == "error"
    assert loaded["error_code"] == "STORAGE_ERROR"
    assert "未被修改" in loaded["message"]
    listed = list_sessions(sessions_dir=tmp_path)
    assert listed["state"] == "success"
    assert [item["record_id"] for item in listed["data"]["sessions"]] == ["s_good"]
    assert listed["data"]["invalid_files"] == [
        {"file": "s_broken.json", "reason": "文件不可读或不符合契约"}
    ]
    assert broken.read_text(encoding="utf-8") == before

    invalid_shape = tmp_path / "s_bad_shape.json"
    invalid_shape.write_text('{"record_id":"s_bad_shape"}', encoding="utf-8")
    invalid = load_session("s_bad_shape", sessions_dir=tmp_path)
    assert invalid["state"] == "error"
    assert invalid["error_code"] == "STORAGE_ERROR"


def test_failed_atomic_replace_keeps_original_and_cleans_temp(
    tmp_path: Path, monkeypatch
) -> None:
    original = _record("s_atomic", mode="immediate")
    assert save_session(original, sessions_dir=tmp_path)["state"] == "success"
    target = tmp_path / "s_atomic.json"
    original_bytes = target.read_bytes()

    replacement = _record("s_atomic", mode="deferred")

    def fail_replace(src, dst):
        raise PermissionError("simulated locked target")

    monkeypatch.setattr(history_store.os, "replace", fail_replace)
    failed = save_session(replacement, sessions_dir=tmp_path)
    assert failed["state"] == "error"
    assert failed["error_code"] == "STORAGE_ERROR"
    assert target.read_bytes() == original_bytes
    assert [item.name for item in tmp_path.iterdir()] == ["s_atomic.json"]
    loaded = load_session("s_atomic", sessions_dir=tmp_path)
    assert loaded["data"]["record"]["feedback_mode"] == "immediate"


def test_save_rejects_invalid_mapping_without_writing(tmp_path: Path) -> None:
    result = save_session({"record_id": "s_invalid"}, sessions_dir=tmp_path)
    assert result["state"] == "error"
    assert result["error_code"] == "INPUT_INVALID"
    assert "未写入" in result["message"]
    assert list(tmp_path.iterdir()) == []


def test_new_session_id_is_unique_and_path_safe() -> None:
    first = history_store.new_session_id()
    second = history_store.new_session_id()
    assert first != second
    assert history_store._RECORD_ID_RE.fullmatch(first)
    assert history_store._RECORD_ID_RE.fullmatch(second)
