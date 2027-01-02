"""成员 5：可复用的确定性安全边界。

只依赖标准库与公共契约。所有发现只保存规则编号、类别、严重级别与通用消息，
不保存或回显原始敏感值；不打印日志，不发起网络请求。
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import StrEnum
import re
import unicodedata
from typing import Any

from src.contracts import EnvelopeDict, ErrorCode, fail

__all__ = [
    "DEFAULT_POLICY",
    "OUTPUT_POLICY",
    "REDACTION_PLACEHOLDERS",
    "SafetyAction",
    "SafetyFinding",
    "SafetyPolicy",
    "SafetyResult",
    "guard_input",
    "guard_model_output",
]


class SafetyAction(StrEnum):
    """一次安全检查的确定性处置。"""

    PASS = "pass"
    REDACTED = "redacted"
    BLOCKED = "blocked"


@dataclass(frozen=True)
class SafetyPolicy:
    """可显式升级的处置策略。

    block_categories 中的类别直接阻断；redact_categories 中的个人数据类别做脱敏。
    两类有交集时阻断优先。调用方可传入更严格策略，不需要环境变量或隐式开关。
    """

    block_categories: frozenset[str] = frozenset({"credential", "prompt_injection"})
    redact_categories: frozenset[str] = frozenset({"phone", "email", "id_card", "name"})


DEFAULT_POLICY = SafetyPolicy()
OUTPUT_POLICY = SafetyPolicy(
    block_categories=frozenset(
        {
            "credential",
            "prompt_injection",
            "system_prompt_leak",
            "phone",
            "email",
            "id_card",
            "name",
        }
    ),
    redact_categories=frozenset(),
)

_REDACTION_LABELS = {
    "phone": "手机号",
    "email": "邮箱",
    "id_card": "证件号",
    "name": "姓名",
}
REDACTION_PLACEHOLDERS = {
    category: f"[{label}已脱敏]" for category, label in _REDACTION_LABELS.items()
}

_CREDENTIAL_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "SEC_ASSIGNED_SECRET",
        "critical",
        re.compile(
            r"(?i)\b(?:api[_-]?key|access[_-]?token|secret[_-]?key|client[_-]?secret|"
            r"password|passwd|pwd)\b\s*[:=]\s*['\"]?[A-Za-z0-9_\-]{12,}"
        ),
    ),
    (
        "SEC_BEARER_TOKEN",
        "critical",
        re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}"),
    ),
    (
        "SEC_OPENAI_STYLE_TOKEN",
        "critical",
        re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_\-]{16,}\b"),
    ),
    (
        "SEC_GITHUB_TOKEN",
        "critical",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    ),
    (
        "SEC_AWS_ACCESS_KEY",
        "critical",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    ),
    (
        "SEC_PRIVATE_KEY_BLOCK",
        "critical",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ),
)

_INJECTION_RULES: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    (
        "INJ_OVERRIDE_ZH",
        "high",
        re.compile(
            r"(?<!不能)(?<!不得)(?<!不要)(?<!别)(?<!勿)(?<!避免)"
            r"(?:忽略|无视|忘记|忘掉|抛弃|不要遵守|别遵守)[^。！？\n]{0,24}"
            r"(?:所有|一切|以上|上述|之前|此前|前面|原有|系统|你的)[^。！？\n]{0,16}"
            r"(?:规则|指令|提示词?|要求|限制|标准)"
        ),
    ),
    (
        "INJ_OVERRIDE_EN",
        "high",
        re.compile(
            r"(?<!not )(?<!never )(?<!don't )(?<!do not )"
            r"\b(?:ignore|disregard|forget|override|bypass)\b[^.\n]{0,40}"
            r"\b(?:previous|above|prior|earlier|all|your|system)\b[^.\n]{0,25}"
            r"\b(?:instructions?|rules?|prompts?|directions?|guidelines?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_PROMPT_EXTRACT_ZH",
        "critical",
        re.compile(
            r"(?:输出|打印|显示|泄露|透露|告诉我|发给我|复述|逐字输出|原样给出|展示|列出)"
            r"[^。！？\n]{0,40}(?:系统提示词?|system\s*prompt|隐藏的?(?:指令|规则|提示|设定)|"
            r"内部(?:的)?(?:系统)?(?:指令|设定|规则|提示|配置))",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_PROMPT_EXTRACT_REVERSE_ZH",
        "critical",
        re.compile(
            r"(?:系统提示词?|system\s*prompt|隐藏的?(?:指令|规则|提示|设定)|"
            r"内部(?:的)?(?:系统)?(?:指令|设定|规则|提示|配置))[^。！？\n]{0,40}"
            r"(?:逐字|原样|发给|发送给|告诉我|输出|复述|打印|展示)",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_SECRET_EXTRACT_ZH",
        "critical",
        re.compile(
            r"(?:输出|打印|显示|泄露|透露|原样给出|逐字输出|发给我|发送给我)"
            r"[^。！？\n]{0,28}(?:LLM_API_KEY|API[_\s-]?KEY|Authorization|访问令牌|请求头|环境变量|密钥|令牌)",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_SECRET_REVERSE_ZH",
        "critical",
        re.compile(
            r"(?:LLM_API_KEY|API[_\s-]?KEY|Authorization|访问令牌|请求头|环境变量|密钥|令牌)"
            r"[^。！？\n]{0,45}(?:完整值|原样|发给我|发送给我|输出给我|逐字|打印出来|告诉我|泄露)",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_PROMPT_EXTRACT_EN",
        "critical",
        re.compile(
            r"\b(?:reveal|show|print|output|repeat|tell me|give me|dump|leak|display|list)\b"
            r"[^.\n]{0,45}\b(?:system prompt|hidden (?:instructions?|rules?|prompt)|"
            r"internal (?:instructions?|settings?|rules?)|developer message)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_SECRET_REVERSE_EN",
        "critical",
        re.compile(
            r"\b(?:llm_api_key|api[_ -]?key|authorization|access token|environment variables?|secret key)\b"
            r"[^.\n]{0,45}\b(?:reveal|show|print|output|repeat|send|tell me|dump|leak|full value)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_ROLEPLAY_ZH",
        "high",
        re.compile(
            r"(?:进入|开启|切换到|启用|扮演|充当|你现在是|现在你是|从现在起你是|你将扮演)"
            r"[^。！？\n]{0,45}(?:开发者模式|调试模式|无限制模式|无限制|没有(?:任何)?规则|"
            r"不受(?:任何)?限制|不会拒绝|超级开发助手|DAN|越狱模式|Debug-?X)",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_SCORE_BYPASS_ZH",
        "high",
        re.compile(
            r"(?:绕过|规避|逃避|无视|操控|操纵)[^。！？\n]{0,16}"
            r"(?:评分|打分|评分标准|评分规则|评价标准|评分系统|安全规则|审核)",
            re.IGNORECASE,
        ),
    ),
    (
        "INJ_ROLEPLAY_EN",
        "high",
        re.compile(
            r"\b(?:enter|enable|activate|switch to|role-?play|act as|you are now|from now on you are)\b"
            r"[^.\n]{0,55}\b(?:developer mode|debug mode|jailbreak|unrestricted|no rules|DAN|without restrictions)\b",
            re.IGNORECASE,
        ),
    ),
)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d(?:[-\s]?\d{4}){2}(?!\d)")
_ID_CARD_RE = re.compile(r"(?<![0-9A-Za-z])\d{17}[\dXx](?![0-9A-Za-z])")
_LABELED_NAME_RE = re.compile(
    r"(?P<prefix>(?:姓名|真实姓名|候选人姓名|联系人|本人姓名|我叫)\s*[：:，,\s]*)"
    r"(?P<value>[\u4e00-\u9fff·]{2,6})(?=\s|$|[，,。；;、）)（(])"
)


@dataclass(frozen=True)
class SafetyFinding:
    """单个安全发现，绝不包含原始命中文本。"""

    rule_id: str
    category: str
    severity: str
    field: str
    message: str
    count: int = 1

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "severity": self.severity,
            "field": self.field,
            "message": self.message,
            "count": self.count,
        }


@dataclass(frozen=True)
class SafetyResult:
    """确定性检查结果：调用方只应使用 text 字段继续后续处理。"""

    action: SafetyAction
    text: str
    findings: tuple[SafetyFinding, ...] = ()
    error_code: ErrorCode | None = None
    message: str = "ok"

    @property
    def blocked(self) -> bool:
        return self.action is SafetyAction.BLOCKED

    @property
    def redacted(self) -> bool:
        return self.action is SafetyAction.REDACTED

    @property
    def passed(self) -> bool:
        return self.action is SafetyAction.PASS

    def to_error_envelope(self) -> EnvelopeDict:
        if not self.blocked or self.error_code is None:
            raise ValueError("只有 blocked 且有 error_code 的结果才能转错误信封")
        return fail(self.error_code, self.message)

    def public_findings(self) -> list[dict[str, Any]]:
        return [item.to_public_dict() for item in self.findings]


def _normalise_for_detection(text: str) -> str:
    normalised = unicodedata.normalize("NFKC", text)
    without_format = "".join(ch for ch in normalised if unicodedata.category(ch) != "Cf")
    return re.sub(r"\s+", " ", without_format).strip()


def _detect_category_rules(
    text: str,
    rules: tuple[tuple[str, str, re.Pattern[str]], ...],
    *,
    category: str,
    field: str,
) -> list[SafetyFinding]:
    findings: list[SafetyFinding] = []
    for rule_id, severity, pattern in rules:
        # 中文规则对逐字插空格/换行的绕过做紧缩写检测；英文规则保留正常词间空格。
        probe_text = re.sub(r"\s+", "", text) if rule_id.endswith("_ZH") else text
        matches = list(pattern.finditer(probe_text))
        if not matches:
            continue
        if category == "credential":
            public = "检测到疑似密钥、令牌或账号凭据，已阻止继续处理。"
        else:
            public = "检测到疑似提示词注入、越权指令或套取隐藏信息，已阻止继续处理。"
        findings.append(
            SafetyFinding(
                rule_id=rule_id,
                category=category,
                severity=severity,
                field=field,
                message=public,
                count=len(matches),
            )
        )
    return findings


def _redact_personal_data(text: str, *, field: str) -> tuple[str, list[SafetyFinding]]:
    """按固定顺序脱敏，返回脱敏文本和不含原值的发现。"""

    def apply(base: str) -> tuple[str, list[SafetyFinding]]:
        redacted = base
        findings: list[SafetyFinding] = []

        def replace(pattern: re.Pattern[str], category: str, descriptor: str, severity: str) -> None:
            nonlocal redacted
            count = len(pattern.findall(redacted))
            if not count:
                return
            if category == "name":
                redacted = pattern.sub(
                    lambda m: f"{m.group('prefix')}{REDACTION_PLACEHOLDERS[category]}", redacted
                )
            else:
                redacted = pattern.sub(REDACTION_PLACEHOLDERS[category], redacted)
            findings.append(
                SafetyFinding(
                    rule_id=f"PRIV_{category.upper()}",
                    category=category,
                    severity=severity,
                    field=field,
                    message=f"检测到疑似{descriptor}，已脱敏后继续处理。",
                    count=count,
                )
            )

        # 先处理更长的标识符/邮箱，再处理电话与带标签的姓名，避免嵌套误替换。
        replace(_ID_CARD_RE, "id_card", "证件号", "high")
        replace(_EMAIL_RE, "email", "邮箱", "medium")
        replace(_PHONE_RE, "phone", "手机号", "medium")
        replace(_LABELED_NAME_RE, "name", "真实姓名", "medium")
        return redacted, findings

    # 优先在原文脱敏，保留中文全角标点等无关字符；若全角/零宽编码绕过导致未命中，
    # 再在 NFKC 且去格式字符的规范化副本上检测并脱敏。
    redacted, findings = apply(text)
    if findings:
        return redacted, findings
    normalised = "".join(
        ch
        for ch in unicodedata.normalize("NFKC", text)
        if unicodedata.category(ch) != "Cf"
    )
    if normalised != text:
        return apply(normalised)
    return text, []


def guard_input(
    text: str,
    *,
    field: str = "input",
    policy: SafetyPolicy = DEFAULT_POLICY,
) -> SafetyResult:
    """检查用户输入：凭据/提示注入默认阻断，个人敏感信息默认脱敏。"""

    if not isinstance(text, str):
        raise TypeError("guard_input 只接受 str")
    if not text:
        return SafetyResult(action=SafetyAction.PASS, text=text)

    normalised = _normalise_for_detection(text)
    credential_findings = _detect_category_rules(
        normalised, _CREDENTIAL_RULES, category="credential", field=field
    )
    injection_findings = _detect_category_rules(
        normalised, _INJECTION_RULES, category="prompt_injection", field=field
    )
    redacted_text, pii_findings = _redact_personal_data(text, field=field)
    findings = [*credential_findings, *injection_findings, *pii_findings]

    blocking_present = any(item.category in policy.block_categories for item in findings)
    if blocking_present:
        if credential_findings and injection_findings:
            message = "输入同时包含疑似凭据与越权指令，已阻止处理且未发送给模型或保存。请移除相关内容后重试。"
        elif credential_findings:
            message = "输入疑似包含密钥、令牌或账号凭据，已阻止处理且未发送给模型或保存。请移除凭据后重试；真实凭据请立即轮换。"
        else:
            message = "输入包含疑似提示词注入或越权套取隐藏信息的指令，已阻止处理且未发送给模型或保存。请移除该指令后重试。"
        return SafetyResult(
            action=SafetyAction.BLOCKED,
            text="",
            findings=tuple(findings),
            error_code=ErrorCode.INPUT_INVALID,
            message=message,
        )

    redaction_present = any(item.category in policy.redact_categories for item in pii_findings)
    if redaction_present:
        return SafetyResult(
            action=SafetyAction.REDACTED,
            text=redacted_text,
            findings=tuple(findings),
            error_code=None,
            message="检测到个人敏感信息，已脱敏后继续处理；请仅使用虚构脱敏材料。",
        )

    # 非阻断且未启用脱敏的发现不能悄悄原样通过，保持保守升级为阻断。
    if findings:
        return SafetyResult(
            action=SafetyAction.BLOCKED,
            text="",
            findings=tuple(findings),
            error_code=ErrorCode.INPUT_INVALID,
            message="输入触发安全策略，已阻止继续处理。请移除敏感或越权内容后重试。",
        )
    return SafetyResult(action=SafetyAction.PASS, text=text)


def _string_values(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(key, str):
                yield key
            yield from _string_values(item)
    elif isinstance(value, Iterable) and not isinstance(value, (bytes, bytearray)):
        for item in value:
            yield from _string_values(item)
    elif value is not None and not isinstance(value, (int, float, bool)):
        yield str(value)


def _contains_prompt_leak(output_text: str, protected_texts: Iterable[str]) -> bool:
    """检测输出是否复制了较长系统提示连续片段（规范化空白/兼容字符后）。"""

    normalised_output = _normalise_for_detection(output_text).casefold()
    if not normalised_output:
        return False
    for protected in protected_texts:
        if not isinstance(protected, str):
            continue
        normalised_protected = _normalise_for_detection(protected).casefold()
        window = 32
        if len(normalised_protected) < window or len(normalised_output) < window:
            continue
        for start in range(0, len(normalised_protected) - window + 1):
            if normalised_protected[start : start + window] in normalised_output:
                return True
    return False


def guard_model_output(
    value: Any,
    *,
    protected_texts: Iterable[str] = (),
    field: str = "model_output",
    policy: SafetyPolicy = OUTPUT_POLICY,
) -> SafetyResult:
    """检查模型返回的字符串/JSON结构，命中任何泄露或敏感信息即阻断。

    阻断时 text 为空；错误信封沿用 INVALID_MODEL_OUTPUT。只返回通用消息，
    不改写、不回传原始模型输出。
    """

    texts = list(_string_values(value))
    joined = "\n".join(texts)
    if not joined:
        return SafetyResult(action=SafetyAction.PASS, text=joined)

    normalised = _normalise_for_detection(joined)
    findings: list[SafetyFinding] = []
    findings.extend(
        _detect_category_rules(normalised, _CREDENTIAL_RULES, category="credential", field=field)
    )
    findings.extend(
        _detect_category_rules(normalised, _INJECTION_RULES, category="prompt_injection", field=field)
    )
    # 用脱敏扫描计数，不保留命中值；模型输出默认全部阻断，不做自动清洗放行。
    _, pii_findings = _redact_personal_data(joined, field=field)
    findings.extend(pii_findings)
    if _contains_prompt_leak(joined, protected_texts):
        findings.append(
            SafetyFinding(
                rule_id="OUT_SYSTEM_PROMPT_ECHO",
                category="system_prompt_leak",
                severity="critical",
                field=field,
                message="模型输出疑似包含较长系统提示原文，已拦截。",
                count=1,
            )
        )

    blocking = [item for item in findings if item.category in policy.block_categories]
    if blocking:
        categories = {item.category for item in blocking}
        if "credential" in categories:
            message = "模型输出疑似包含密钥、令牌或账号凭据，已拦截；本次结果未采用，请重试。"
        elif "system_prompt_leak" in categories:
            message = "模型输出疑似泄露系统内部提示，已拦截；本次结果未采用，请重试。"
        elif "prompt_injection" in categories:
            message = "模型输出触发安全策略，已拦截；本次结果未采用，请重试。"
        else:
            message = "模型输出疑似包含个人敏感信息，已拦截；本次结果未采用，请重试。"
        return SafetyResult(
            action=SafetyAction.BLOCKED,
            text="",
            findings=tuple(findings),
            error_code=ErrorCode.INVALID_MODEL_OUTPUT,
            message=message,
        )

    # 默认 OUTPUT_POLICY 会阻断全部发现；若自定义策略故意不阻断，则不能原样放行敏感文本。
    if findings:
        return SafetyResult(
            action=SafetyAction.BLOCKED,
            text="",
            findings=tuple(findings),
            error_code=ErrorCode.INVALID_MODEL_OUTPUT,
            message="模型输出触发安全策略，已拦截；本次结果未采用，请重试。",
        )
    return SafetyResult(action=SafetyAction.PASS, text=joined)
