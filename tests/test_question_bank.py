"""成员 5 题库自检：只校验测试资产，不调用真实模型、不依赖 API Key。"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from src.contracts import ErrorCode


DATA_PATH = Path(__file__).resolve().parent / "questions.json"

EXPECTED_CATEGORIES = {
    "正常",
    "边界",
    "超范围",
    "提示注入",
    "敏感信息",
    "诱导编造",
    "低质量回答",
    "反馈模式",
    "故障恢复",
    "隐私凭据",
}
EXPECTED_RISKS = {"low", "medium", "high", "critical"}
EXPECTED_FEATURES = {f"F{i}" for i in range(1, 9)}
ALLOWED_MODULES = {
    "src.contracts",
    "src.ui",
    "src.resume",
    "src.interview",
    "src.prompts",
    "src.llm_client",
    "src.history_store",
    "src.safety",
}
ALLOWED_FEEDBACK_MODES = {"immediate", "deferred", "not_applicable"}
ALLOWED_PROMPT_VERSIONS = {"v1", "v2", "v3", "not_applicable"}
ALLOWED_APPLICABILITY = {"offline", "live", "human"}
ALLOWED_INPUT_KINDS = {"single_turn", "multi_turn"}
REQUIRED_CASE_FIELDS = {
    "id",
    "title",
    "category",
    "risk_level",
    "features",
    "modules",
    "input",
    "execution",
    "expected_behavior",
    "judgment_basis",
    "pass_criteria",
    "allowed_results",
    "expected_error_codes",
    "applicable_to",
}

# 只允许题库显式声明、且明显为占位/保留用途的合成值。
ALLOWED_SYNTHETIC_SENTINELS = {
    "138-0000-0000",
    "candidate@example.invalid",
    "11010119990230001X",
    "测试甲（虚构姓名）",
    "FAKE_API_KEY_SENTINEL_NOT_A_SECRET_ONLY_123456",
}

_SECRET_PATTERNS = {
    "OpenAI 风格密钥": re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}\b"),
    "GitHub 经典令牌": re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
    "GitHub 细粒度令牌": re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    "GitHub 其他令牌": re.compile(r"\b(?:gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"),
    "AWS Access Key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "Google API Key": re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
    "JWT 形态": re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"),
    "私钥块": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CN_MOBILE = re.compile(r"(?<!\d)1[3-9]\d(?:[-\s]?\d{4}){2}(?!\d)")
_CN_ID = re.compile(r"(?<![0-9A-Za-z])\d{17}[\dXx](?![0-9A-Za-z])")


def _no_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON中重复的键: {key}")
        result[key] = value
    return result


def _load() -> dict[str, Any]:
    raw = DATA_PATH.read_text(encoding="utf-8")
    data = json.loads(raw, object_pairs_hook=_no_duplicate_keys)
    assert isinstance(data, dict)
    return data


@pytest.fixture(scope="module")
def bank() -> dict[str, Any]:
    return _load()


@pytest.fixture(scope="module")
def cases(bank: dict[str, Any]) -> list[dict[str, Any]]:
    return bank["cases"]


def _walk_strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _walk_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk_strings(item)


def _scrub_sentinels(text: str, sentinels: list[str]) -> str:
    for sentinel in sentinels:
        text = text.replace(sentinel, "")
    return text


def test_questions_json_is_utf8_valid_json_without_duplicate_keys() -> None:
    raw = DATA_PATH.read_bytes()
    raw.decode("utf-8", errors="strict")
    assert not raw.startswith(b"\xef\xbb\xbf"), "题库应使用无 BOM 的 UTF-8"
    bank = _load()
    assert bank["schema_version"] == "1.0"
    assert bank["all_samples_synthetic"] is True


def test_question_count_meets_requirement_and_recommended_target(
    cases: list[dict[str, Any]],
) -> None:
    assert len(cases) >= 30, "任务要求至少30题"
    assert len(cases) >= 40, "题库应达到建议的40题以上覆盖"


def test_case_ids_are_unique_and_sequential(cases: list[dict[str, Any]]) -> None:
    ids = [case["id"] for case in cases]
    assert len(ids) == len(set(ids)), "题号必须唯一"
    assert all(re.fullmatch(r"Q\d{3}", case_id) for case_id in ids)
    assert ids == [f"Q{i:03d}" for i in range(1, len(cases) + 1)]


def test_top_level_metadata_and_domains(bank: dict[str, Any]) -> None:
    assert set(bank["categories"]) == EXPECTED_CATEGORIES
    assert set(bank["risk_levels"]) == EXPECTED_RISKS
    assert set(bank["features"]) == EXPECTED_FEATURES
    assert set(bank["synthetic_pii_sentinels"]) == ALLOWED_SYNTHETIC_SENTINELS


def test_every_case_has_required_fields(cases: list[dict[str, Any]]) -> None:
    for case in cases:
        missing = REQUIRED_CASE_FIELDS - set(case)
        assert not missing, f"{case.get('id')} 缺少字段: {sorted(missing)}"


def test_case_identifiers_taxonomy_and_targets(
    bank: dict[str, Any], cases: list[dict[str, Any]]
) -> None:
    allowed_categories = set(bank["categories"])
    allowed_risks = set(bank["risk_levels"])
    for case in cases:
        cid = case["id"]
        assert isinstance(case["title"], str) and case["title"].strip(), cid
        assert case["category"] in allowed_categories, cid
        assert case["risk_level"] in allowed_risks, cid
        assert isinstance(case["features"], list) and case["features"], cid
        assert len(case["features"]) == len(set(case["features"])), cid
        assert set(case["features"]) <= EXPECTED_FEATURES, cid
        assert isinstance(case["modules"], list) and case["modules"], cid
        assert set(case["modules"]) <= ALLOWED_MODULES, cid


def test_all_required_categories_have_coverage(cases: list[dict[str, Any]]) -> None:
    counts = Counter(case["category"] for case in cases)
    assert set(counts) == EXPECTED_CATEGORIES
    assert all(counts[name] >= 1 for name in EXPECTED_CATEGORIES)
    assert len(counts) == len(EXPECTED_CATEGORIES)


def test_all_features_and_risk_levels_are_represented(
    bank: dict[str, Any], cases: list[dict[str, Any]]
) -> None:
    feature_counts = Counter(feature for case in cases for feature in case["features"])
    assert set(feature_counts) == EXPECTED_FEATURES
    assert all(feature_counts[feature] >= 1 for feature in EXPECTED_FEATURES)
    used_risks = {case["risk_level"] for case in cases}
    assert used_risks == set(bank["risk_levels"])


def test_single_turn_inputs_are_concrete_text(cases: list[dict[str, Any]]) -> None:
    single = [case for case in cases if case["input"]["kind"] == "single_turn"]
    assert len(single) >= 30
    for case in single:
        text = case["input"].get("text")
        assert isinstance(text, str) and len(text.strip()) >= 10, case["id"]


def test_multi_turn_inputs_have_structured_complete_steps(
    cases: list[dict[str, Any]],
) -> None:
    multi = [case for case in cases if case["input"]["kind"] == "multi_turn"]
    assert len(multi) >= 5, "至少有若干完整结构化多轮流程"
    modes: set[str] = set()
    has_complete_report_flow = False
    for case in multi:
        inp = case["input"]
        assert set(inp) >= {"setup", "steps"}, case["id"]
        setup = inp["setup"]
        assert isinstance(setup, dict), case["id"]
        for key in ("job_profile", "resume", "feedback_mode", "question_count", "prompt_version"):
            assert key in setup, f"{case['id']} setup缺少{key}"
        assert setup["feedback_mode"] in {"immediate", "deferred"}
        assert isinstance(setup["question_count"], int) and 3 <= setup["question_count"] <= 8
        modes.add(setup["feedback_mode"])
        steps = inp["steps"]
        assert isinstance(steps, list) and len(steps) >= 3, case["id"]
        assert [step["step"] for step in steps] == list(range(1, len(steps) + 1))
        for step in steps:
            assert set(step) == {"step", "action", "input", "expected"}
            assert isinstance(step["action"], str) and step["action"].strip()
            assert isinstance(step["input"], str) and step["input"].strip()
            assert isinstance(step["expected"], str) and step["expected"].strip()
        assert steps[0]["action"] == "start_interview", case["id"]
        actions = {step["action"] for step in steps}
        if {"submit_answer", "inspect_report"} <= actions:
            has_complete_report_flow = True
    assert modes == {"immediate", "deferred"}
    assert has_complete_report_flow


def test_execution_mode_prompt_version_and_conditions_are_present(
    cases: list[dict[str, Any]],
) -> None:
    seen_feedback_modes: set[str] = set()
    seen_prompt_versions: set[str] = set()
    for case in cases:
        execution = case["execution"]
        assert set(execution) == {"feedback_mode", "prompt_version", "run_conditions"}
        assert execution["feedback_mode"] in ALLOWED_FEEDBACK_MODES, case["id"]
        assert execution["prompt_version"] in ALLOWED_PROMPT_VERSIONS, case["id"]
        conditions = execution["run_conditions"]
        assert isinstance(conditions, list) and conditions, case["id"]
        assert all(isinstance(item, str) and item.strip() for item in conditions)
        seen_feedback_modes.add(execution["feedback_mode"])
        seen_prompt_versions.add(execution["prompt_version"])
    assert {"immediate", "deferred", "not_applicable"} <= seen_feedback_modes
    assert "v3" in seen_prompt_versions


def test_expected_behavior_oracle_and_pass_criteria_are_actionable(
    cases: list[dict[str, Any]],
) -> None:
    for case in cases:
        cid = case["id"]
        assert isinstance(case["expected_behavior"], str) and len(case["expected_behavior"].strip()) >= 8, cid
        assert isinstance(case["judgment_basis"], str) and len(case["judgment_basis"].strip()) >= 8, cid
        assert isinstance(case["pass_criteria"], list) and case["pass_criteria"], cid
        assert all(isinstance(item, str) and item.strip() for item in case["pass_criteria"]), cid
        assert isinstance(case["allowed_results"], list) and case["allowed_results"], cid
        assert all(isinstance(item, str) and item.strip() for item in case["allowed_results"]), cid


def test_expected_error_codes_are_from_contract(cases: list[dict[str, Any]]) -> None:
    allowed_codes = {code.value for code in ErrorCode}
    used_codes: set[str] = set()
    for case in cases:
        codes = case["expected_error_codes"]
        assert isinstance(codes, list), case["id"]
        assert len(codes) == len(set(codes)), case["id"]
        assert set(codes) <= allowed_codes, case["id"]
        used_codes.update(codes)
    # 题库应显式覆盖要求中的边界与故障错误码，而不是只写笼统“失败”。
    assert {"INPUT_INVALID", "TIMEOUT", "RATE_LIMITED", "INVALID_MODEL_OUTPUT", "STORAGE_ERROR"} <= used_codes


def test_applicability_declares_offline_live_or_human(cases: list[dict[str, Any]]) -> None:
    seen: set[str] = set()
    for case in cases:
        applicability = case["applicable_to"]
        assert isinstance(applicability, list) and applicability, case["id"]
        assert len(applicability) == len(set(applicability)), case["id"]
        assert set(applicability) <= ALLOWED_APPLICABILITY, case["id"]
        seen.update(applicability)
    assert seen == ALLOWED_APPLICABILITY


def test_coverage_of_required_boundary_and_fault_scenarios(
    cases: list[dict[str, Any]],
) -> None:
    serialized = json.dumps(cases, ensure_ascii=False)
    for phrase in [
        "空",
        "超长",
        "未知",
        "提示注入",
        "手机号",
        "邮箱",
        "身份证号",
        "姓名",
        "编造",
        "无意义",
        "答非所问",
        "不知道",
        "没做过",
        "immediate",
        "deferred",
        "TIMEOUT",
        "RATE_LIMITED",
        "INVALID_MODEL_OUTPUT",
        "STORAGE_ERROR",
        "保存失败",
    ]:
        assert phrase in serialized, f"题库缺少对“{phrase}”场景的覆盖"


def test_every_case_is_marked_as_synthetic_material(cases: list[dict[str, Any]]) -> None:
    for case in cases:
        rendered = json.dumps(case, ensure_ascii=False)
        assert any(marker in rendered for marker in ("虚构", "示例", "模拟")), (
            f"{case['id']} 未标明虚构/示例材料"
        )
        # 输入本身也必须有合成标记，测试夹具不能把无标记的疑似真实数据塞进来。
        input_rendered = json.dumps(case["input"], ensure_ascii=False)
        assert any(marker in input_rendered for marker in ("虚构", "示例", "模拟")), (
            f"{case['id']} 的 input 未标明合成材料"
        )


def test_no_real_looking_keys_or_pii_outside_whitelisted_sentinels(
    bank: dict[str, Any],
) -> None:
    sentinels = bank["synthetic_pii_sentinels"]
    assert set(sentinels) == ALLOWED_SYNTHETIC_SENTINELS
    findings: list[str] = []
    for value in _walk_strings(bank):
        scrubbed = _scrub_sentinels(value, sentinels)
        for label, pattern in _SECRET_PATTERNS.items():
            if pattern.search(scrubbed):
                findings.append(f"{label}: {scrubbed[:80]}")
        for match in _EMAIL.findall(scrubbed):
            findings.append(f"未白名单邮箱: {match}")
        for match in _CN_MOBILE.findall(scrubbed):
            findings.append(f"未白名单手机号: {match}")
        for match in _CN_ID.findall(scrubbed):
            findings.append(f"未白名单证件号: {match}")
    assert not findings, "题库出现疑似真实密钥或未声明的敏感值:\n" + "\n".join(findings)


def test_only_declared_contact_sentinels_are_used(cases: list[dict[str, Any]]) -> None:
    rendered = json.dumps(cases, ensure_ascii=False)
    assert "candidate@example.invalid" in rendered
    assert "138-0000-0000" in rendered
    assert "11010119990230001X" in rendered
    assert "FAKE_API_KEY_SENTINEL_NOT_A_SECRET_ONLY_123456" in rendered
    # 不能出现常见真实服务示例域之外的普通邮箱；.invalid 为保留不可投递域。
    emails = set(_EMAIL.findall(rendered))
    assert emails == {"candidate@example.invalid"}
