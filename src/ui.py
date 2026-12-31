# -*- coding: utf-8 -*-
"""成员 4｜产品设计与前端交互（Streamlit）。

职责边界（项目分工表 / README 第 2、8 节 / 公共契约 v0.1）：
- 仅调用公共契约字段与成员 1 的 history_store，渲染 F1–F8 主流程。
- 不直接拼 Prompt、不调用 llm_client、不硬编码密钥、不实现简历诊断/面试状态机/评分逻辑。
- 业务模块（src/resume.py、src/interview.py）尚未合入时，以「样例演练」模式运行：
  使用仓库 data/samples 的虚构脱敏样例与本文件内明确标注的预置演示字段，
  所有演示内容均标为样例，绝不冒充真实模型输出或真实验收结果。

F8 保存触发点（与 docs/F8自动保存联调用例清单.md 对齐）：
- 创建面试 / 题目展示 / 提交回答 / 追问 / 生成报告时由页面调用 save_session；
- 成员 2 的状态机合入并确认由谁保存后，可通过 AUTO_SAVE_BY_UI = False 关闭页面侧保存，
  避免两边重复写同一 record_id。
"""

from __future__ import annotations

import html
import inspect
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import streamlit as st

from src.contracts import CONTRACT_VERSION, ErrorCode
from src.history_store import (
    create_session_record,
    list_sessions,
    load_session,
    new_session_id,
    save_session,
)

# ---------------------------------------------------------------------------
# 1. 常量与展示标签
# ---------------------------------------------------------------------------

ROOT_DIR = Path(__file__).resolve().parents[1]
SAMPLES_DIR = ROOT_DIR / "data" / "samples"
SESSIONS_DIR = ROOT_DIR / "data" / "sessions"

# 页面侧自动保存开关：成员 2 状态机接管保存后改为 False（或通过联调参数关闭）
AUTO_SAVE_BY_UI = True

STAGES = [
    ("input", "① 材料输入"),
    ("diagnosis", "② 诊断优化"),
    ("setup", "③ 面试设置"),
    ("interview", "④ 模拟面试"),
    ("report", "⑤ 评估报告"),
    ("history", "⑥ 历史记录"),
]
STAGE_IDS = [item[0] for item in STAGES]

MODE_LABELS = {"immediate": "即时反馈", "deferred": "结束后统一反馈"}
STATUS_LABELS = {
    "initialized": "已初始化",
    "interviewing": "面试进行中",
    "completed": "已完成",
    "in_progress": "进行中",
}

ERROR_HINTS: dict[str, str] = {
    ErrorCode.INPUT_INVALID.value: "请检查输入是否为空或格式不符合要求后重试。",
    ErrorCode.UNSUPPORTED_FORMAT.value: "仅支持 .docx 文件；.pdf / .doc / 扫描件请先转为文字后粘贴。",
    ErrorCode.PARSE_FAILED.value: "文件可能损坏或加密，无法解析正文；可改用粘贴文本。",
    ErrorCode.CONFIG_ERROR.value: "请检查本机 .env 的模型配置与密钥（密钥不要写入仓库）。",
    ErrorCode.TIMEOUT.value: "模型响应超时，原回答已保留，可直接重试。",
    ErrorCode.RATE_LIMITED.value: "模型服务限流或额度不足，请稍后重试。",
    ErrorCode.UPSTREAM_ERROR.value: "上游服务暂时不可用，请稍后重试。",
    ErrorCode.INVALID_MODEL_OUTPUT.value: "模型输出未通过结构校验，未生成有效评分；请重试。",
    ErrorCode.NOT_FOUND.value: "未找到该记录，请刷新历史列表。",
    ErrorCode.STORAGE_ERROR.value: "本地保存或读取失败，原文件未被覆盖；请检查目录权限。",
    ErrorCode.INTERNAL_ERROR.value: "发生未预期错误，请记录复现步骤并反馈模块负责人。",
}

# 输入长度上限（字符）：空白与超长都要给出可读反馈，避免超长文本导致页面或后端异常
MAX_TEXT_LENGTHS: dict[str, int] = {
    "岗位 JD": 10000,
    "简历正文": 20000,
    "回答": 4000,
}


def length_error(field: str, text: str) -> dict[str, str] | None:
    """纯函数：超长时返回统一错误字典，否则返回 None。"""

    limit = MAX_TEXT_LENGTHS.get(field)
    if limit is None or not isinstance(text, str):
        return None
    length = len(text.strip())
    if length > limit:
        return {
            "error_code": ErrorCode.INPUT_INVALID.value,
            "message": f"{field}过长：当前 {length} 字，上限 {limit} 字；请精简后重试。",
        }
    return None


def build_drill_feedback(question_id: str, answer: str) -> dict[str, Any]:
    """纯函数：样例演练下的逐题反馈占位——只确认已记录作答，不打分、不生成证据。

    成员 4 不实现评分逻辑，也不拼 Prompt；未接入成员 2 评分模块前，
    每道已答题都必须有一条 QuestionFeedback 契约对象，score=None 显示为「未评分」。
    """

    cleaned = answer.strip()
    length = len(cleaned)
    weak_answer = bool(re.search(r"不了解|不清楚|不知道|不会|没做过|没有做过|没参与", cleaned))
    notes = [f"已记录本次作答（{length} 字）。"]
    if weak_answer:
        notes.append("检测到「不了解/未做过」类表述；样例演练不据此给出分数或证据引用。")
    notes.append("当前未接入模型评分，逐题分数与证据引用留空，待评分模块接入后生成。")
    return {
        "question_id": question_id,
        "comment": "【样例演练·未评分】" + " ".join(notes),
        "score": None,
        "dimension_scores": {},
        "rubric_reasons": ["样例演练未接入评分模型，本题未评分。"],
        "evidence": [],
        "suggested_answer": "接入真实评分前，可按情境、任务、行动、结果补充真实做过的事；没有数据就写「未验证」，不编造。",
        "confidence": None,
    }


def progress_counts(state: dict[str, Any]) -> dict[str, int]:
    """纯函数：统一面试进度、综合报告与历史列表的题数口径。

    question_count 保持契约语义 = 主问题数；实际总题数取 questions 长度（含已插入追问）。
    """

    questions = state.get("questions", [])
    main = int(state.get("question_count", len(questions)))
    followups = sum(1 for q in questions if q.get("kind") == "follow_up")
    total = len(questions)
    answered = len(state.get("answers", []))
    return {
        "main": main,
        "followups": followups,
        "total": total,
        "answered": answered,
    }


def _session_progress(item: dict[str, Any]) -> str:
    """历史摘要统一进度口径：加载完整记录后按实际总题数显示。"""

    detail = load_session(item["record_id"], sessions_dir=SESSIONS_DIR)
    if detail["state"] == "success":
        counts = progress_counts(detail["data"]["record"]["interview_state"])
        return f"{counts['answered']}/{counts['total']}"
    return f"{item['answered_count']}/{item['question_count']}"


def build_drill_report(
    answered_count: int,
    question_count: int,
    *,
    main_count: int | None = None,
    followup_count: int | None = None,
) -> dict[str, Any]:
    """纯函数：样例演练结束后的报告占位——无总分、无亮点、无证据引用。

    question_count 为实际总题数（主问题 + 已插入追问），保证已答数不会大于总题数。
    """

    reasons = ["样例演练未接入真实模型评分，不生成总分、维度分、亮点或证据引用。"]
    if answered_count == 0:
        reasons.append("本轮未作答任何问题，不生成含证据引用的正式评分报告。")
    else:
        detail = ""
        if main_count is not None and followup_count is not None:
            detail = f"（主问题 {main_count} 题，追问 {followup_count} 题）"
        reasons.append(
            f"本轮已记录 {answered_count} / {question_count} 题作答{detail}，仅展示流程与记录完整性。"
        )
    return {
        "total_score": None,
        "dimension_scores": {},
        "strengths": [],
        "gaps": [],
        "evidence_refs": [],
        "actionable_advice": [
            "当前为样例演练模式；请接入成员 2 面试评分模块后再生成含证据引用的正式报告。"
        ],
        "insufficient_info": reasons,
    }


def _infer_scenario(record: dict[str, Any]) -> str | None:
    """从记录自身推断脱敏样例场景，禁止用全局页面状态代替记录归属。"""

    state = record.get("interview_state") or {}
    explicit = state.get("scenario")
    if explicit in SAMPLE_DRILLS:
        return explicit
    questions = state.get("questions") or []
    first_text = questions[0].get("text", "") if questions else ""
    combined = f"{first_text} {record.get('job_profile_snapshot', '')}"
    if "图书管理" in combined or "借阅" in combined:
        return "backend_demo"
    if "看板" in combined or "指标口径" in combined:
        return "data_demo"
    return None


def rebuild_pending_followups(state: dict[str, Any]) -> list[dict[str, Any]]:
    """纯函数：从会话状态恢复/重建待追问队列，保证重启或切换历史后仍可追问。

    优先使用随会话落盘的 pending_followups；旧记录缺少该字段时，按已作答主问题与
    已插入追问的 parent_question_id 重建，避免无依据地生成未获得回答权限的追问。
    """

    persisted = state.get("pending_followups")
    if isinstance(persisted, list):
        return [dict(item) for item in persisted if isinstance(item, dict)]

    scenario = state.get("scenario")
    drill = SAMPLE_DRILLS.get(scenario) if scenario else None
    if not drill:
        return []

    questions = state.get("questions", [])
    answered_count = len(state.get("answers", []))
    answered_qids = {
        q.get("question_id")
        for q in questions[:answered_count]
        if q.get("kind") == "main"
    }
    inserted_parents = {
        q.get("parent_question_id") for q in questions if q.get("kind") == "follow_up"
    }
    pending: list[dict[str, Any]] = []
    for qid, text in drill["followups"].items():
        if qid in answered_qids and qid not in inserted_parents:
            pending.append(
                {
                    "question_id": f"{qid}_f1",
                    "text": text,
                    "kind": "follow_up",
                    "parent_question_id": qid,
                }
            )
    return pending

# ---------------------------------------------------------------------------
# 2. 虚构脱敏演示样例（仅用于界面演练，非模型输出、非真实评估结果）
# ---------------------------------------------------------------------------
# 说明：JD/简历/逐题反馈/综合报告中的真实样例来自仓库 data/samples 两份 JSON；
# 下列补充字段用于把交互流程扩展至 3–8 题与完整诊断展示，全部为虚构教学样例，

SAMPLE_RESUME_ANALYSIS: dict[str, dict[str, Any]] = {
    "backend_demo": {
        "resume_summary": "【虚构样例】林同学，大三，课程项目独立完成图书管理后端借阅接口与 SQLite 表结构设计；未提供真实学校、公司或联系方式。",
        "jd_requirements": [
            "熟悉 Python 后端开发",
            "理解 SQL 与数据库表结构设计",
            "能清晰说明个人职责与项目难点",
            "具备接口测试与异常处理意识",
        ],
        "match_items": [
            {
                "requirement": "熟悉 Python 后端开发",
                "evidence": ["独立完成借阅与归还接口（课程项目，虚构样例）"],
                "gap": None,
                "risk": "缺少真实工程规模与协作经验说明",
            },
            {
                "requirement": "理解 SQL 与数据库表结构设计",
                "evidence": ["设计了 SQLite 借阅表结构"],
                "gap": "未说明索引与并发控制考虑",
                "risk": None,
            },
            {
                "requirement": "能清晰说明个人职责与项目难点",
                "evidence": ["明确写出独立负责的模块"],
                "gap": "STAR 的结果（R）部分缺少可核实数据",
                "risk": None,
            },
            {
                "requirement": "具备接口测试与异常处理意识",
                "evidence": ["使用课程提供的脚本做接口测试"],
                "gap": "未列出测试覆盖范围与异常分支",
                "risk": "简历未体现不等于不会，需向本人确认",
            },
        ],
        "rewrite_pairs": [
            {
                "original": "我做了图书管理系统的借阅接口。",
                "suggested": "【STAR 建议稿·虚构样例】情境：课程图书管理项目中需支持借阅与归还；任务：我独立负责借阅接口与 SQLite 表结构；行动：设计库存状态校验并按课程脚本完成接口测试；结果：[待确认] 请补充实际通过的测试用例数量或观察到的现象，不编造提升比例。",
                "pending_facts": ["实际测试过的用例数量", "异常处理覆盖了哪些情况"],
            }
        ],
        "missing_info": ["请确认是否做过并发/异常场景测试及具体观察结果（样例未给出，不代为补充）。"],
        "status": "partial",
        "error": None,
    },
    "data_demo": {
        "resume_summary": "【虚构样例】周同学，大二，课堂练习中用模拟销售明细做数据清洗与看板，负责指标口径和 SQL 查询；不含真实用户信息。",
        "jd_requirements": [
            "能使用 SQL 整理与核对数据",
            "能说明指标口径与看板设计思路",
            "能基于证据解释分析结论",
            "坦诚描述能力边界与学习计划",
        ],
        "match_items": [
            {
                "requirement": "能使用 SQL 整理与核对数据",
                "evidence": ["负责指标口径与 SQL 查询（课堂练习，虚构样例）"],
                "gap": "未说明窗口函数等进阶查询经验",
                "risk": None,
            },
            {
                "requirement": "能说明指标口径与看板设计思路",
                "evidence": ["写明只统计已完成订单并做同源数据核对"],
                "gap": None,
                "risk": None,
            },
            {
                "requirement": "能基于证据解释分析结论",
                "evidence": ["提到数据不足时标注需要补充"],
                "gap": "缺少一次完整的对比验证案例",
                "risk": None,
            },
            {
                "requirement": "坦诚描述能力边界与学习计划",
                "evidence": ["样例回答中明确未系统学习复杂窗口函数"],
                "gap": None,
                "risk": "学习计划需附可核实的练习成果",
            },
        ],
        "rewrite_pairs": [
            {
                "original": "我用 SQL 做了销售数据看板。",
                "suggested": "【STAR 建议稿·虚构样例】情境：课堂练习使用模拟销售明细；任务：负责核心指标口径与 SQL 查询；行动：先与小组约定“已完成订单”口径，再用同一数据源核对总数；结果：[待确认] 请补充看板交付形式与核对差异，仅写真实做过的事。",
                "pending_facts": ["看板最终交付形式", "核对时是否发现口径差异"],
            }
        ],
        "missing_info": ["请补充指标口径文档中实际记录的问题与修正（样例未提供，不代为编造）。"],
        "status": "partial",
        "error": None,
    },
}

# 样例演练题库：全部虚构脱敏，仅提供题目与追问示例；不含预置分数、反馈或报告，
# 避免把固定样例评价串到用户当前作答或跨场景历史记录上
SAMPLE_DRILLS: dict[str, dict[str, Any]] = {
    "backend_demo": {
        "questions": [
            {"question_id": "q1", "text": "你在图书管理项目里独立负责哪一部分？请讲一个具体难点。", "kind": "main", "parent_question_id": None},
            {"question_id": "q2", "text": "借阅接口遇到并发借同一本书时，你如何避免重复借出？", "kind": "main", "parent_question_id": None},
            {"question_id": "q3", "text": "SQLite 表结构是如何设计的？为什么这样划分字段？", "kind": "main", "parent_question_id": None},
            {"question_id": "q4", "text": "课程脚本之外，你自己还补充过哪些接口测试？", "kind": "main", "parent_question_id": None},
            {"question_id": "q5", "text": "这个项目中你最想改进的一点是什么？如果重做会怎么做？", "kind": "main", "parent_question_id": None},
            {"question_id": "q6", "text": "请说明一次异常处理的具体分支与返回提示。", "kind": "main", "parent_question_id": None},
            {"question_id": "q7", "text": "如何向非技术同学解释这个借阅接口的作用？", "kind": "main", "parent_question_id": None},
            {"question_id": "q8", "text": "如果增加“预约”功能，你会怎么调整现有表结构？", "kind": "main", "parent_question_id": None},
        ],
        "followups": {
            "q1": "你提到库存状态检查，具体是在哪一步判断、失败时返回什么？",
            "q2": "有没有实际构造过并发请求来验证？观察到什么现象？",
        },
    },
    "data_demo": {
        "questions": [
            {"question_id": "q1", "text": "请说明你如何确定课程看板的核心指标口径。", "kind": "main", "parent_question_id": None},
            {"question_id": "q2", "text": "如果两个渠道转化率差异很大，你会怎样验证原因？", "kind": "main", "parent_question_id": None},
            {"question_id": "q3", "text": "说说你目前还不熟悉、但愿意继续学习的一项技能。", "kind": "main", "parent_question_id": None},
            {"question_id": "q4", "text": "数据清洗阶段你处理过哪些异常值，依据是什么？", "kind": "main", "parent_question_id": None},
            {"question_id": "q5", "text": "如何向业务同学解释指标口径变化带来的影响？", "kind": "main", "parent_question_id": None},
            {"question_id": "q6", "text": "课程看板中你用过的图表类型分别适合回答什么问题？", "kind": "main", "parent_question_id": None},
            {"question_id": "q7", "text": "如果交给你一份字段不全的原始数据，你第一步会做什么？", "kind": "main", "parent_question_id": None},
            {"question_id": "q8", "text": "请举一个你发现数据结论与直觉不一致、并回头核对口径的例子。", "kind": "main", "parent_question_id": None},
        ],
        "followups": {
            "q1": "为什么选择“已完成订单”而不是全部订单？可能遗漏哪些情况？",
            "q2": "如果样本量很小，你的结论会如何收敛？",
        },
    },
}


def _load_sample_snapshot(record_id: str) -> dict[str, Any] | None:
    """从 data/samples 读取仓库自带的两份虚构脱敏样例（走成员 1 的契约校验）。"""

    envelope = load_session(record_id, sessions_dir=SAMPLES_DIR)
    if envelope["state"] != "success":
        return None
    return envelope["data"]["record"]


# ---------------------------------------------------------------------------
# 3. 后端适配边界（成员 2/3 模块合入后在此绑定，页面结构无需改动）
# ---------------------------------------------------------------------------


class BackendAdapter:
    """对业务模块的薄适配层：只解析统一信封，不拼 Prompt、不产生模型请求。

    当前仓库尚未合入 src/resume.py、src/interview.py，因此默认只提供检测状态；
    联调时由成员 4 与成员 2/3 冻结函数签名后，在 CALL_BINDINGS 中填入真实函数名。
    """

    CALL_BINDINGS: dict[str, tuple[str, str]] = {
        # 动作名: (模块路径, 函数名) —— 待成员 2/3 模块合入并冻结接口后填写
        # "analyze_resume": ("src.resume", "analyze_resume"),
        # "start_interview": ("src.interview", "start_interview"),
    }

    @staticmethod
    def detect() -> dict[str, bool]:
        """检测各业务模块是否已可导入，仅用于展示联调状态。"""

        return {
            "resume": _module_exists("src.resume"),
            "interview": _module_exists("src.interview"),
            "safety": _module_exists("src.safety"),
            "history_store": _module_exists("src.history_store"),
        }

    @classmethod
    def call(cls, action: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        """按绑定调用业务函数并解开 Envelope；未绑定时返回 None 表示进入样例演练。"""

        binding = cls.CALL_BINDINGS.get(action)
        if binding is None:
            return None
        module_name, func_name = binding
        fn = _import_callable(module_name, func_name)
        if fn is None:
            return None
        try:
            kwargs = _filter_kwargs(fn, payload)
            raw = fn(**kwargs)
        except Exception as exc:  # noqa: BLE001 - 界面只展示可读提示，不暴露内部栈
            return {
                "state": "error",
                "data": None,
                "error_code": ErrorCode.INTERNAL_ERROR.value,
                "message": f"调用 {func_name} 失败：{type(exc).__name__}",
            }
        return _unwrap_envelope(raw)


def _module_exists(module_name: str) -> bool:
    import importlib.util

    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ValueError):
        return False


def _import_callable(module_name: str, func_name: str) -> Callable[..., Any] | None:
    import importlib

    try:
        module = importlib.import_module(module_name)
    except ImportError:
        return None
    return getattr(module, func_name, None)


def _filter_kwargs(fn: Callable[..., Any], payload: dict[str, Any]) -> dict[str, Any]:
    """只传目标函数接受的命名参数，避免联调期签名差异导致 TypeError。"""

    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return dict(payload)
    if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return dict(payload)
    return {k: v for k, v in payload.items() if k in params}


def _unwrap_envelope(raw: Any) -> dict[str, Any]:
    """统一信封解析；业务模块直接返回 dict 时按成功数据兼容。"""

    if isinstance(raw, dict) and "state" in raw and "message" in raw:
        return raw
    return {"state": "success", "data": raw, "error_code": None, "message": "ok"}


# ---------------------------------------------------------------------------
# 4. 会话状态初始化与 F8 保存触发点
# ---------------------------------------------------------------------------


def _init_state() -> None:
    """初始化页面会话状态；仅在首次进入时解析 URL 演示参数。"""

    defaults: dict[str, Any] = {
        "ui_stage": "input",
        "ui_scenario": "backend_demo",
        "ui_demo_source": "sample",  # sample: 仓库样例; drill: 样例演练
        "ui_readonly_sample": False,
        "ui_jd_text": "",
        "ui_resume_text": "",
        "ui_sync_widgets": False,
        "ui_docx_filename": "",
        "ui_resume_analysis": None,
        "ui_diagnosis_snapshot": None,
        "ui_input_changed_notice": "",
        "ui_feedback_mode": "immediate",
        "ui_feedback_mode_locked": False,
        "ui_question_count": 5,
        "ui_record_id": None,
        "ui_created_at": None,
        "ui_interview_state": None,
        "ui_question_feedbacks": [],
        "ui_evaluation_report": None,
        "ui_display_status": "in_progress",
        "ui_last_error": None,
        "ui_save_message": "",
        "ui_history_refresh": 0,
        "ui_pending_followups": [],
        "ui_pending_feedback": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

    # URL 演示深链：?view=history 或 ?view=report&sample=s_demo_completed
    # 仅在会话首次初始化时生效，避免覆盖后续页面导航
    if not st.session_state.get("ui_initialized"):
        params = st.query_params
        view = str(params.get("view", ""))
        if view in STAGE_IDS:
            st.session_state["ui_stage"] = view
        sample_param = str(params.get("sample", ""))
        if sample_param in ("s_demo_in_progress", "s_demo_completed"):
            _apply_readonly_sample(sample_param)
        st.session_state["ui_initialized"] = True


def _invalidate_stale_diagnosis() -> None:
    """输入与诊断快照不一致时立即失效旧诊断，避免展示与当前 JD/简历矛盾的旧摘要。"""

    # 先按控件当前值刷新规范文本：非输入页 Streamlit 会回收 text_area 的 widget key，
    # 此时保留规范文本，避免误判为「输入被清空」
    if not st.session_state.get("ui_sync_widgets"):
        for widget_key, state_key in (
            ("ui_jd_widget", "ui_jd_text"),
            ("ui_resume_widget", "ui_resume_text"),
        ):
            if widget_key in st.session_state:
                value = st.session_state[widget_key]
                if value or st.session_state.get("ui_stage") == "input":
                    st.session_state[state_key] = value

    analysis = st.session_state.get("ui_resume_analysis")
    if not analysis:
        return
    snapshot = st.session_state.get("ui_diagnosis_snapshot")
    jd = st.session_state.get("ui_jd_text", "").strip()
    resume = st.session_state.get("ui_resume_text", "").strip()
    if not snapshot or snapshot.get("jd") != jd or snapshot.get("resume") != resume:
        st.session_state["ui_resume_analysis"] = None
        st.session_state["ui_diagnosis_snapshot"] = None
        st.session_state["ui_input_changed_notice"] = (
            "输入已变更，旧诊断结果已失效；请重新载入样例或等待成员 3 模块接入后重新诊断。"
        )


def _reset_drill() -> None:
    """清空当前演练会话（保留历史列表与当前所在阶段）。"""

    keys = [
        "ui_scenario", "ui_demo_source", "ui_readonly_sample", "ui_jd_text",
        "ui_resume_text", "ui_docx_filename", "ui_resume_analysis",
        "ui_diagnosis_snapshot", "ui_input_changed_notice",
        "ui_jd_widget", "ui_resume_widget", "ui_scenario_widget",
        "ui_feedback_mode", "ui_feedback_mode_locked", "ui_question_count",
        "ui_feedback_mode_widget", "ui_question_count_widget",
        "ui_record_id", "ui_created_at", "ui_interview_state",
        "ui_question_feedbacks", "ui_evaluation_report", "ui_display_status",
        "ui_last_error", "ui_save_message", "ui_pending_followups",
        "ui_pending_feedback",
    ]
    for key in keys:
        if key in st.session_state:
            del st.session_state[key]
    _init_state()
    st.session_state["ui_sync_widgets"] = True


def _current_record_dict() -> dict[str, Any]:
    """把当前页面状态组装成符合 SessionRecord v0.1 的字典。"""

    record_id = st.session_state["ui_record_id"]
    created_at = st.session_state["ui_created_at"] or datetime.now(timezone.utc).isoformat()
    interview_state = st.session_state["ui_interview_state"] or {}
    return {
        "record_id": record_id,
        "created_at": created_at,
        "job_profile_snapshot": st.session_state["ui_jd_text"],
        "resume_snapshot": st.session_state["ui_resume_text"],
        "feedback_mode": st.session_state["ui_feedback_mode"],
        "interview_state": interview_state,
        "question_feedbacks": st.session_state["ui_question_feedbacks"],
        "evaluation_report": st.session_state["ui_evaluation_report"],
        "display_status": st.session_state["ui_display_status"],
    }


def _persist_current_record() -> tuple[bool, str]:
    """F8 保存触发点：通过成员 1 的 save_session 原子落盘，失败不宣称已保存。"""

    if not AUTO_SAVE_BY_UI or st.session_state.get("ui_readonly_sample"):
        return True, "样例只读回看，未写入 data/sessions。"
    if not st.session_state.get("ui_record_id"):
        return True, "尚未开始面试，无需保存。"

    payload = _current_record_dict()
    created_at = payload["created_at"]
    if isinstance(created_at, str):
        payload["created_at"] = datetime.fromisoformat(created_at)
    base = create_session_record(
        job_profile=payload["job_profile_snapshot"],
        resume=payload["resume_snapshot"],
        feedback_mode=payload["feedback_mode"],
        question_count=payload["interview_state"].get("question_count", 5),
        resume_points=payload["interview_state"].get("resume_points", []),
        session_id=payload["record_id"],
        created_at=payload["created_at"],
    )
    merged = {**base.model_dump(mode="json"), **payload}
    merged["created_at"] = base.created_at
    envelope = save_session(merged, sessions_dir=SESSIONS_DIR)
    if envelope["state"] != "success":
        message = f"保存失败（{envelope['error_code']}）：{envelope['message']}"
        st.session_state["ui_save_message"] = message
        return False, message
    st.session_state["ui_save_message"] = f"已保存到本地：{payload['record_id']}"
    st.session_state["ui_history_refresh"] += 1
    return True, st.session_state["ui_save_message"]


def _apply_readonly_sample(record_id: str) -> None:
    """加载 data/samples 中的契约样例用于只读回看（不覆盖样例文件）。"""

    record = _load_sample_snapshot(record_id)
    if record is None:
        st.session_state["ui_last_error"] = {
            "error_code": ErrorCode.STORAGE_ERROR.value,
            "message": f"读取样例 {record_id} 失败。",
        }
        return
    _load_record_to_state(record, readonly=True)
    st.session_state["ui_stage"] = "report" if record.get("evaluation_report") else "interview"


def _load_record_to_state(record: dict[str, Any], *, readonly: bool = False) -> None:
    """把契约 SessionRecord 载入页面状态；同时固化 feedback_mode（F8-06）。"""

    state = record["interview_state"]
    scenario = _infer_scenario(record) or "backend_demo"
    pending = rebuild_pending_followups(state)
    state["pending_followups"] = pending
    st.session_state.update(
        {
            "ui_readonly_sample": readonly,
            "ui_record_id": record["record_id"],
            "ui_created_at": record["created_at"],
            "ui_scenario": scenario,
            "ui_jd_text": record["job_profile_snapshot"],
            "ui_resume_text": record["resume_snapshot"],
            "ui_feedback_mode": record["feedback_mode"],
            "ui_feedback_mode_locked": True,
            "ui_question_count": state.get("question_count", 5),
            "ui_interview_state": state,
            "ui_question_feedbacks": record.get("question_feedbacks", []),
            "ui_evaluation_report": record.get("evaluation_report"),
            "ui_display_status": record.get("display_status", "in_progress"),
            "ui_resume_analysis": None,
            "ui_diagnosis_snapshot": None,
            "ui_input_changed_notice": "",
            "ui_pending_feedback": None,
            "ui_pending_followups": pending,
            "ui_last_error": None,
            "ui_save_message": "样例只读回看" if readonly else "",
        }
    )
    # 延后在下次渲染前同步控件显示值（Streamlit 禁止在控件实例化后直接改写其 key）
    st.session_state["ui_sync_widgets"] = True


def _start_drill() -> None:
    """以样例演练方式创建一场新会话（不调用模型，使用虚构预置演示内容）。"""

    scenario = st.session_state["ui_scenario"]
    base_id = "s_demo_in_progress" if scenario == "backend_demo" else "s_demo_completed"
    sample = _load_sample_snapshot(base_id)
    if sample is None:
        st.session_state["ui_last_error"] = {
            "error_code": ErrorCode.STORAGE_ERROR.value,
            "message": "无法读取仓库脱敏样例，请检查 data/samples 目录。",
        }
        return

    record_id = new_session_id()
    created_at = datetime.now(timezone.utc)
    mode = st.session_state["ui_feedback_mode"]
    count = st.session_state["ui_question_count"]
    drill = SAMPLE_DRILLS[scenario]
    questions = [dict(q) for q in drill["questions"][:count]]

    base = create_session_record(
        job_profile=sample["job_profile_snapshot"],
        resume=sample["resume_snapshot"],
        feedback_mode=mode,
        question_count=count,
        resume_points=sample["interview_state"].get("resume_points", []),
        session_id=record_id,
        created_at=created_at,
    )
    state = base.interview_state.model_dump(mode="json")
    state.update(
        {
            "status": "interviewing",
            "scenario": scenario,
            "question_count": count,
            "questions": questions,
            "current_index": 0,
            "answers": [],
            "scores": [],
            "pending_followups": [],
        }
    )
    record = {**base.model_dump(mode="json"), "interview_state": state}
    _load_record_to_state(record, readonly=False)
    st.session_state["ui_resume_analysis"] = SAMPLE_RESUME_ANALYSIS[scenario]
    st.session_state["ui_diagnosis_snapshot"] = {
        "jd": sample["job_profile_snapshot"],
        "resume": sample["resume_snapshot"],
        "scenario": scenario,
    }
    st.session_state["ui_feedback_mode_locked"] = True
    st.session_state["ui_stage"] = "interview"
    _persist_current_record()


def _submit_drill_answer(answer: str) -> None:
    """样例演练：每题恰好一条未评分反馈，答案与反馈一一对应，绝不虚构证据。"""

    state = st.session_state["ui_interview_state"]
    idx = state["current_index"]
    questions = state["questions"]
    if idx >= len(questions):
        return

    question = questions[idx]
    qid = question["question_id"]
    state["answers"].append(answer)
    # 反馈严格对应当前回答；样例演练未接入评分模型，score=None
    feedback = build_drill_feedback(qid, answer)
    state["scores"].append(feedback["score"])
    st.session_state["ui_question_feedbacks"].append(feedback)

    # 追问权限只认当前记录自身的 scenario，禁止读取全局页面场景导致跨样例串用
    scenario = state.get("scenario")
    drill = SAMPLE_DRILLS.get(scenario) if scenario else None
    followup_text = (drill["followups"].get(qid) if drill else None)
    if followup_text:
        pending = st.session_state["ui_pending_followups"]
        if not any(item["parent_question_id"] == qid for item in pending):
            pending.append(
                {
                    "question_id": f"{qid}_f1",
                    "text": followup_text,
                    "kind": "follow_up",
                    "parent_question_id": qid,
                }
            )
    # 待追问随会话一起落盘，重启或从历史切换后可恢复
    state["pending_followups"] = list(st.session_state["ui_pending_followups"])

    state["current_index"] = idx + 1
    st.session_state["ui_pending_feedback"] = feedback
    _persist_current_record()


def _insert_pending_followup() -> None:
    """把一条待追问插入到当前题目之后，并使「继续追问」真正进入 F5 追问路径。"""

    state = st.session_state["ui_interview_state"]
    pending = st.session_state["ui_pending_followups"] or rebuild_pending_followups(state)
    if not pending:
        return
    followup = dict(pending.pop(0))
    insert_at = min(int(state.get("current_index", 0)), len(state["questions"]))
    state["questions"].insert(insert_at, followup)
    st.session_state["ui_pending_followups"] = pending
    state["pending_followups"] = list(pending)
    _persist_current_record()


def _finish_drill() -> None:
    """样例演练结束：按实际题数口径生成无总分报告，绝不用预置样例报告冒充作答评价。"""

    state = st.session_state["ui_interview_state"]
    counts = progress_counts(state)
    report = build_drill_report(
        counts["answered"],
        counts["total"],
        main_count=counts["main"],
        followup_count=counts["followups"],
    )
    state["status"] = "completed"
    state["report_ref"] = st.session_state["ui_record_id"]
    st.session_state["ui_evaluation_report"] = report
    st.session_state["ui_display_status"] = "completed"
    st.session_state["ui_stage"] = "report"
    _persist_current_record()


# ---------------------------------------------------------------------------
# 5. 通用渲染组件（空态 / 错误态 / 加载态 / 敏感提醒 / 步骤条）
# ---------------------------------------------------------------------------


def _section(title: str, subtitle: str = "") -> None:
    st.markdown(
        f'<div class="ui-section"><p class="ui-section-title">{html.escape(title)}</p>'
        + (f'<p class="ui-section-sub">{html.escape(subtitle)}</p>' if subtitle else "")
        + "</div>",
        unsafe_allow_html=True,
    )


def _render_hero(mode_text: str, mode_kind: str) -> None:
    badge_cls = "ui-badge-backend" if mode_kind == "backend" else "ui-badge-demo"
    st.markdown(
        f'<div class="ui-hero"><h1>简历优化与模拟面试助手'
        f'<span class="ui-badge {badge_cls}">{html.escape(mode_text)}</span></h1>'
        '<p>看简历 → 改简历 → 练面试 → 看复盘 · 基于公共契约 v'
        f'{html.escape(CONTRACT_VERSION)} · 全部演示内容均为虚构脱敏样例</p></div>',
        unsafe_allow_html=True,
    )


def _render_steps(current: str) -> None:
    order = [item[0] for item in STAGES if item[0] != "history"]
    chunks: list[str] = []
    current_pos = order.index(current) if current in order else -1
    for idx, stage_id in enumerate(order):
        label = dict(STAGES)[stage_id]
        cls = "ui-step"
        if stage_id == current:
            cls += " ui-step-active"
        elif current_pos >= 0 and idx < current_pos:
            cls += " ui-step-done"
        chunks.append(f'<span class="{cls}">{html.escape(label)}</span>')
    st.markdown('<div class="ui-steps">' + "".join(chunks) + "</div>", unsafe_allow_html=True)


def _render_error(envelope: dict[str, Any] | None) -> None:
    """统一错误态：显示错误码、可读提示与建议动作，不暴露密钥或上游原文。"""

    if not envelope:
        return
    code = str(envelope.get("error_code") or "UNKNOWN")
    message = str(envelope.get("message") or "操作失败")
    st.error(f"**{code}**：{message}")
    hint = ERROR_HINTS.get(code)
    if hint:
        st.caption(f"处理建议：{hint}")


def _render_empty(message: str, action_label: str = "") -> None:
    st.info(message)
    if action_label:
        st.caption(action_label)


def _render_sensitive_hints(text: str) -> None:
    """界面侧敏感信息提醒（配合成员 5 的安全措施，不替代安全过滤）。"""

    patterns = {
        "手机号": r"(?<!\d)1[3-9]\d{9}(?!\d)",
        "邮箱": r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}",
        "身份证号": r"(?<!\d)\d{17}[\dXx](?!\d)",
    }
    hits = [name for name, pattern in patterns.items() if re.search(pattern, text)]
    if hits:
        st.warning(
            f"检测到疑似{'、'.join(hits)}。演示与截图请仅使用虚构脱敏样例，"
            "不要上传真实简历、真实联系方式或真实 API Key。"
        )


def _score_text(value: Any) -> str:
    """未评分显示为“未评分”，绝不以 0 分冒充。"""

    try:
        score = float(value)
    except (TypeError, ValueError):
        return "未评分"
    if not (0 <= score <= 100):
        return "未评分"
    return f"{score:.0f}"


def _format_created_at(raw: Any) -> str:
    try:
        return datetime.fromisoformat(str(raw)).strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(raw)


# ---------------------------------------------------------------------------
# 6. 侧边栏：阶段导航 + F8 历史列表 + 样例入口 + 隐私提醒
# ---------------------------------------------------------------------------


def _render_sidebar(detected: dict[str, bool]) -> None:
    with st.sidebar:
        st.markdown("### 导航与操作")
        for stage_id, label in STAGES:
            if st.button(
                label,
                key=f"nav_{stage_id}",
                use_container_width=True,
                type="primary" if st.session_state["ui_stage"] == stage_id else "secondary",
            ):
                st.session_state["ui_stage"] = stage_id
                if stage_id == "history":
                    st.session_state["ui_history_refresh"] += 1
                st.rerun()

        st.divider()
        st.markdown("### F8 本地历史")
        if st.button("刷新历史列表", key="btn_refresh_history", use_container_width=True):
            st.session_state["ui_history_refresh"] += 1
            st.rerun()

        env = list_sessions(sessions_dir=SESSIONS_DIR)
        if env["state"] != "success":
            _render_error(env)
        else:
            sessions = env["data"]["sessions"]
            invalid = env["data"].get("invalid_files", [])
            if invalid:
                st.warning(f"已跳过 {len(invalid)} 个损坏或不符合契约的历史文件，未影响其余记录。")
            if not sessions:
                st.caption("暂无本地会话记录。开始一次样例演练后会自动保存。")
            for item in sessions[:12]:
                mode = MODE_LABELS.get(item["feedback_mode"], item["feedback_mode"])
                status = STATUS_LABELS.get(item["display_status"], item["display_status"])
                label = (
                    f"{_format_created_at(item['created_at'])} · {mode} · {status} · "
                    f"答 {_session_progress(item)} · "
                    f"总分 {_score_text(item['total_score'])}"
                )
                with st.expander(label, expanded=False):
                    st.caption(f"岗位：{item['job_profile_snapshot'][:60]}")
                    st.caption(f"ID：`{item['record_id']}`")
                    if st.button("打开并切换", key=f"open_{item['record_id']}", use_container_width=True):
                        loaded = load_session(item["record_id"], sessions_dir=SESSIONS_DIR)
                        if loaded["state"] == "success":
                            record = loaded["data"]["record"]
                            _load_record_to_state(record, readonly=False)
                            st.session_state["ui_stage"] = (
                                "report" if record.get("evaluation_report") else "interview"
                            )
                            st.rerun()
                        else:
                            _render_error(loaded)

        st.divider()
        st.markdown("### 脱敏样例回看")
        sample_env = list_sessions(sessions_dir=SAMPLES_DIR)
        if sample_env["state"] == "success":
            for item in sample_env["data"]["sessions"]:
                if st.button(
                    f"样例：{item['record_id']}",
                    key=f"sample_{item['record_id']}",
                    use_container_width=True,
                ):
                    _apply_readonly_sample(item["record_id"])
                    st.rerun()

        st.divider()
        with st.expander("联调状态与隐私说明"):
            st.write(
                f"- 公共契约：`src/contracts.py` v{CONTRACT_VERSION}\n"
                f"- F8 存储：`src/history_store.py`（{'可用' if detected['history_store'] else '缺失'}）\n"
                f"- 简历模块：`src/resume.py`（{'已合入' if detected['resume'] else '待合入'}）\n"
                f"- 面试模块：`src/interview.py`（{'已合入' if detected['interview'] else '待合入'}）\n"
                f"- 安全模块：`src/safety.py`（{'已合入' if detected['safety'] else '待合入'}）"
            )
            st.caption(
                "真实 Key 只放本地 .env；真实简历与真实会话不入仓库。"
                "界面只展示契约字段，不直接调用模型。"
            )


# ---------------------------------------------------------------------------
# 7. 页面一：材料输入（F1 / F2）
# ---------------------------------------------------------------------------


def _sync_widgets_from_state() -> None:
    """仅在外部改写了规范状态（样例载入/历史切换/清空）后，覆盖控件显示值。"""

    st.session_state["ui_jd_widget"] = st.session_state["ui_jd_text"]
    st.session_state["ui_resume_widget"] = st.session_state["ui_resume_text"]
    st.session_state["ui_scenario_widget"] = st.session_state["ui_scenario"]
    st.session_state["ui_feedback_mode_widget"] = st.session_state["ui_feedback_mode"]
    st.session_state["ui_question_count_widget"] = st.session_state["ui_question_count"]
    st.session_state["ui_sync_widgets"] = False


def _render_input() -> None:
    if st.session_state["ui_sync_widgets"]:
        _sync_widgets_from_state()
    else:
        # 从其他页面切回时 Streamlit 会回收 widget key，用规范文本回填，避免已填内容丢失
        if "ui_jd_widget" not in st.session_state and st.session_state["ui_jd_text"]:
            st.session_state["ui_jd_widget"] = st.session_state["ui_jd_text"]
        if "ui_resume_widget" not in st.session_state and st.session_state["ui_resume_text"]:
            st.session_state["ui_resume_widget"] = st.session_state["ui_resume_text"]
    _section("① 材料输入", "填写目标岗位 JD 与个人简历；支持虚构脱敏样例一键体验")
    _render_sensitive_hints(st.session_state["ui_jd_text"] + "\n" + st.session_state["ui_resume_text"])

    col_left, col_right = st.columns(2)
    with col_left:
        st.subheader("目标岗位 JD")
        st.session_state["ui_jd_text"] = st.text_area(
            "岗位描述",
            height=210,
            placeholder="粘贴目标岗位的职责与任职要求（演示请用虚构脱敏内容）",
            key="ui_jd_widget",
        )
    with col_right:
        st.subheader("个人简历")
        st.session_state["ui_resume_text"] = st.text_area(
            "简历正文",
            height=150,
            placeholder="粘贴简历文本，或上传 .docx 后由成员 3 的解析模块回填",
            key="ui_resume_widget",
        )
        uploaded = st.file_uploader(
            "上传 .docx 简历（仅支持 .docx）",
            type=["docx"],
            key="resume_uploader",
        )
        if uploaded is not None:
            st.session_state["ui_docx_filename"] = uploaded.name
            st.info(
                f"已选择 `{uploaded.name}`。F2 的正文段落与表格解析由成员 3 的 `src/resume.py` 提供；"
                "该模块尚未合入时，请粘贴文本以继续体验界面流程。"
            )
        # 非 .docx 文件通过 file_uploader 拒绝；这里给出明确口径，避免误解
        st.caption("不支持 .pdf / .doc / 扫描件 / 加密文件；不承诺还原版式。")

    st.divider()
    # 场景 widget 仅在缺失或外部同步时回填，禁止在渲染前覆盖用户选择
    if "ui_scenario_widget" not in st.session_state:
        st.session_state["ui_scenario_widget"] = st.session_state["ui_scenario"]
    st.caption("样例单选项只表示待载入的临时选择；点击「一键载入样例并预览」后才会切换当前场景、JD/简历与诊断。")
    c1, c2, c3 = st.columns([1.2, 1.4, 0.8])
    with c1:
        st.radio(
            "载入虚构脱敏样例",
            options=["backend_demo", "data_demo"],
            format_func=lambda x: "Python 后端实习生样例" if x == "backend_demo" else "数据分析实习生样例",
            horizontal=True,
            key="ui_scenario_widget",
        )
        if st.button("一键载入样例并预览", key="btn_load_sample", use_container_width=True):
            scenario = st.session_state["ui_scenario_widget"]
            st.session_state["ui_scenario"] = scenario
            base_id = "s_demo_in_progress" if scenario == "backend_demo" else "s_demo_completed"
            sample = _load_sample_snapshot(base_id)
            if sample:
                st.session_state["ui_jd_text"] = sample["job_profile_snapshot"]
                st.session_state["ui_resume_text"] = sample["resume_snapshot"]
                st.session_state["ui_resume_analysis"] = SAMPLE_RESUME_ANALYSIS[scenario]
                st.session_state["ui_diagnosis_snapshot"] = {
                    "jd": sample["job_profile_snapshot"],
                    "resume": sample["resume_snapshot"],
                    "scenario": scenario,
                }
                st.session_state["ui_input_changed_notice"] = ""
                st.session_state["ui_readonly_sample"] = False
                st.session_state["ui_sync_widgets"] = True
                st.rerun()
            else:
                _render_error({"error_code": ErrorCode.STORAGE_ERROR.value, "message": "样例读取失败"})
    with c2:
        if st.button("解析并进入诊断优化 →", key="btn_go_diagnosis", type="primary", use_container_width=True):
            jd = st.session_state["ui_jd_text"].strip()
            resume = st.session_state["ui_resume_text"].strip()
            err = None
            if not jd or not resume:
                err = {
                    "error_code": ErrorCode.INPUT_INVALID.value,
                    "message": "岗位 JD 与简历正文均不能为空；请先填写或载入虚构样例。",
                }
            else:
                err = length_error("岗位 JD", jd) or length_error("简历正文", resume)
            if err is None:
                pending_scenario = st.session_state.get("ui_scenario_widget")
                if pending_scenario and pending_scenario != st.session_state["ui_scenario"]:
                    err = {
                        "error_code": ErrorCode.INPUT_INVALID.value,
                        "message": "已切换样例单选项但未点击「一键载入样例并预览」，请先载入样例再继续，避免题库与简历错配。",
                    }
            if err is None and st.session_state["ui_resume_analysis"] is None:
                # 联调提示：成员 3 的 analyze_resume 合入前，不自行生成诊断内容
                stale_hint = (
                    "输入已变更，旧诊断结果已失效；请重新载入样例。"
                    if st.session_state.get("ui_input_changed_notice")
                    else "请先点击「一键载入样例并预览」获取诊断展示数据。"
                )
                err = {
                    "error_code": ErrorCode.INPUT_INVALID.value,
                    "message": (
                        f"当前为样例演练模式：{stale_hint}"
                        "成员 3 的 src/resume.py 合入后将自动调用其解析与诊断接口。"
                    ),
                }
            st.session_state["ui_last_error"] = err
            if err is None:
                st.session_state["ui_stage"] = "diagnosis"
            st.rerun()
    with c3:
        if st.button("清空输入", key="btn_clear_input", use_container_width=True):
            st.session_state["ui_jd_text"] = ""
            st.session_state["ui_resume_text"] = ""
            st.session_state["ui_docx_filename"] = ""
            st.session_state["ui_resume_analysis"] = None
            st.session_state["ui_diagnosis_snapshot"] = None
            st.session_state["ui_input_changed_notice"] = ""
            st.session_state["ui_last_error"] = None
            st.session_state["ui_sync_widgets"] = True
            st.rerun()


# ---------------------------------------------------------------------------
# 8. 页面二：诊断与优化（F3 / F4，渲染 ResumeAnalysis）
# ---------------------------------------------------------------------------


def _render_diagnosis() -> None:
    _section("② 诊断与优化", "对照 JD 展示岗位要求、简历证据、差距与 STAR 改写对照")
    analysis = st.session_state.get("ui_resume_analysis")
    if not analysis:
        _render_empty("暂无诊断结果。请回到「① 材料输入」载入样例或等待成员 3 模块接入。")
        return
    if analysis.get("status") == "error":
        _render_error(
            {"error_code": ErrorCode.INVALID_MODEL_OUTPUT.value, "message": analysis.get("error") or "诊断失败"}
        )
        return

    match_items = analysis.get("match_items", [])
    requirements = analysis.get("jd_requirements", [])
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("岗位要求", len(requirements))
    col2.metric("匹配 / 部分匹配", sum(1 for item in match_items if item.get("evidence")))
    col3.metric("存在差距", sum(1 for item in match_items if item.get("gap")))
    col4.metric("风险提示", sum(1 for item in match_items if item.get("risk")))

    st.markdown(f"**简历摘要（样例）**：{analysis.get('resume_summary', '')}")
    st.caption("口径提示：“简历未体现”不等于“候选人不会”，缺失事实请向本人确认后再补充。")

    st.subheader("岗位要求与简历证据")
    if requirements:
        st.write("目标岗位要求：" + " · ".join(requirements))
    if match_items:
        rows = []
        for item in match_items:
            rows.append(
                {
                    "岗位要求": item.get("requirement", ""),
                    "简历证据": "；".join(item.get("evidence", [])) or "—",
                    "差距（待补充）": item.get("gap") or "—",
                    "风险提示": item.get("risk") or "—",
                }
            )
        st.dataframe(rows, use_container_width=True, hide_index=True)
    else:
        _render_empty("暂无匹配项数据。")

    st.subheader("STAR 改写前后对照")
    pairs = analysis.get("rewrite_pairs", [])
    if not pairs:
        _render_empty("暂无改写对照。")
    for idx, pair in enumerate(pairs, start=1):
        with st.expander(f"改写对照 {idx}（含 [待确认] 事实标记）", expanded=idx == 1):
            c_old, c_new = st.columns(2)
            with c_old:
                st.markdown('<div class="ui-compare-original">', unsafe_allow_html=True)
                st.markdown(f'<span class="ui-label">原表述</span>', unsafe_allow_html=True)
                st.write(pair.get("original", ""))
                st.markdown("</div>", unsafe_allow_html=True)
            with c_new:
                st.markdown('<div class="ui-compare-suggested">', unsafe_allow_html=True)
                st.markdown(f'<span class="ui-label">建议稿（不编造事实）</span>', unsafe_allow_html=True)
                st.write(pair.get("suggested", ""))
                st.markdown("</div>", unsafe_allow_html=True)
            pending = pair.get("pending_facts", [])
            if pending:
                st.warning("待用户确认的事实：" + "；".join(pending))

    missing = analysis.get("missing_info", [])
    if missing:
        st.warning("待补充信息：" + "；".join(missing))

    st.divider()
    if st.button("确认并设置模拟面试 →", key="btn_go_setup", type="primary"):
        st.session_state["ui_stage"] = "setup"
        st.rerun()


# ---------------------------------------------------------------------------
# 9. 页面三：面试设置（F5 / F7 模式固化）
# ---------------------------------------------------------------------------


def _render_setup() -> None:
    if st.session_state["ui_sync_widgets"]:
        _sync_widgets_from_state()
    _section("③ 模拟面试设置", "开始前选定反馈时机与题量；开始后本次面试不中途切换模式")
    locked = st.session_state["ui_feedback_mode_locked"]
    current_mode = st.session_state["ui_feedback_mode"]
    # 仅在 widget key 被回收时回填规范状态，其余情况不覆盖用户当前选择
    if "ui_feedback_mode_widget" not in st.session_state:
        st.session_state["ui_feedback_mode_widget"] = current_mode
    if "ui_question_count_widget" not in st.session_state:
        st.session_state["ui_question_count_widget"] = st.session_state["ui_question_count"]
    # widget key 与持久化状态 key 分离：切页时持久化状态不被 Streamlit 回收
    st.session_state["ui_feedback_mode"] = st.radio(
        "反馈时机（F7）",
        options=["immediate", "deferred"],
        format_func=lambda x: (
            "即时反馈：每题提交后即可看逐题点评；结束后生成综合报告（默认）"
            if x == "immediate"
            else "结束后统一反馈：作答过程中不展示分数与点评，结束后一起呈现"
        ),
        disabled=locked,
        key="ui_feedback_mode_widget",
    )

    st.session_state["ui_question_count"] = st.select_slider(
        "面试主问题数量（F5，3–8 题）",
        options=list(range(3, 9)),
        disabled=locked,
        key="ui_question_count_widget",
    )

    st.info(
        "反馈时机在开始面试时固化并写入本地会话记录；重启页面或从历史切换后仍保持一致。"
    )

    c1, c2 = st.columns(2)
    with c1:
        if st.button("← 返回诊断优化", key="btn_setup_back", use_container_width=True):
            st.session_state["ui_stage"] = "diagnosis"
            st.rerun()
    with c2:
        if st.button("开始样例模拟面试 →", key="btn_start_interview", type="primary", use_container_width=True):
            if not st.session_state["ui_jd_text"].strip() or not st.session_state["ui_resume_text"].strip():
                st.session_state["ui_last_error"] = {
                    "error_code": ErrorCode.INPUT_INVALID.value,
                    "message": "缺少岗位 JD 或简历正文，请先返回「① 材料输入」。",
                }
                st.rerun()
            else:
                _start_drill()
                st.rerun()


# ---------------------------------------------------------------------------
# 10. 页面四：模拟面试（F5 / F7 双模式渲染）
# ---------------------------------------------------------------------------


def _render_feedback_card(feedback: dict[str, Any], *, is_sample: bool = True) -> None:
    """渲染 F7 逐题反馈；score=None 时显示“未评分”。"""

    tag = "【样例反馈·虚构脱敏】" if is_sample else ""
    st.markdown(f"**{tag}{feedback.get('comment', '')}**")
    c_score, c_conf = st.columns([1, 2])
    c_score.metric("本题得分", _score_text(feedback.get("score")))
    conf = feedback.get("confidence")
    c_conf.caption(f"置信度：{conf or '未提供'}")
    dims = feedback.get("dimension_scores", {})
    if dims:
        st.caption("维度得分：" + " · ".join(f"{k} {v if v is not None else '未评分'}" for k, v in dims.items()))
    if feedback.get("rubric_reasons"):
        st.write("评分理由：")
        for reason in feedback["rubric_reasons"]:
            st.write(f"- {reason}")
    if feedback.get("evidence"):
        st.write("回答证据：" + "；".join(feedback["evidence"]))
    if feedback.get("suggested_answer"):
        with st.expander("改进示例"):
            st.write(feedback["suggested_answer"])


def _render_interview() -> None:
    state = st.session_state.get("ui_interview_state")
    if not state:
        _render_empty("尚未开始面试。请从「① 材料输入」进入，或在侧边栏打开历史记录。")
        return

    _section("④ 模拟面试", "基于岗位与简历的样例演练；即时 / 统一反馈按开始前选定模式呈现")
    mode = st.session_state["ui_feedback_mode"]
    questions = state.get("questions", [])
    answers = state.get("answers", [])
    feedbacks = st.session_state.get("ui_question_feedbacks", [])
    counts = progress_counts(state)
    idx = min(int(state.get("current_index", 0)), len(questions))
    total = counts["total"]
    main_total = counts["main"]
    followup_count = counts["followups"]
    readonly = st.session_state["ui_readonly_sample"]

    st.progress(min(idx / max(total, 1), 1.0), text=f"已完成 {idx} / {total} 题 · {MODE_LABELS.get(mode, mode)}")
    st.caption(
        f"口径：主问题 {main_total} 题，已追加追问 {followup_count} 题，实际总题数 {total} 题；"
        f"已答 {counts['answered']} 题，进度分母按实际总题数 {total} 计。"
    )
    if st.session_state.get("ui_save_message"):
        st.caption(st.session_state["ui_save_message"])

    if idx >= len(questions):
        st.success("本轮设定的问题已完成，可生成综合报告。")
        c1, c2 = st.columns(2)
        with c1:
            if not readonly and st.button("生成综合报告 →", key="btn_finish_interview", type="primary", use_container_width=True):
                _finish_drill()
                st.rerun()
        with c2:
            if not readonly and st.button("提前结束并生成报告", key="btn_early_finish", use_container_width=True):
                _finish_drill()
                st.rerun()
    else:
        question = questions[idx]
        qid = question.get("question_id", f"q{idx + 1}")
        st.markdown(f"### 第 {idx + 1} 题 · `{qid}`")
        st.info(question.get("text", ""))
        if question.get("kind") == "follow_up":
            st.caption(f"追问（关联主问题：{question.get('parent_question_id') or '—'}）")

        answer = st.text_area(
            "你的回答",
            key=f"answer_{qid}_{idx}",
            height=150,
            placeholder="请结合真实经历作答；演示请勿输入真实个人信息",
            disabled=readonly,
        )
        c1, c2, c3 = st.columns([1.3, 1, 1])
        with c1:
            if st.button("提交回答", key="btn_submit_answer", type="primary", use_container_width=True, disabled=readonly):
                err = None
                if not answer.strip():
                    err = {
                        "error_code": ErrorCode.INPUT_INVALID.value,
                        "message": "回答不能为空，请填写后再提交。",
                    }
                else:
                    err = length_error("回答", answer)
                if err is not None:
                    st.session_state["ui_last_error"] = err
                    st.rerun()
                else:
                    st.session_state["ui_last_error"] = None
                    with st.spinner("正在记录回答并展示样例反馈…"):
                        _submit_drill_answer(answer.strip())
                    st.rerun()
        with c2:
            pending = st.session_state["ui_pending_followups"] or rebuild_pending_followups(state)
            if st.session_state["ui_pending_followups"] != pending:
                st.session_state["ui_pending_followups"] = pending
                state["pending_followups"] = list(pending)
            if st.button("继续追问", key="btn_followup", use_container_width=True, disabled=readonly or not pending):
                _insert_pending_followup()
                st.rerun()
        with c3:
            if st.button("结束本场面试", key="btn_end_now", use_container_width=True, disabled=readonly):
                _finish_drill()
                st.rerun()
        if pending:
            next_followup = pending[0]
            st.caption(
                f"待追问（关联主问题 `{next_followup['parent_question_id']}`）：{next_followup['text']}"
            )

    # 逐题反馈展示：即时模式显示；统一模式在结束前绝不提前展示分数/点评
    st.divider()
    if mode == "deferred" and state.get("status") != "completed":
        st.info(
            "当前为「结束后统一反馈」模式：作答过程不展示逐题分数与点评，"
            "完成全部问题或结束后统一呈现。"
        )
    else:
        st.subheader("逐题反馈（F7）")
        st.caption(f"反馈数量与作答一致：{len(feedbacks)} 条反馈 / {len(answers)} 道已答题；未评分显示「未评分」。")
        if not feedbacks:
            _render_empty("暂无逐题反馈。")
        else:
            for fb in feedbacks:
                with st.expander(f"`{fb.get('question_id')}` · 得分 {_score_text(fb.get('score'))}", expanded=False):
                    _render_feedback_card(fb, is_sample=readonly)


# ---------------------------------------------------------------------------
# 11. 页面五：评估报告（F6）
# ---------------------------------------------------------------------------


def _render_report() -> None:
    _section("⑤ 评估报告", "综合亮点、问题证据、维度分与可操作改进建议")
    report = st.session_state.get("ui_evaluation_report")
    if not report:
        _render_empty("尚未生成综合报告。请先完成或结束一场面试。")
        return
    if st.session_state["ui_readonly_sample"]:
        st.info("样例只读回看：以下内容来自仓库 data/samples 虚构脱敏样例，仅展示契约版式，不代表真实模型评分。")
    else:
        st.info("样例演练报告：未接入真实模型评分，不含分数、亮点或证据引用，仅展示流程与记录完整性。")

    answered = len((st.session_state.get("ui_interview_state") or {}).get("answers", []))
    if answered == 0 and not st.session_state["ui_readonly_sample"]:
        st.warning("本轮未作答任何问题，不生成含证据引用的正式评分报告。")

    total = report.get("total_score")
    if total is None:
        st.warning("综合总分未生成（不以 0 分冒充）。原因：" + "；".join(report.get("insufficient_info", [])))
    else:
        st.metric("综合总分（样例）", _score_text(total))

    dims = report.get("dimension_scores", {})
    if dims:
        st.subheader("维度得分")
        for key, value in dims.items():
            c_label, c_val = st.columns([3, 1])
            c_label.write(key)
            c_val.write(_score_text(value))
            if isinstance(value, (int, float)):
                st.progress(float(value) / 100.0)

    c1, c2 = st.columns(2)
    with c1:
        st.subheader("亮点")
        for item in report.get("strengths", []):
            st.write(f"- {item}")
    with c2:
        st.subheader("问题与差距")
        for item in report.get("gaps", []):
            st.write(f"- {item}")

    st.subheader("可操作改进建议")
    for item in report.get("actionable_advice", []):
        st.write(f"- {item}")

    refs = report.get("evidence_refs", [])
    if refs:
        st.caption("证据引用：" + "、".join(refs))
    insufficient = report.get("insufficient_info", [])
    if insufficient:
        st.warning("信息不足与不确定性：" + "；".join(insufficient))

    # 逐题回看（统一模式在报告页完整可见，符合 F8-07）
    feedbacks = st.session_state.get("ui_question_feedbacks", [])
    if feedbacks:
        with st.expander("展开全部逐题反馈（F7）", expanded=False):
            for fb in feedbacks:
                st.markdown(f"**`{fb.get('question_id')}`**")
                _render_feedback_card(fb, is_sample=st.session_state["ui_readonly_sample"])

    st.divider()
    c1, c2 = st.columns(2)
    with c1:
        if st.button("开始新一轮样例演练", key="btn_new_drill", type="primary", use_container_width=True):
            _reset_drill()
            st.session_state["ui_stage"] = "input"
            st.rerun()
    with c2:
        if st.button("查看历史记录 →", key="btn_go_history", use_container_width=True):
            st.session_state["ui_stage"] = "history"
            st.session_state["ui_history_refresh"] += 1
            st.rerun()


# ---------------------------------------------------------------------------
# 12. 页面六：历史记录（F8，列表展示与切换）
# ---------------------------------------------------------------------------


def _render_history() -> None:
    _section("⑥ 本地历史记录（F8）", "从 data/sessions/ 读取独立 JSON；重启后可查看与切换，不做云同步")
    env = list_sessions(sessions_dir=SESSIONS_DIR)
    _render_error(None if env["state"] == "success" else env)
    if env["state"] != "success":
        return

    sessions = env["data"]["sessions"]
    invalid = env["data"].get("invalid_files", [])
    if invalid:
        st.warning("以下文件损坏或不符合契约，已隔离跳过：" + "、".join(x["file"] for x in invalid))

    if not sessions:
        _render_empty("暂无本地会话记录。完成一次样例演练后，记录将按 record_id 独立保存。")
        return

    rows = []
    for item in sessions:
        # 历史列表与面试进度、综合报告共用实际总题数口径（含已插入追问）
        detail = load_session(item["record_id"], sessions_dir=SESSIONS_DIR)
        progress = _session_progress(item)
        if detail["state"] == "success":
            counts = progress_counts(detail["data"]["record"]["interview_state"])
            if counts["followups"]:
                progress += f"（主 {counts['main']}+追问 {counts['followups']}）"
        rows.append(
            {
                "时间": _format_created_at(item["created_at"]),
                "记录 ID": item["record_id"],
                "岗位摘要": item["job_profile_snapshot"].replace("\n", " ")[:42],
                "反馈模式": MODE_LABELS.get(item["feedback_mode"], item["feedback_mode"]),
                "状态": STATUS_LABELS.get(item["display_status"], item["display_status"]),
                "进度": progress,
                "总分": _score_text(item["total_score"]),
            }
        )
    st.dataframe(rows, use_container_width=True, hide_index=True)

    selected = st.selectbox(
        "选择一条记录并切换查看",
        options=[item["record_id"] for item in sessions],
        format_func=lambda rid: f"{rid} · {_format_created_at(next((x['created_at'] for x in sessions if x['record_id'] == rid), ''))}",
        key="history_selectbox",
    )
    c1, c2 = st.columns(2)
    with c1:
        if st.button("打开所选记录", key="btn_open_history", type="primary", use_container_width=True):
            loaded = load_session(selected, sessions_dir=SESSIONS_DIR)
            if loaded["state"] == "success":
                _load_record_to_state(loaded["data"]["record"], readonly=False)
                target = "report" if loaded["data"]["record"].get("evaluation_report") else "interview"
                st.session_state["ui_stage"] = target
                st.rerun()
            else:
                _render_error(loaded)
    with c2:
        if st.button("刷新列表", key="btn_history_refresh", use_container_width=True):
            st.session_state["ui_history_refresh"] += 1
            st.rerun()

    st.caption(
        "说明：历史切换会固化该记录的反馈模式并恢复其样例场景；"
        "逐题反馈随记录独立保存，不串用其他样例，也不覆盖其他会话。"
    )


# ---------------------------------------------------------------------------
# 13. 主入口
# ---------------------------------------------------------------------------


def main() -> None:
    _init_state()
    _invalidate_stale_diagnosis()
    detected = BackendAdapter.detect()
    backend_ready = detected["resume"] and detected["interview"]
    mode_text = "联调预览" if backend_ready else "样例演练 · 未接入模型"
    mode_kind = "backend" if backend_ready else "demo"

    _render_hero(mode_text, mode_kind)
    _render_sidebar(detected)

    if st.session_state["ui_last_error"]:
        _render_error(st.session_state["ui_last_error"])
    if st.session_state.get("ui_input_changed_notice"):
        st.warning(st.session_state["ui_input_changed_notice"])

    stage = st.session_state["ui_stage"]
    if stage != "history":
        _render_steps(stage)

    renderers = {
        "input": _render_input,
        "diagnosis": _render_diagnosis,
        "setup": _render_setup,
        "interview": _render_interview,
        "report": _render_report,
        "history": _render_history,
    }
    renderers.get(stage, _render_input)()

    with st.expander("操作说明（成员 4）", expanded=False):
        st.markdown(
            "1. **材料输入**：载入虚构脱敏样例或粘贴 JD/简历；.docx 上传的正文与表格解析由成员 3 提供。\n"
            "2. **诊断优化**：查看岗位要求、证据、差距与 STAR 改写对照，[待确认] 事实须本人确认。\n"
            "3. **面试设置**：开始前选定反馈时机（即时/结束后统一）与 3–8 题量，开始后不可中途改模式。\n"
            "4. **模拟面试**：回答问题，可追问或提前结束；统一模式过程中不提前展示分数与点评。\n"
            "5. **评估报告**：查看总分、维度分、亮点、差距与改进建议；未评分项显示“未评分”。\n"
            "6. **历史记录**：按 record_id 独立保存于 data/sessions/，重启后可在侧边栏或本页切换回看。"
        )


__all__ = ["BackendAdapter", "main"]
