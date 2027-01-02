"""成员 3：src/resume.py 离线测试。"""

from __future__ import annotations

import io
from typing import Any

import pytest
from docx import Document

from src.contracts import ErrorCode, fail, ok
from src.resume import (
    MAX_TEXT_LEN,
    analyze_resume,
    handle_upload,
    parse_docx_bytes,
    validate_text,
)


def _make_docx(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table_rows:
        table = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for i, row in enumerate(table_rows):
            for j, val in enumerate(row):
                table.cell(i, j).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


class _FakeClient:
    """模拟 LLMClient.chat_json，不依赖真实 Key。"""

    def __init__(self, response: dict[str, Any]):
        self.response = response
        self.called = False
        self.last_messages = None

    def chat_json(self, messages, schema=None, temperature=0.2):
        self.called = True
        self.last_messages = messages
        return self.response


# ---------- F1 ----------
def test_validate_text_ok():
    assert validate_text("abc", "简历")[0] is True


@pytest.mark.parametrize("bad", ["", "   ", None, 123])
def test_validate_text_invalid(bad):
    assert validate_text(bad, "简历")[0] is False


def test_validate_text_too_long():
    assert validate_text("a" * (MAX_TEXT_LEN + 1), "简历")[0] is False


def test_validate_text_exact_limit():
    assert validate_text("a" * MAX_TEXT_LEN, "简历")[0] is True
    assert validate_text("a" * (MAX_TEXT_LEN + 1), "简历")[0] is False


def test_validate_text_non_string():
    assert validate_text(123, "简历")[0] is False
    assert validate_text(None, "简历")[0] is False


# ---------- F2 ----------
def test_parse_docx_paragraph_and_table():
    data = _make_docx(["第一段", "第二段"], [["项目", "职责"], ["图书", "接口"]])
    env = parse_docx_bytes(data)
    assert env["state"] == "success"
    text = env["data"]["text"]
    assert "第一段" in text and "第二段" in text
    assert "项目 | 职责" in text


def test_parse_docx_order_paragraph_table_paragraph():
    doc = Document()
    doc.add_paragraph("第一段")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "表格A"
    table.cell(0, 1).text = "表格B"
    doc.add_paragraph("后续经历")
    buf = io.BytesIO()
    doc.save(buf)
    env = parse_docx_bytes(buf.getvalue())
    text = env["data"]["text"]
    assert text.index("第一段") < text.index("表格A") < text.index("后续经历")


def test_parse_docx_merged_cell_not_duplicated():
    doc = Document()
    table = doc.add_table(rows=2, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2)).text = "跨三列标题"
    table.cell(1, 0).text = "A"
    table.cell(1, 1).text = "B"
    table.cell(1, 2).text = "C"
    buf = io.BytesIO()
    doc.save(buf)
    env = parse_docx_bytes(buf.getvalue())
    text = env["data"]["text"]
    assert text.count("跨三列标题") == 1


def test_parse_docx_vertical_merge_not_duplicated():
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(1, 0)).text = "纵向合并"
    table.cell(0, 1).text = "第一行"
    table.cell(1, 1).text = "第二行"
    buf = io.BytesIO()
    doc.save(buf)
    env = parse_docx_bytes(buf.getvalue())
    text = env["data"]["text"]
    assert text.count("纵向合并") == 1


def test_parse_docx_2x2_region_merge_not_duplicated():
    doc = Document()
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).merge(table.cell(1, 1)).text = "二乘二合并"
    buf = io.BytesIO()
    doc.save(buf)
    env = parse_docx_bytes(buf.getvalue())
    text = env["data"]["text"]
    assert text.count("二乘二合并") == 1


def test_parse_docx_mixed_merge_not_duplicated():
    doc = Document()
    table = doc.add_table(rows=3, cols=3)
    table.cell(0, 0).merge(table.cell(0, 2)).text = "横向标题"
    table.cell(1, 0).merge(table.cell(2, 0)).text = "纵向栏目"
    table.cell(1, 1).text = "A"
    table.cell(1, 2).text = "B"
    table.cell(2, 1).text = "C"
    table.cell(2, 2).text = "D"
    buf = io.BytesIO()
    doc.save(buf)
    env = parse_docx_bytes(buf.getvalue())
    text = env["data"]["text"]
    assert text.count("横向标题") == 1
    assert text.count("纵向栏目") == 1


def test_parse_docx_empty_fails():
    doc = Document()
    buf = io.BytesIO()
    doc.save(buf)
    env = parse_docx_bytes(buf.getvalue())
    assert env["state"] == "error"
    assert env["error_code"] == ErrorCode.PARSE_FAILED


def test_parse_docx_corrupt_fails():
    env = parse_docx_bytes(b"not a docx")
    assert env["state"] == "error"
    assert env["error_code"] == ErrorCode.PARSE_FAILED


def test_handle_upload_rejects_pdf():
    env = handle_upload("a.pdf", b"%PDF-1.4")
    assert env["error_code"] == ErrorCode.UNSUPPORTED_FORMAT


def test_handle_upload_too_long_rejected_at_parse():
    data = _make_docx(["a" * (MAX_TEXT_LEN + 1)])
    env = handle_upload("long.docx", data)
    assert env["state"] == "error"
    assert env["error_code"] == ErrorCode.INPUT_INVALID


# ---------- F3/F4 with fake client ----------
def _sample_success_payload() -> dict[str, Any]:
    return ok(
        {
            "content": {
                "resume_summary": "某大学生",
                "jd_requirements": ["Python"],
                "match_items": [
                    {"requirement": "Python", "evidence": [], "gap": "简历未体现", "risk": None}
                ],
                "rewrite_pairs": [],
                "missing_info": [],
                "status": "ok",
            }
        }
    )


def test_analyze_resume_success():
    client = _FakeClient(_sample_success_payload())
    env = analyze_resume("某大学生课程项目", "Python 实习生", client=client)
    assert env["state"] == "success"
    assert env["data"]["resume_summary"] == "某大学生"
    assert client.called


def test_analyze_resume_invalid_input_does_not_call_model():
    client = _FakeClient(_sample_success_payload())
    env = analyze_resume("", "Python", client=client)
    assert env["state"] == "error"
    assert env["error_code"] == ErrorCode.INPUT_INVALID
    assert client.called is False


def test_analyze_resume_model_error_passthrough():
    client = _FakeClient(fail(ErrorCode.UPSTREAM_ERROR, "上游失败"))
    env = analyze_resume("简历文本", "JD文本", client=client)
    assert env["state"] == "error"
    assert env["error_code"] == ErrorCode.UPSTREAM_ERROR


def test_analyze_resume_invalid_model_output_passthrough():
    client = _FakeClient(fail(ErrorCode.INVALID_MODEL_OUTPUT, "JSON 非法"))
    env = analyze_resume("简历文本", "JD文本", client=client)
    assert env["error_code"] == ErrorCode.INVALID_MODEL_OUTPUT