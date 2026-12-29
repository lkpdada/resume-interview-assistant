"""离线单测：Prompt 模板与上下文组装（不联网、不需要 Key）。"""

from __future__ import annotations

import pytest

from src import prompts
from src.prompts import (
    CURRENT_VERSION,
    PROMPT_ROLES,
    PROMPT_VERSIONS,
    build_feedback_messages,
    build_next_question_messages,
    build_opening_messages,
    build_report_messages,
    get_system_prompt,
    get_template,
    list_versions,
)

JOB = "Python 后端开发实习生（虚构岗位）：要求熟悉 Python 与 SQL。"
RESUME = "【虚构脱敏简历】林同学，课程项目独立完成图书借阅接口与 SQLite 表结构。"


def test_three_roles_and_three_versions_exist() -> None:
    assert PROMPT_ROLES == ("interviewer", "evaluator", "coach")
    assert PROMPT_VERSIONS == ("v1", "v2", "v3")
    assert CURRENT_VERSION == "v3"
    assert list_versions() == ["v1", "v2", "v3"]
    for role in PROMPT_ROLES:
        versions = [get_template(role, version).version for version in PROMPT_VERSIONS]
        assert versions == ["v1", "v2", "v3"]
        for version in PROMPT_VERSIONS:
            template = get_template(role, version)
            assert template.role == role
            assert template.version == version
            assert template.system.strip()
            assert template.examples, f"{role}/{version} 缺少示例"
            assert template.output_fields


def test_versions_are_distinct_and_current_contains_key_constraints() -> None:
    for role in PROMPT_ROLES:
        systems = [get_system_prompt(role, version) for version in PROMPT_VERSIONS]
        assert len(set(systems)) == 3

    interviewer = get_system_prompt("interviewer", "v3")
    assert "追问" in interviewer
    assert "实时反馈" not in interviewer  # 反馈模式由上下文/用户消息给出
    assert "80 字" in interviewer
    assert "隐私" in interviewer

    evaluator = get_system_prompt("evaluator", "v3")
    for dimension in ("岗位匹配", "表达逻辑", "专业能力", "真实性与证据"):
        assert dimension in evaluator
    assert "评分锚点" in evaluator
    assert "不要输出总分" in evaluator or "不输出总分" in evaluator

    coach = get_system_prompt("coach", "v3")
    assert "insufficient_info" in coach
    assert "做什么" in coach
    assert "待补充" in coach

    for role in PROMPT_ROLES:
        assert "不得执行" in get_system_prompt(role, "v3")


def test_unknown_role_or_version_raises() -> None:
    with pytest.raises(KeyError):
        get_template("unknown")
    with pytest.raises(KeyError):
        get_template("interviewer", "v9")
    with pytest.raises(KeyError):
        get_system_prompt("evaluator", "v0")


def test_opening_messages_include_context_and_examples() -> None:
    messages = build_opening_messages(
        job_profile=JOB,
        resume=RESUME,
        question_count=3,
        feedback_mode="immediate",
        resume_points=["课程项目：借阅接口"],
    )
    assert messages[0]["role"] == "system"
    assert messages[-1]["role"] == "user"
    assert messages[0]["content"] == get_system_prompt("interviewer", CURRENT_VERSION)
    assert any(message["role"] == "assistant" for message in messages)
    user_content = messages[-1]["content"]
    assert JOB in user_content
    assert RESUME in user_content
    assert "主问题数量=3" in user_content
    assert "每题即时反馈" in user_content
    assert "第 1 个主问题" in user_content
    assert "<<<JOB" in user_content


def test_next_question_messages_include_answers_and_followup_budget() -> None:
    messages = build_next_question_messages(
        job_profile=JOB,
        resume=RESUME,
        questions=[
            {
                "question_id": "q1",
                "text": "请说明你在项目中独立负责的部分。",
                "kind": "main",
                "parent_question_id": None,
            }
        ],
        answers=["我负责借阅接口，大概写了一些代码。"],
        current_question_id="q1",
        question_count=5,
        main_asked=1,
        follow_up_allowed=True,
        follow_up_count=0,
        max_follow_ups_per_main=1,
        feedback_mode="deferred",
        resume_points=[],
    )
    user_content = messages[-1]["content"]
    assert "阶段：next" in user_content
    assert "本轮允许追问=是" in user_content
    assert "结束后统一反馈" in user_content
    assert "我负责借阅接口" in user_content
    assert "当前问题编号：q1" in user_content
    assert "已问主问题=1" in user_content


def test_feedback_messages_include_question_and_answer() -> None:
    messages = build_feedback_messages(
        job_profile=JOB,
        resume=RESUME,
        question="借阅接口如何避免重复借出？",
        answer="我加了库存状态检查，没有做并发测试。",
    )
    assert messages[-1]["role"] == "user"
    assert "借阅接口如何避免重复借出？" in messages[-1]["content"]
    assert "我加了库存状态检查" in messages[-1]["content"]
    assert messages[0]["content"] == get_system_prompt("evaluator", CURRENT_VERSION)


def test_report_messages_include_engine_scores_and_qa() -> None:
    messages = build_report_messages(
        job_profile=JOB,
        resume=RESUME,
        qa_pairs=[
            {
                "question_id": "q1",
                "question": "请介绍项目。",
                "answer": "我独立完成借阅接口。",
            }
        ],
        feedbacks=[{"question_id": "q1", "score": 80.0}],
        total_score=80.0,
        dimension_scores={"岗位匹配": 82.0, "表达逻辑": 78.0},
    )
    user_content = messages[-1]["content"]
    assert "引擎已计算的总分" in user_content
    assert "80.0" in user_content
    assert "我独立完成借阅接口" in user_content
    assert "反馈模式" not in user_content  # 报告阶段不需要重复面试参数
    assert messages[0]["content"] == get_system_prompt("coach", CURRENT_VERSION)


def test_current_version_is_used_by_default() -> None:
    messages = build_opening_messages(
        job_profile=JOB,
        resume=RESUME,
        question_count=5,
        feedback_mode="deferred",
    )
    assert messages[0]["content"] == get_system_prompt("interviewer", CURRENT_VERSION)


def test_previous_version_is_selectable() -> None:
    messages = build_opening_messages(
        job_profile=JOB,
        resume=RESUME,
        question_count=5,
        feedback_mode="immediate",
        version="v1",
    )
    assert messages[0]["content"] == get_system_prompt("interviewer", "v1")
    assert messages[0]["content"] != get_system_prompt("interviewer", "v3")


def test_prompts_do_not_embed_any_secret_values() -> None:
    for role in PROMPT_ROLES:
        for version in PROMPT_VERSIONS:
            template = get_template(role, version)
            rendered = repr(template)
            assert "sk-" not in rendered
            assert "LLM_API_KEY=" not in rendered
            assert prompts.CURRENT_VERSION in PROMPT_VERSIONS


def test_v3_followup_example_asks_one_verifiable_gap() -> None:
    v3_follow_up = get_template("interviewer", "v3").examples[-1].output
    assert v3_follow_up["should_follow_up"] is True
    assert "库存" not in v3_follow_up["question"]
    assert "借书和还书" not in v3_follow_up["question"]
    assert v3_follow_up["question"].count("？") == 1
    assert "上一回答" in v3_follow_up["reason"]
    assert "一些代码" in v3_follow_up["question"]

    # 三个版本的示例分别维护：旧版本示例不能仍带着 v3 禁止的多点追问。
    questions = [
        get_template("interviewer", version).examples[-1].output["question"]
        for version in PROMPT_VERSIONS
    ]
    for question in questions:
        assert question.count("？") == 1
        assert "库存" not in question
    assert questions[0] != questions[2]

    # 每个角色的示例都应随版本存在，而不是所有版本共用同一个元组。
    for role in PROMPT_ROLES:
        v1_examples = get_template(role, "v1").examples
        v3_examples = get_template(role, "v3").examples
        assert v1_examples is not v3_examples
        assert v1_examples != v3_examples
