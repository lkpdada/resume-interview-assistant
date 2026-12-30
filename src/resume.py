"""成员 3：简历解析与优化模块（F1/F2/F3/F4）。

依赖：
  - src.contracts：ResumeAnalysis / ErrorCode / ok / fail
  - src.llm_client：LLMClient.chat_json
说明：成员 2 的 prompts.py 目前只有 interviewer/evaluator/coach 三类角色，
暂无简历诊断模板；本模块内置临时诊断 Prompt，待成员 2 补充后可迁移。
"""

from __future__ import annotations

import io
import os
from typing import Any

from src.contracts import (
    EnvelopeDict,
    ErrorCode,
    ResumeAnalysis,
    fail,
    ok,
)
from src.llm_client import LLMClient

MAX_TEXT_LEN = 20000
SUPPORTED_EXT = {".docx"}

RESUME_DIAGNOSIS_SYSTEM_PROMPT = """你是简历诊断与优化师。对照岗位JD分析简历，只输出一个 JSON 对象，字段严格如下：
{
  "resume_summary": "一句话概括候选人背景（非空）",
  "jd_requirements": ["JD核心要求1"],
  "match_items": [
    {"requirement": "JD要求", "evidence": ["简历证据1"], "gap": "差距说明或null", "risk": "风险项或null"}
  ],
  "rewrite_pairs": [
    {"original": "简历原表述", "suggested": "按STAR改写的建议稿", "pending_facts": ["[待确认]需用户补充的事实"]}
  ],
  "missing_info": ["简历缺失但JD要求的信息"],
  "status": "ok"
}
硬约束：
1. 简历中没有证据时，evidence 用空数组 []，gap 写“简历未体现”，不得写成“候选人不会”。
2. 改写只基于简历已有事实；任何新增事实必须标 [待确认] 并列入 pending_facts。
3. 禁止虚构学历、公司、经历、数据。
4. 只输出 JSON，不要 markdown 代码块，不要解释。"""


def validate_text(text: Any, field_name: str) -> tuple[bool, str]:
    """F1：文本校验。"""
    if not isinstance(text, str):
        return False, f"{field_name}必须是文本。"
    if not text.strip():
        return False, f"{field_name}不能为空。"
    if len(text) > MAX_TEXT_LEN:
        return False, f"{field_name}超过 {MAX_TEXT_LEN} 字，请精简后重试。"
    return True, ""


def parse_docx_bytes(content: bytes) -> EnvelopeDict:
    """F2：解析 .docx 的正文段落 + 表格文字。"""
    try:
        from docx import Document
    except ImportError:
        return fail(ErrorCode.CONFIG_ERROR, "缺少 python-docx 依赖，请先按 README 安装。")

    try:
        doc = Document(io.BytesIO(content))
    except Exception:
        return fail(ErrorCode.PARSE_FAILED, "DOCX 解析失败：文件可能已加密、损坏或不是有效 .docx。")

    parts: list[str] = []
    for p in doc.paragraphs:
        if p.text and p.text.strip():
            parts.append(p.text.strip())
    for table in doc.tables:
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text and c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    text = "\n".join(parts).strip()
    if not text:
        return fail(ErrorCode.PARSE_FAILED, "DOCX 中未提取到正文或表格文字（可能是纯图片/扫描件）。")
    return ok({"text": text})


def handle_upload(filename: str, content: bytes) -> EnvelopeDict:
    """F2 上传入口：先判扩展名，再解析。"""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext != ".docx":
        return fail(
            ErrorCode.UNSUPPORTED_FORMAT,
            f"仅支持 .docx，收到 {ext or '无扩展名'}；不支持 .pdf/.doc/OCR/加密或损坏文件。",
        )
    return parse_docx_bytes(content)


def analyze_resume(
    resume_text: str,
    jd_text: str,
    *,
    client: LLMClient | None = None,
) -> EnvelopeDict:
    """F3 + F4：调用模型做匹配诊断与 STAR 改写，返回统一信封。"""
    for text, name in ((resume_text, "简历"), (jd_text, "岗位JD")):
        ok_flag, msg = validate_text(text, name)
        if not ok_flag:
            return fail(ErrorCode.INPUT_INVALID, msg)

    llm = client or LLMClient()
    messages = [
        {"role": "system", "content": RESUME_DIAGNOSIS_SYSTEM_PROMPT},
        {"role": "user", "content": f"【岗位JD】\n{jd_text.strip()}\n\n【简历】\n{resume_text.strip()}"},
    ]
    resp = llm.chat_json(messages, schema=ResumeAnalysis, temperature=0.2)
    if resp["state"] != "success":
        return resp
    return ok(resp["data"]["content"])


__all__ = [
    "MAX_TEXT_LEN",
    "SUPPORTED_EXT",
    "RESUME_DIAGNOSIS_SYSTEM_PROMPT",
    "validate_text",
    "parse_docx_bytes",
    "handle_upload",
    "analyze_resume",
]