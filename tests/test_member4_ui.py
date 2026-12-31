# -*- coding: utf-8 -*-
"""成员 4 界面自测：用虚构脱敏样例验证 F1–F8 流程与组长复审清单。

不依赖真实 LLM_API_KEY，不发起模型请求；使用 Streamlit 官方 AppTest 驱动真实页面。
覆盖：样例切换、继续追问、题量/作答/反馈一致、无关与零作答不评分、
重启回看跨场景不串反馈、输入变更诊断失效、即时/统一反馈门控、超长与空白错误态。
"""

from __future__ import annotations

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from src.contracts import (
    ErrorCode,
    EvaluationReport,
    QuestionFeedback,
    QuestionItem,
    ResumeAnalysis,
    SessionRecord,
)
from src import ui

APP_PATH = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture(autouse=True)
def isolated_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """把演示会话写入临时目录，避免测试污染仓库 data/sessions/。"""

    monkeypatch.setattr(ui, "SESSIONS_DIR", tmp_path / "sessions")


def _app() -> AppTest:
    return AppTest.from_file(str(APP_PATH), default_timeout=20).run()


def _click(at: AppTest, label: str) -> AppTest:
    btn = next((b for b in at.button if b.label == label), None)
    assert btn is not None, f"找不到按钮：{label}"
    btn.click()
    return at.run()


def _text(at: AppTest) -> str:
    parts: list[str] = []
    for attr in (
        "title", "header", "subheader", "markdown", "info",
        "success", "warning", "error", "caption", "text", "metric",
    ):
        for block in getattr(at, attr, []):
            value = getattr(block, "value", getattr(block, "label", ""))
            if isinstance(value, str):
                parts.append(value)
    parts.extend(str(exp.label) for exp in getattr(at, "expander", []))
    return "\n".join(parts)


def test_app_starts_without_api_key() -> None:
    at = _app()
    assert not at.exception, [str(e.value) for e in at.exception]
    assert "材料输入" in _text(at)
    assert any(b.label == "一键载入样例并预览" for b in at.button)


def test_empty_input_shows_error_state() -> None:
    at = _click(_app(), "解析并进入诊断优化 →")
    assert at.session_state["ui_stage"] == "input"
    err = at.session_state["ui_last_error"]
    assert err is not None
    assert err["error_code"] == ErrorCode.INPUT_INVALID.value
    assert "不能为空" in err["message"]


def test_oversized_input_shows_error_state() -> None:
    at = _app()
    at.session_state["ui_jd_widget"] = "岗" * (ui.MAX_TEXT_LENGTHS["岗位 JD"] + 1)
    at.session_state["ui_resume_widget"] = "虚构简历正文（脱敏样例）"
    at.run()
    at = _click(at, "解析并进入诊断优化 →")
    err = at.session_state["ui_last_error"]
    assert err is not None
    assert err["error_code"] == ErrorCode.INPUT_INVALID.value
    assert "过长" in err["message"] and "上限" in err["message"]
    assert at.session_state["ui_stage"] == "input"


def _load_scenario(at: AppTest, scenario: str) -> AppTest:
    """通过界面单选控件选择样例，再点击一键载入使场景生效。"""

    radio = next(r for r in at.radio if r.label == "载入虚构脱敏样例")
    radio.set_value(scenario)
    at.run()
    assert at.session_state["ui_scenario_widget"] == scenario
    assert at.session_state["ui_scenario"] == "backend_demo", "仅切换单选不得提前改写当前场景"
    at = _click(at, "一键载入样例并预览")
    assert at.session_state["ui_scenario"] == scenario
    return at


def _enter_interview(
    at: AppTest, feedback_mode: str, *, scenario: str = "backend_demo", count: int = 5
) -> AppTest:
    at = _load_scenario(at, scenario)
    at = _click(at, "解析并进入诊断优化 →")
    assert at.session_state["ui_stage"] == "diagnosis"
    at = _click(at, "确认并设置模拟面试 →")
    assert at.session_state["ui_stage"] == "setup"
    at.session_state["ui_feedback_mode_widget"] = feedback_mode
    at.session_state["ui_question_count_widget"] = count
    at.run()
    assert at.session_state["ui_feedback_mode"] == feedback_mode
    assert at.session_state["ui_question_count"] == count
    return _click(at, "开始样例模拟面试 →")


def _answer_current(at: AppTest, text: str) -> AppTest:
    answer = next(t for t in at.text_area if t.label == "你的回答")
    answer.set_value(text)
    at.run()
    return _click(at, "提交回答")


def test_scenario_switch_to_data_demo_actually_switches() -> None:
    """复审 1：选择「数据分析实习生」后必须真实切换 JD/简历/诊断场景。"""

    at = _load_scenario(_app(), "data_demo")
    assert at.session_state["ui_scenario"] == "data_demo"
    assert "看板" in at.session_state["ui_jd_text"] or "数据" in at.session_state["ui_jd_text"]
    assert "周同学" in at.session_state["ui_resume_analysis"]["resume_summary"]
    assert "林同学" not in at.session_state["ui_resume_analysis"]["resume_summary"]
    at = _click(at, "解析并进入诊断优化 →")
    assert "周同学" in _text(at)


def test_followup_button_enables_and_inserts_question() -> None:
    """复审 2：「继续追问」应可用，并把追问插入当前题目之后。"""

    at = _enter_interview(_app(), "immediate")
    before_questions = len(at.session_state["ui_interview_state"]["questions"])
    btn = next(b for b in at.button if b.label == "继续追问")
    assert btn.disabled is True, "未作答前追问不可用"

    at = _answer_current(at, "我负责借阅接口与库存状态检查（虚构样例作答）。")
    btn = next(b for b in at.button if b.label == "继续追问")
    assert btn.disabled is False, "作答后应允许追问"
    assert len(at.session_state["ui_pending_followups"]) == 1

    at = _click(at, "继续追问")
    state = at.session_state["ui_interview_state"]
    assert len(state["questions"]) == before_questions + 1
    followup = state["questions"][state["current_index"]]
    assert followup["kind"] == "follow_up"
    assert followup["parent_question_id"] == "q1"
    assert "库存状态检查" in followup["text"]

    at = _answer_current(at, "在事务内先查库存再更新（虚构样例作答）。")
    assert len(at.session_state["ui_question_feedbacks"]) == len(state["answers"]) == 2
    assert "追问（关联主问题" in _text(at) or state["questions"][state["current_index"] - 1]["kind"] == "follow_up"


def test_question_count_answers_and_feedbacks_consistent_for_8() -> None:
    """复审 3：选 8 题则实际提供 8 题；每题作答恰好一条反馈，未评分明确显示。"""

    at = _enter_interview(_app(), "immediate", scenario="data_demo", count=8)
    state = at.session_state["ui_interview_state"]
    assert state["question_count"] == 8
    assert len(state["questions"]) == 8
    assert [q["question_id"] for q in state["questions"]] == [f"q{i}" for i in range(1, 9)]

    for i in range(8):
        at = _answer_current(at, f"第 {i + 1} 题的虚构脱敏作答，用于验证题量与反馈一致性。")
        state = at.session_state["ui_interview_state"]
        assert len(state["answers"]) == i + 1
        assert len(at.session_state["ui_question_feedbacks"]) == i + 1

    assert all(fb["score"] is None for fb in at.session_state["ui_question_feedbacks"])
    assert "答 8/8" in _text(at)
    assert "`q8` · 得分 未评分" in _text(at)
    at = _click(at, "生成综合报告 →")
    assert at.session_state["ui_stage"] == "report"
    report = at.session_state["ui_evaluation_report"]
    assert report["total_score"] is None
    assert report["evidence_refs"] == []
    assert "8 / 8" in "；".join(report["insufficient_info"])


def test_irrelevant_and_zero_answer_never_get_preset_score_or_evidence() -> None:
    """复审 4：无关回答不给高分与虚构证据；零作答不生成正式评分报告。"""

    at = _enter_interview(_app(), "immediate")
    at = _answer_current(at, "我不了解这个项目")
    fb = at.session_state["ui_question_feedbacks"][0]
    assert fb["score"] is None
    assert fb["evidence"] == []
    assert "`q1` · 得分 未评分" in _text(at)
    assert "未评分" in _text(at)
    assert "借阅和归还接口" not in fb["comment"]
    assert "库存状态检查" not in fb["comment"]

    zero = _enter_interview(_app(), "deferred")
    zero = _click(zero, "结束本场面试")
    assert zero.session_state["ui_stage"] == "report"
    report = zero.session_state["ui_evaluation_report"]
    assert report["total_score"] is None
    assert report["strengths"] == [] and report["evidence_refs"] == []
    assert "未作答任何问题" in _text(zero)


def test_history_switch_does_not_leak_cross_scenario_feedback(tmp_path: Path) -> None:
    """复审 5：重启后切换 data_demo 历史记录，不得串入后端样例反馈。"""

    at = _enter_interview(_app(), "immediate", scenario="data_demo", count=3)
    record_id = at.session_state["ui_record_id"]
    assert at.session_state["ui_interview_state"]["scenario"] == "data_demo"

    # 模拟重启：全新 AppTest 实例共享同一临时 sessions 目录
    restarted = _app()
    assert restarted.session_state["ui_scenario"] == "backend_demo"
    restarted = _click(restarted, "⑥ 历史记录")
    restarted.session_state["history_selectbox"] = record_id
    restarted.run()
    restarted = _click(restarted, "打开所选记录")
    assert restarted.session_state["ui_scenario"] == "data_demo"
    assert "指标口径" in restarted.session_state["ui_interview_state"]["questions"][0]["text"]

    restarted = _answer_current(restarted, "先定义已完成订单口径，再用同源数据核对总数。")
    fb = restarted.session_state["ui_question_feedbacks"][0]
    text = _text(restarted)
    assert fb["score"] is None and fb["evidence"] == []
    assert "库存状态检查" not in text
    assert "个人职责和具体难点" not in text
    assert "借阅和归还接口" not in text


def test_input_change_invalidates_diagnosis() -> None:
    """复审 6：修改 JD 或简历后，旧诊断必须失效并给出明确提示。"""

    at = _load_scenario(_app(), "backend_demo")
    at = _click(at, "解析并进入诊断优化 →")
    assert "林同学" in _text(at)
    at.session_state["ui_resume_widget"] = "校园二手交易小程序……（用户新输入的虚构简历）"
    at.run()
    assert at.session_state["ui_resume_analysis"] is None
    assert "旧诊断结果已失效" in _text(at)
    assert "林同学" not in _text(at)

    at = _click(at, "① 材料输入")
    at = _click(at, "解析并进入诊断优化 →")
    assert "输入已变更" in at.session_state["ui_last_error"]["message"]


def test_deferred_mode_hides_feedback_until_finish() -> None:
    at = _enter_interview(_app(), "deferred")
    assert at.session_state["ui_stage"] == "interview"
    at = _answer_current(at, "这是虚构样例的作答内容，用于验证统一反馈门控。")

    assert "作答过程不展示逐题分数与点评" in _text(at)
    assert "逐题反馈（F7）" not in _text(at)
    assert "得分" not in _text(at)
    assert len(at.session_state["ui_question_feedbacks"]) == 1

    at = _click(at, "结束本场面试")
    assert at.session_state["ui_stage"] == "report"
    assert any(e.label == "展开全部逐题反馈（F7）" for e in at.expander)


def test_immediate_mode_shows_feedback_after_answer() -> None:
    at = _enter_interview(_app(), "immediate")
    at = _answer_current(at, "这是虚构样例的作答内容，用于验证即时反馈展示。")
    assert "逐题反馈（F7）" in _text(at)
    assert "得分 未评分" in _text(at)
    assert "已记录本次作答" in _text(at)
    assert at.session_state["ui_question_feedbacks"][0]["question_id"] == "q1"


def test_history_switch_and_sample_readonly() -> None:
    at = _app()
    at = _click(at, "样例：s_demo_completed")
    assert at.session_state["ui_readonly_sample"] is True
    assert at.session_state["ui_stage"] == "report"
    assert "样例只读回看" in _text(at)

    at = _click(at, "⑥ 历史记录")
    assert at.session_state["ui_stage"] == "history"
    assert "本地历史记录（F8）" in _text(at)


def test_score_text_never_uses_zero_for_missing() -> None:
    for value in (None, "", "待确认", float("nan")):
        rendered = ui._score_text(value)
        assert rendered in ("未评分", "暂无"), rendered
        assert "0" not in rendered


def test_drill_placeholders_follow_contract() -> None:
    fb = QuestionFeedback.model_validate(ui.build_drill_feedback("q1", "我不了解这个项目"))
    assert fb.score is None and fb.evidence == []
    report = EvaluationReport.model_validate(ui.build_drill_report(0, 5))
    assert report.total_score is None and report.evidence_refs == []


def test_length_error_pure_function() -> None:
    assert ui.length_error("岗位 JD", "正常文本") is None
    err = ui.length_error("回答", "答" * (ui.MAX_TEXT_LENGTHS["回答"] + 1))
    assert err is not None
    assert err["error_code"] == ErrorCode.INPUT_INVALID.value
    assert "上限" in err["message"]


def test_error_hints_cover_all_error_codes() -> None:
    for code in ErrorCode:
        assert code.value in ui.ERROR_HINTS and ui.ERROR_HINTS[code.value].strip()


def test_sample_drills_cover_3_to_8_questions_and_no_preset_scores() -> None:
    expected_ids = set(range(3, 9))
    for scenario, drill in ui.SAMPLE_DRILLS.items():
        questions = drill["questions"]
        assert len(questions) >= max(expected_ids), (scenario, len(questions))
        assert {q["question_id"] for q in questions} >= {f"q{i}" for i in expected_ids}
        for q in questions:
            QuestionItem.model_validate(q)
        assert "feedbacks" not in drill and "report" not in drill
    for scenario, analysis in ui.SAMPLE_RESUME_ANALYSIS.items():
        ResumeAnalysis.model_validate(analysis)
    for record_id in ("s_demo_in_progress", "s_demo_completed"):
        SessionRecord.model_validate(ui._load_sample_snapshot(record_id))


def test_progress_denominator_consistent_after_followup() -> None:
    """新增阻断 1：追问后报告与历史进度分母按实际总题数统一，不出现 4/3。"""

    at = _enter_interview(_app(), "immediate", scenario="backend_demo", count=3)
    assert [q["question_id"] for q in at.session_state["ui_interview_state"]["questions"]] == [
        "q1", "q2", "q3"
    ]
    at = _answer_current(at, "我负责借阅接口与库存状态检查（虚构样例作答）。")
    at = _click(at, "继续追问")
    at = _answer_current(at, "在事务内先查库存再更新（虚构样例作答）。")
    at = _answer_current(at, "第二题的虚构样例作答。")
    at = _answer_current(at, "第三题的虚构样例作答。")

    state = at.session_state["ui_interview_state"]
    counts = ui.progress_counts(state)
    assert counts == {"main": 3, "followups": 1, "total": 4, "answered": 4}
    assert "答 4/4" in _text(at)
    assert "主问题 3 题，已追加追问 1 题，实际总题数 4 题" in _text(at)

    at = _click(at, "生成综合报告 →")
    report = at.session_state["ui_evaluation_report"]
    joined = "；".join(report["insufficient_info"])
    assert "4 / 4" in joined and "主问题 3 题，追问 1 题" in joined
    assert "4 / 3" not in joined

    at = _click(at, "⑥ 历史记录")
    frame = at.dataframe[0].value
    rows = frame.to_dict("records") if hasattr(frame, "to_dict") else frame
    progress_cell = str(rows[0]["进度"])
    assert progress_cell.startswith("4/4") and "主 3+追问 1" in progress_cell
    assert "4/3" not in progress_cell


def test_pending_followups_survive_restart_and_history_switch() -> None:
    """新增阻断 2：待追问随会话落盘，重启并从历史打开后仍可继续追问。"""

    at = _enter_interview(_app(), "immediate", scenario="backend_demo", count=3)
    record_id = at.session_state["ui_record_id"]
    at = _answer_current(at, "我负责借阅接口与库存状态检查（虚构样例作答）。")
    assert len(at.session_state["ui_pending_followups"]) == 1
    assert at.session_state["ui_interview_state"]["pending_followups"]

    restarted = _app()
    restarted = _click(restarted, "⑥ 历史记录")
    restarted.session_state["history_selectbox"] = record_id
    restarted.run()
    restarted = _click(restarted, "打开所选记录")
    assert restarted.session_state["ui_stage"] == "interview"
    assert len(restarted.session_state["ui_pending_followups"]) == 1
    assert "待追问" in _text(restarted)
    btn = next(b for b in restarted.button if b.label == "继续追问")
    assert btn.disabled is False

    restarted = _click(restarted, "继续追问")
    state = restarted.session_state["ui_interview_state"]
    assert state["questions"][state["current_index"]]["question_id"] == "q1_f1"
    assert state["pending_followups"] == []
    restarted = _answer_current(restarted, "在事务内先查库存再更新（虚构样例作答）。")
    assert len(restarted.session_state["ui_question_feedbacks"]) == 2


def test_radio_only_without_load_does_not_switch_scenario() -> None:
    """新增阻断 3：仅切换单选、未点击载入时不得切换题库与简历，并阻止进入下一步。"""

    at = _load_scenario(_app(), "backend_demo")
    at = _click(at, "解析并进入诊断优化 →")
    assert "林同学" in _text(at)
    at = _click(at, "① 材料输入")

    radio = next(r for r in at.radio if r.label == "载入虚构脱敏样例")
    radio.set_value("data_demo")
    at.run()
    assert at.session_state["ui_scenario_widget"] == "data_demo"
    assert at.session_state["ui_scenario"] == "backend_demo"
    assert "林同学" in at.session_state["ui_resume_analysis"]["resume_summary"]

    at = _click(at, "解析并进入诊断优化 →")
    assert at.session_state["ui_stage"] == "input"
    assert "已切换样例单选项但未点击" in at.session_state["ui_last_error"]["message"]

    at = _click(at, "一键载入样例并预览")
    assert at.session_state["ui_scenario"] == "data_demo"
    assert "周同学" in at.session_state["ui_resume_analysis"]["resume_summary"]
    at = _click(at, "解析并进入诊断优化 →")
    assert at.session_state["ui_stage"] == "diagnosis"
    assert "周同学" in _text(at)
