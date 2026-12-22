"""生成两份完全虚构、脱敏的 F8 样例，供成员 4 渲染和成员 5 做存储测试。"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import (  # noqa: E402
    EvaluationReport,
    QuestionFeedback,
    QuestionItem,
)
from src.history_store import (  # noqa: E402
    create_session_record,
    list_sessions,
    save_session,
)

SAMPLES_DIR = ROOT / "data" / "samples"
TZ = timezone(timedelta(hours=8))

# 仅用于控制台中文显示；写入 JSON 的反馈模式与显示状态仍使用公共契约枚举值。
_FEEDBACK_MODE_LABELS = {
    "immediate": "即时反馈",
    "deferred": "结束后统一反馈",
}
_DISPLAY_STATUS_LABELS = {
    "in_progress": "进行中",
    "completed": "已完成",
}


def build_in_progress():
    record = create_session_record(
        session_id="s_demo_in_progress",
        feedback_mode="immediate",
        job_profile="Python 后端开发实习生（虚构岗位，仅用于演示）\n"
        "要求：熟悉 Python 与 SQL，能够说明项目中的个人职责。",
        resume="【虚构脱敏简历】林同学，某高校大三。\n"
        "课程项目：图书管理后端（虚构）。独立完成借阅接口、SQLite 表结构设计，"
        "并用课程提供的脚本做接口测试。未提供真实公司、学校或联系方式。",
        resume_points=[
            "课程图书管理项目：独立负责借阅接口与 SQLite 表结构",
            "待补充：接口性能数据与异常处理细节",
        ],
        question_count=5,
        created_at=datetime(2026, 12, 22, 10, 0, tzinfo=TZ),
    )
    state = record.interview_state
    state.status = "interviewing"
    state.questions = [
        QuestionItem(
            question_id="q1",
            text="你在图书管理项目里独立负责哪一部分？请讲一个具体难点。",
            kind="main",
        ),
        QuestionItem(
            question_id="q2",
            text="借阅接口遇到并发借同一本书时，你如何避免重复借出？",
            kind="main",
        ),
    ]
    state.answers = [
        "我独立写了借阅和归还接口。难点是同一本书被重复借出，我加了库存状态检查。"
        "不过当时只是课程演示，还没有实际并发测试数据。"
    ]
    state.scores = [78.0]
    state.current_index = 1
    record.question_feedbacks = [
        QuestionFeedback(
            question_id="q1",
            comment="能说明个人职责和具体难点，但结果证据偏少；不要用设想的数据。",
            score=78.0,
            dimension_scores={"岗位匹配": 80.0, "表达逻辑": 76.0},
            rubric_reasons=[
                "明确区分了个人负责的后端接口（虚构样例）",
                "提到库存状态检查这一具体行动",
                "缺少可核实的测试结果，仅可给中等分",
            ],
            evidence=["使用了“独立写了借阅和归还接口”“库存状态检查”等表述"],
            suggested_answer="可按情境、任务、行动、结果补充：并发场景如何判断、测试了哪些情况、"
            "实际观察到什么；没有数据时说明测试范围，不编造提升比例。",
            confidence="medium",
        )
    ]
    record.evaluation_report = None
    record.display_status = "in_progress"
    return record


def build_completed():
    record = create_session_record(
        session_id="s_demo_completed",
        feedback_mode="deferred",
        job_profile="数据分析实习生（虚构岗位，仅用于演示）\n"
        "要求：能使用 SQL 和表格工具整理数据，说明分析结论并坦诚描述能力边界。",
        resume="【虚构脱敏简历】周同学，某高校大二。\n"
        "课程实践：使用模拟销售明细做数据清洗与看板，负责指标口径和 SQL 查询。"
        "所有数据来自课堂练习，不包含真实用户信息。",
        resume_points=["能说明指标口径和 SQL 查询思路", "分析结论的证据意识仍需加强"],
        question_count=3,
        created_at=datetime(2026, 12, 22, 10, 30, tzinfo=TZ),
    )
    state = record.interview_state
    state.status = "completed"
    state.questions = [
        QuestionItem(question_id="q1", text="请说明你如何确定课程看板的核心指标口径。", kind="main"),
        QuestionItem(question_id="q2", text="如果两个渠道转化率差异很大，你会怎样验证原因？", kind="main"),
        QuestionItem(question_id="q3", text="说说你目前还不熟悉、但愿意继续学习的一项技能。", kind="main"),
    ]
    state.answers = [
        "我先和小组确认指标的含义和统计范围，再写成口径说明，比如只统计已完成订单。"
        "做看板时用同一份课堂练习数据核对总数。",
        "我会先检查两边样本量、时间范围和定义是否一致，再拆维度，不会直接下结论说某个渠道更好。"
        "如果数据不足就标注需要补充。",
        "我还没有系统学过复杂窗口函数，目前只用过基础分组和汇总。我准备先做窗口函数的练习，"
        "再用课程数据复现典型查询。",
    ]
    state.scores = [86.0, 78.0, 74.0]
    state.current_index = 3
    state.report_ref = "s_demo_completed"
    record.question_feedbacks = [
        QuestionFeedback(
            question_id="q1",
            comment="能从定义、范围和核对入手，表达具体。",
            score=86.0,
            dimension_scores={"岗位匹配": 88.0, "表达逻辑": 84.0},
            rubric_reasons=["明确了指标定义和统计范围", "说明了同源数据核对的方法"],
            evidence=["只统计已完成订单", "用同一份课堂练习数据核对总数"],
            suggested_answer="可进一步说明为什么选择该口径，以及它可能遗漏哪些业务情况。",
            confidence="high",
        ),
        QuestionFeedback(
            question_id="q2",
            comment="有证据意识，能先控制混淆因素；可以再补充一个实际验证步骤。",
            score=78.0,
            dimension_scores={"分析严谨性": 82.0, "表达逻辑": 76.0},
            rubric_reasons=["先检查样本量与定义一致性", "提出拆分维度而不急于下因果结论"],
            evidence=["不会直接下结论", "如果数据不足就标注需要补充"],
            suggested_answer="例如先检查数据质量，再按用户类型或时间分段比较，并报告不确定性。",
            confidence="medium",
        ),
        QuestionFeedback(
            question_id="q3",
            comment="诚实说明边界，有具体学习计划；暂未展示实操证据，因此为中等偏上。",
            score=74.0,
            dimension_scores={"自我认知": 80.0, "学习计划": 74.0},
            rubric_reasons=["明确区分已掌握与未掌握内容", "给出练习加复现的学习步骤"],
            evidence=["还没有系统学过复杂窗口函数", "先做练习再用课程数据复现查询"],
            suggested_answer="可约定一个完成时间，并在下一次复盘中展示一道实际练习结果。",
            confidence="medium",
        ),
    ]
    record.evaluation_report = EvaluationReport(
        total_score=82.0,
        dimension_scores={"岗位匹配": 84.0, "专业能力": 80.0, "表达逻辑": 82.0},
        strengths=[
            "回答能引用具体行动，较少空泛自我评价（虚构样例）",
            "对数据结论保持谨慎，能主动说明证据边界",
        ],
        gaps=[
            "复杂 SQL 实操证据不足，后续需用练习结果补充",
            "少数回答仍停留在计划层面，可增加可核实的成果",
        ],
        evidence_refs=["q1", "q2", "q3"],
        actionable_advice=[
            "为每个课程项目准备一条包含情境、任务、行动、结果的简短说明，只写真实做过的事。",
            "练习窗口函数后，把查询思路和结果校验方法整理成一页复盘。",
        ],
        insufficient_info=["样例未覆盖高难度 SQL 编码与现场追问，不对这些维度作推断。"],
    )
    record.display_status = "completed"
    return record


def main() -> int:
    for record in (build_in_progress(), build_completed()):
        result = save_session(record, sessions_dir=SAMPLES_DIR)
        if result["state"] != "success":
            print(result)
            return 1
        print(f"已保存：data/samples/{record.record_id}.json")
    listing = list_sessions(sessions_dir=SAMPLES_DIR)
    if listing["state"] != "success":
        print(listing)
        return 1
    for item in listing["data"]["sessions"]:
        mode_label = _FEEDBACK_MODE_LABELS.get(item["feedback_mode"], item["feedback_mode"])
        status_label = _DISPLAY_STATUS_LABELS.get(
            item["display_status"], item["display_status"]
        )
        print(
            f"  {item['record_id']} | 反馈模式：{mode_label} | "
            f"显示状态：{status_label} | 总分：{item['total_score']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
