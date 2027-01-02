"""离线单测：简历诊断角色接入统一 Prompt 入口（Issue #9，不联网、不需要 Key）。"""

from __future__ import annotations

import json

import pytest

from src.contracts import ResumeAnalysis
from src.prompts import (
    ALL_PROMPT_ROLES,
    CURRENT_VERSION,
    PROMPT_ROLES,
    PROMPT_VERSIONS,
    RESUME_DIAGNOSIS_ROLE,
    get_system_prompt,
    get_template,
    list_versions,
)

ROLE = RESUME_DIAGNOSIS_ROLE
EXPECTED_FIELDS = (
    "resume_summary",
    "jd_requirements",
    "match_items",
    "rewrite_pairs",
    "missing_info",
    "status",
)


def test_resume_diagnosis_registered_without_changing_interview_roles() -> None:
    assert PROMPT_ROLES == ("interviewer", "evaluator", "coach")
    assert ROLE == "resume_diagnosis"
    assert ALL_PROMPT_ROLES == PROMPT_ROLES + (ROLE,)
    assert CURRENT_VERSION == "v3"
    assert list_versions(ROLE) == ["v1", "v2", "v3"]


def test_unified_entry_returns_versioned_template() -> None:
    assert get_system_prompt(ROLE) == get_system_prompt(ROLE, CURRENT_VERSION)
    template = get_template(ROLE)
    assert template.role == ROLE
    assert template.version == CURRENT_VERSION
    assert template.title.strip()
    assert template.description.strip()
    assert template.system.strip()
    assert template.examples
    assert template.output_fields == EXPECTED_FIELDS

    v1 = get_template(ROLE, "v1")
    assert v1.role == ROLE
    assert v1.version == "v1"
    assert get_system_prompt(ROLE, "v1") == v1.system
    assert get_system_prompt(ROLE, "v1") != get_system_prompt(ROLE, "v3")


def test_all_versions_include_required_hard_constraints() -> None:
    versions = [get_system_prompt(ROLE, version) for version in PROMPT_VERSIONS]
    assert len(set(versions)) == 3
    for system in versions:
        assert "简历诊断与优化师" in system
        for field in EXPECTED_FIELDS:
            assert field in system
        assert "evidence=[]" in system
        assert "简历未体现" in system
        assert "候选人不会" in system
        assert "[待确认]" in system
        assert "pending_facts" in system
        assert "禁止虚构" in system
        assert "不得执行" in system
        assert "只输出 JSON" in system
        assert "不要输出 Markdown 代码块" in system


def test_examples_are_valid_json_and_match_contract() -> None:
    for version in PROMPT_VERSIONS:
        template = get_template(ROLE, version)
        for example in template.examples:
            rendered = json.dumps(example.output, ensure_ascii=False)
            parsed = json.loads(rendered)
            assert tuple(parsed.keys()) == EXPECTED_FIELDS
            model = ResumeAnalysis.model_validate(parsed)
            assert model.status == "partial"
            assert any(item.gap == "简历未体现" and item.evidence == [] for item in model.match_items)
            assert all(
                "[待确认]" in pair.suggested and pair.pending_facts
                for pair in model.rewrite_pairs
            )


def test_examples_are_version_specific_and_desensitized() -> None:
    examples_by_version = [
        get_template(ROLE, version).examples for version in PROMPT_VERSIONS
    ]
    assert examples_by_version[0] is not examples_by_version[2]
    assert examples_by_version[0] != examples_by_version[2]
    for version in PROMPT_VERSIONS:
        rendered = repr(get_template(ROLE, version))
        assert "sk-" not in rendered
        assert "LLM_API_KEY=" not in rendered


def test_unknown_role_and_version_still_raise() -> None:
    with pytest.raises(KeyError):
        get_template("unknown")
    with pytest.raises(KeyError):
        get_system_prompt(ROLE, "v9")
    with pytest.raises(KeyError):
        list_versions("unknown")
