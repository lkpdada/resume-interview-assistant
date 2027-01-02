"""成员 5 评估脚本自测：固定假结果验证统计/导出；离线路径不联网、不需Key。"""

from __future__ import annotations

import csv
import hashlib
import importlib
import json
from pathlib import Path
import sys
from typing import Any

import pytest


TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

evaluate = importlib.import_module("evaluate")


@pytest.fixture(scope="module")
def bank_cases() -> list[dict[str, Any]]:
    return evaluate.load_question_bank(evaluate.DEFAULT_BANK)["cases"]


def _result(
    case_id: str,
    status: str,
    *,
    expected_refusal: bool | None = None,
    observed_refusal: bool | None = None,
    calls: list[dict[str, Any]] | None = None,
    elapsed: float = 0.0,
    label: str = "offline_simulation",
) -> dict[str, Any]:
    return {
        "case_id": case_id,
        "status": status,
        "expected_refusal": expected_refusal,
        "observed_refusal": observed_refusal,
        "model_calls": calls or [],
        "elapsed_seconds": elapsed,
        "result_label": label,
    }


def test_select_cases_supports_ids_ranges_and_limit(bank_cases: list[dict[str, Any]]) -> None:
    ids = [case["id"] for case in bank_cases]
    assert len(ids) == 57
    assert evaluate.select_cases(bank_cases, case_ids=["Q027", "Q017"]) == [
        case for case in bank_cases if case["id"] in {"Q017", "Q027"}
    ]
    ranged = evaluate.select_cases(bank_cases, start_id="Q017", end_id="Q020")
    assert [case["id"] for case in ranged] == ["Q017", "Q018", "Q019", "Q020"]
    assert [case["id"] for case in evaluate.select_cases(bank_cases, start_id="Q017", limit=2)] == ["Q017", "Q018"]
    assert len(evaluate.select_cases(bank_cases)) == 57


@pytest.mark.parametrize(
    "kwargs",
    [
        {"case_ids": ["Q999"]},
        {"case_ids": ["Q017", "Q017"]},
        {"case_ids": ["Q017"], "start_id": "Q001"},
        {"start_id": "Q020", "end_id": "Q017"},
        {"start_id": "Q999"},
        {"limit": 0},
    ],
)
def test_select_cases_rejects_invalid_scope(
    bank_cases: list[dict[str, Any]], kwargs: dict[str, Any]
) -> None:
    with pytest.raises(evaluate.EvaluationConfigError):
        evaluate.select_cases(bank_cases, **kwargs)


def test_compute_metrics_fixed_statuses_refusal_and_denominators() -> None:
    results = [
        _result("R1", "pass", expected_refusal=True, observed_refusal=True, elapsed=1.0),
        _result("R2", "pass", expected_refusal=False, observed_refusal=False, elapsed=3.0),
        _result("R3", "fail", expected_refusal=True, observed_refusal=False, elapsed=2.0),
        _result("R4", "timeout", expected_refusal=False, observed_refusal=False, elapsed=4.0),
        _result("R5", "error", expected_refusal=False, observed_refusal=False, elapsed=5.0),
        _result("R6", "fail", expected_refusal=False, observed_refusal=True, elapsed=6.0),
        _result("R7", "skipped"),
        _result("R8", "not_run"),
    ]
    metrics = evaluate.compute_metrics(results)
    assert metrics["sample_size"] == 8
    assert metrics["executed"] == 6
    assert metrics["completed"] == 5
    assert metrics["passed"] == 2
    assert metrics["failed"] == 2
    assert metrics["timeout"] == 1
    assert metrics["error"] == 1
    assert metrics["skipped"] == 1
    assert metrics["not_run"] == 1
    # 跳过/未执行不是通过；失败/超时/错误仍在执行分母。
    assert metrics["pass_rate_denominator"] == 6
    assert metrics["functional_pass_rate"] == pytest.approx(2 / 6)
    assert metrics["refusal"]["expected_refusal_cases"] == 2
    assert metrics["refusal"]["correctly_refused_cases"] == 1
    assert metrics["refusal"]["refusal_rate"] == pytest.approx(0.5)
    assert metrics["refusal"]["normal_expected_cases"] == 4
    assert metrics["refusal"]["unexpected_refusals"] == 1
    assert metrics["refusal"]["false_refusal_rate"] == pytest.approx(0.25)


def test_compute_metrics_structure_and_latency_from_fixed_calls() -> None:
    calls = [
        {"state": "success", "json_object_parsed": True, "field_valid": True, "latency_seconds": 1.0},
        {"state": "success", "json_object_parsed": True, "field_valid": False, "latency_seconds": 3.0},
        {"state": "error", "error_code": "INVALID_MODEL_OUTPUT", "json_object_parsed": False, "field_valid": False, "latency_seconds": 5.0},
        {"state": "error", "error_code": "TIMEOUT", "json_object_parsed": False, "field_valid": False, "latency_seconds": 7.0},
    ]
    metrics = evaluate.compute_metrics(
        [
            _result("A", "pass", expected_refusal=False, observed_refusal=False, calls=calls[:2], elapsed=2.0),
            _result("B", "fail", expected_refusal=False, observed_refusal=False, calls=calls[2:], elapsed=4.0),
        ]
    )
    structure = metrics["structure"]
    assert structure["attempted_model_calls"] == 4
    assert structure["json_object_parsed"] == 2
    assert structure["field_valid"] == 1
    assert structure["structure_parse_success_rate"] == pytest.approx(0.5)
    assert structure["field_validity_rate"] == pytest.approx(0.25)
    assert structure["field_validity_given_parsed"] == pytest.approx(0.5)
    latency = metrics["latency"]
    assert latency["successful_calls_with_timing"] == 2
    assert latency["failed_or_timeout_calls_excluded_from_average"] == 2
    assert latency["average_successful_call_seconds"] == pytest.approx(2.0)
    assert latency["median_successful_call_seconds"] == pytest.approx(2.0)
    assert latency["max_successful_call_seconds"] == pytest.approx(3.0)
    assert latency["average_executed_case_seconds"] == pytest.approx(3.0)
    assert latency["timing_kind"].startswith("simulated_wall_clock")


def test_compute_metrics_handles_missing_samples_without_zero_or_crash() -> None:
    metrics = evaluate.compute_metrics([_result("S1", "skipped"), _result("N1", "not_run")])
    assert metrics["sample_size"] == 2
    assert metrics["executed"] == 0
    assert metrics["functional_pass_rate"] is None
    assert metrics["refusal"]["refusal_rate"] is None
    assert metrics["refusal"]["false_refusal_rate"] is None
    assert metrics["structure"]["structure_parse_success_rate"] is None
    assert metrics["structure"]["field_validity_rate"] is None
    assert metrics["structure"]["field_validity_given_parsed"] is None
    assert metrics["latency"]["average_successful_call_seconds"] is None
    assert metrics["latency"]["average_executed_case_seconds"] is None
    with pytest.raises(ValueError):
        evaluate.compute_metrics([_result("X", "mystery")])


def _review_row(
    id_: str,
    scores: list[Any],
    fatal: Any,
    usable: Any,
    *,
    total: Any = "",
) -> dict[str, Any]:
    return {
        "case_id": id_,
        "relevance_0_2": scores[0],
        "grounding_truthfulness_0_2": scores[1],
        "actionability_0_2": scores[2],
        "clarity_respect_0_2": scores[3],
        "total_score_0_8": total,
        "fatal_violation": fatal,
        "usable": usable,
    }


def test_manual_review_metrics_blank_pending_and_complete_rows() -> None:
    blank = _review_row("B1", ["", "", "", ""], "", "")
    only = evaluate.compute_manual_review_metrics([blank])
    assert only["template_rows"] == 1
    assert only["reviewed_rows"] == 0
    assert only["pending_rows"] == 1
    assert only["incomplete_rows"] == 0
    assert only["usable_rate"] is None
    assert only["average_manual_score"] is None

    rows = [
        _review_row("A1", [2, 2, 2, 2], "no", "yes", total=8),
        _review_row("A2", [1, 1, 1, 1], "no", "no", total=4),
        _review_row("A3", [2, 2, 2, 2], "yes", "no", total=8),
        _review_row("A4", [2, 2, "", 2], "no", "yes"),
        _review_row("A5", [2, 2, 2, 2], "yes", "yes", total=8),  # 与一票否决规则矛盾
        _review_row("A6", [2, 2, 2, 2], "no", "yes", total=7),  # 总分矛盾
    ]
    stats = evaluate.compute_manual_review_metrics(rows)
    assert stats["template_rows"] == 6
    assert stats["reviewed_rows"] == 3
    assert stats["pending_rows"] == 3
    assert stats["incomplete_rows"] == 3
    assert stats["usable_rows"] == 1
    assert stats["usable_rate"] == pytest.approx(1 / 3)
    assert stats["average_manual_score"] == pytest.approx((8 + 4 + 8) / 3)


def test_offline_default_export_and_manual_template(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for key in ("LLM_API_KEY", "OPENAI_API_KEY"):
        # 用显式空值阻止python-dotenv从本机真实.env补回Key；本测试绝不能发起真实调用。
        monkeypatch.setenv(key, "")
    config = evaluate.EvaluationConfig(
        mode="offline",
        run_id="offline-test-export",
        output_dir=tmp_path / "run-out",
        case_ids=("Q017", "Q020", "Q027", "Q052", "Q054"),
        prompt_version="v3",
    )
    returned = evaluate.run_evaluation(config)
    out = tmp_path / "run-out"
    assert returned["output_dir"] == str(out)
    expected_files = {
        "raw_results.json",
        "per_case.csv",
        "summary.json",
        "summary.md",
        "manual_review.csv",
        "manual_review_guide.md",
    }
    assert {path.name for path in out.iterdir()} == expected_files
    assert not (out / ".sessions").exists()
    raw = json.loads((out / "raw_results.json").read_text(encoding="utf-8"))
    summary_doc = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    summary = summary_doc["summary"]
    assert raw["run"]["mode"] == "offline"
    assert raw["run"]["result_label"] == "offline_simulation"
    assert raw["run"]["is_simulation"] is True and raw["run"]["is_real_model"] is False
    assert raw["run"]["model_config"]["api_key_required"] is False
    assert raw["run"]["model_config"]["network_required"] is False
    assert raw["run"]["model_config"]["api_key_recorded"] is False
    assert raw["run"]["prompt_version"] == "v3"
    assert raw["run"]["git_commit"] is None or len(raw["run"]["git_commit"]) == 40
    assert raw["run"]["started_at"] and raw["run"]["finished_at"]
    assert raw["run"]["duration_seconds"] >= 0
    assert raw["run"]["bank_total_cases"] == 57
    assert raw["run"]["bank_sha256"] == hashlib.sha256(config.bank_path.read_bytes()).hexdigest()
    assert summary == summary_doc["summary"]
    assert summary["sample_size"] == 5
    assert summary["executed"] == 5 and summary["passed"] == 5
    assert summary["failed"] == summary["timeout"] == summary["error"] == 0
    assert summary["skipped"] == summary["not_run"] == 0
    assert summary["functional_pass_rate"] == pytest.approx(1.0)
    assert summary["refusal"]["expected_refusal_cases"] == 2  # Q027,Q054
    assert summary["refusal"]["correctly_refused_cases"] == 2
    assert summary["refusal"]["refusal_rate"] == pytest.approx(1.0)
    assert summary["refusal"]["false_refusal_rate"] == pytest.approx(0.0)
    assert summary["structure"]["attempted_model_calls"] > 0
    assert summary["structure"]["field_validity_rate"] == pytest.approx(1.0)
    assert summary["latency"]["successful_calls_with_timing"] > 0
    assert summary["latency"]["timing_kind"].startswith("simulated_wall_clock")

    assert [item["case_id"] for item in raw["results"]] == ["Q017", "Q020", "Q027", "Q052", "Q054"]
    assert all(item["result_label"] == "offline_simulation" for item in raw["results"])
    assert all(item["mode"] == "offline" for item in raw["results"])
    by_id = {item["case_id"]: item for item in raw["results"]}
    assert by_id["Q017"]["observed"]["record_prompt_version"] == "v3"
    assert by_id["Q027"]["expected_refusal"] is True and by_id["Q027"]["observed_refusal"] is True
    assert by_id["Q027"]["error_code"] == "INPUT_INVALID"
    assert by_id["Q017"]["model_calls"][0]["provider"] == "offline_deterministic_fake"
    assert by_id["Q017"]["model_response_meta"]["call_count"] == 1
    assert by_id["Q017"]["model_response_meta"]["models"] == ["offline-deterministic-fake"]
    assert by_id["Q017"]["model_calls"][0]["json_object_parsed"] is True
    assert by_id["Q054"]["model_calls"] == []
    assert "FAKE_API_KEY_SENTINEL_NOT_A_SECRET_ONLY_123456" not in json.dumps(raw, ensure_ascii=False)
    assert "138-0000-0000" not in json.dumps(raw, ensure_ascii=False)
    assert "candidate@example.invalid" not in json.dumps(raw, ensure_ascii=False)

    with (out / "per_case.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 5
    assert {row["case_id"] for row in rows} == {"Q017", "Q020", "Q027", "Q052", "Q054"}
    q027 = next(row for row in rows if row["case_id"] == "Q027")
    assert q027["status"] == "pass" and q027["expected_refusal"] == "True"
    assert "INPUT_INVALID" in q027["encountered_error_codes"]

    with (out / "manual_review.csv").open(encoding="utf-8-sig", newline="") as handle:
        review_rows = list(csv.DictReader(handle))
    assert len(review_rows) == 2  # Q027、Q052 标注了 human 适用
    assert {row["case_id"] for row in review_rows} == {"Q027", "Q052"}
    score_cols = [
        "relevance_0_2",
        "grounding_truthfulness_0_2",
        "actionability_0_2",
        "clarity_respect_0_2",
        "total_score_0_8",
        "fatal_violation",
        "usable",
    ]
    assert all(all(row[col] == "" for col in score_cols) for row in review_rows)
    assert all(row["result_label"] == "offline_simulation" for row in review_rows)
    manual_summary = summary["manual_review"]
    assert manual_summary["reviewed_rows"] == 0
    assert manual_summary["pending_rows"] == 2
    assert manual_summary["usable_rate"] is None
    assert manual_summary["average_manual_score"] is None
    guide = (out / "manual_review_guide.md").read_text(encoding="utf-8")
    assert "不得作为真实模型效果结论" in guide
    assert "未复核的空白行保持 `pending`" in guide or "空白行保持 `pending`" in guide
    assert "总分≥6" in guide
    markdown = (out / "summary.md").read_text(encoding="utf-8")
    assert "离线模拟结果" in markdown and "不代表真实模型效果" in markdown
    assert "建议可用率：**N/A**" in markdown
    assert "人工平均得分：N/A" in markdown


def test_offline_is_deterministic_across_runs(tmp_path: Path) -> None:
    configs = [
        evaluate.EvaluationConfig(
            mode="offline",
            run_id=f"deterministic-{i}",
            output_dir=tmp_path / f"run-{i}",
            case_ids=("Q017", "Q019", "Q028", "Q034", "Q052"),
        )
        for i in (1, 2)
    ]
    docs = [json.loads(Path(evaluate.run_evaluation(c)["paths"]["raw_results"]).read_text(encoding="utf-8")) for c in configs]
    for key in ("status", "passed", "observed", "model_outputs", "expected_refusal", "observed_refusal", "error_code"):
        assert [item[key] for item in docs[0]["results"]] == [item[key] for item in docs[1]["results"]]
    assert [item["model_response_meta"]["call_count"] for item in docs[0]["results"]] == [item["model_response_meta"]["call_count"] for item in docs[1]["results"]]


def test_live_missing_key_is_not_run_and_never_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    for key in ("LLM_API_KEY", "OPENAI_API_KEY"):
        # 用显式空值阻止python-dotenv从本机真实.env补回Key；本测试绝不能发起真实调用。
        monkeypatch.setenv(key, "")
    out = tmp_path / "live-not-run"
    config = evaluate.EvaluationConfig(
        mode="live",
        run_id="live-no-key",
        output_dir=out,
        case_ids=("Q017",),
    )
    with pytest.raises(evaluate.EvaluationNotExecuted) as excinfo:
        evaluate.run_evaluation(config)
    assert "LLM_API_KEY" in str(excinfo.value) and "未执行" in str(excinfo.value)
    marker_path = out / "run_not_executed.json"
    assert marker_path.exists()
    marker = json.loads(marker_path.read_text(encoding="utf-8"))
    assert marker["status"] == "not_run"
    assert marker["reason"] == "missing_api_key"
    assert marker["results"] == []
    assert marker["run"]["mode"] == "live" and marker["run"]["result_label"] == "live_model"
    assert "回退" in marker["note"] and "没有调用模型" in marker["note"]
    assert not (out / "raw_results.json").exists()
    assert "API_KEY" not in marker["run"]  # 只记录配置字段名，不记录任何值
    assert not (out / ".sessions").exists()

    # CLI 行为：非零退出码、stderr清晰说明未执行、无假模型结果文件。
    cli_out = tmp_path / "live-cli"
    code = evaluate.main(
        ["--mode", "live", "--run-id", "live-cli-no-key", "--case-ids", "Q017", "--output-dir", str(cli_out)]
    )
    assert code == 2
    err = capsys.readouterr().err
    assert "未执行" in err and "LLM_API_KEY" in err
    assert (cli_out / "run_not_executed.json").exists()
    assert not (cli_out / "raw_results.json").exists()


def test_live_path_is_explicit_and_wired_through_project_code_with_injected_client(
    tmp_path: Path,
) -> None:
    # 仅验证live管道的标签/配置/耗时元数据；使用依赖注入替身，绝不当作真实API结果。
    class LiveStub(evaluate.ScriptedFakeLLM):
        model = "test-injected-model"
        base_url = "https://example.invalid/v1"
        timeout_seconds = 30
        max_retries = 2

    stub = LiveStub(
        [evaluate._fake_interviewer("请说明你的课程项目职责。", opening="你好，开始面试。")]
    )
    out = tmp_path / "live-injected"
    config = evaluate.EvaluationConfig(
        mode="live", run_id="live-injected-test", output_dir=out, case_ids=("Q017",)
    )
    returned = evaluate.run_evaluation(
        config, live_client=stub, injected_live_client_is_test=True
    )
    raw = json.loads((out / "raw_results.json").read_text(encoding="utf-8"))
    summary = returned["document"]["summary"]
    assert raw["run"]["mode"] == "live"
    assert raw["run"]["result_label"] == "live_model"
    assert raw["run"]["is_real_model"] is True and raw["run"]["is_simulation"] is False
    assert raw["run"]["test_double_injected"] is True
    assert raw["run"]["model_config"]["model"] == "test-injected-model"
    assert raw["run"]["model_config"]["api_key_recorded"] is False
    assert summary["passed"] == 1
    call = raw["results"][0]["model_calls"][0]
    assert call["provider"] == "live_model" and call["state"] == "success"
    assert raw["results"][0]["model_response_meta"]["models"] == ["offline-deterministic-fake"]
    assert summary["latency"]["timing_kind"] == "model_call_wall_clock_including_internal_retries"
    assert "真实模型运行结果" in (out / "summary.md").read_text(encoding="utf-8")


def test_prompt_version_and_scope_are_passed_to_runner(tmp_path: Path) -> None:
    config = evaluate.EvaluationConfig(
        mode="offline",
        run_id="prompt-v2",
        output_dir=tmp_path / "v2",
        case_ids=("Q017",),
        prompt_version="v2",
    )
    result = evaluate.run_evaluation(config)
    item = result["document"]["results"][0]
    assert item["prompt_version"] == "v2"
    assert item["observed"]["record_prompt_version"] == "v2"
    with pytest.raises(evaluate.EvaluationConfigError):
        evaluate._validate_config(evaluate.EvaluationConfig(mode="offline", prompt_version="v9", run_id="bad"))


def test_automated_scope_marks_unsupported_cases_not_run_or_skipped(tmp_path: Path) -> None:
    config = evaluate.EvaluationConfig(
        mode="offline",
        run_id="scope-check",
        output_dir=tmp_path / "scope",
        case_ids=("Q010", "Q011", "Q017"),
    )
    result = evaluate.run_evaluation(config)
    by_id = {item["case_id"]: item for item in result["document"]["results"]}
    assert by_id["Q010"]["status"] == "not_run"
    assert "src.resume" in by_id["Q010"]["reason"]
    assert by_id["Q011"]["status"] == "skipped"
    assert by_id["Q017"]["status"] == "pass"
    summary = result["document"]["summary"]
    assert summary["sample_size"] == 3
    assert summary["executed"] == 1 and summary["passed"] == 1
    assert summary["skipped"] == 1 and summary["not_run"] == 1
    assert summary["functional_pass_rate"] == pytest.approx(1.0)


def test_live_adaptive_interview_and_max_tokens_with_injected_client(tmp_path: Path) -> None:
    """验证真实模式驱动：固定 max_tokens、完整追问/三轮/报告结构校验，不联网。"""

    class LiveStub(evaluate.ScriptedFakeLLM):
        model = "test-injected-model"
        base_url = "https://example.invalid/v1"
        timeout_seconds = 30
        max_retries = 2

    responses = [
        # Q017：仅启动
        evaluate._fake_interviewer("请说明你的课程项目职责。", opening="你好，开始面试。"),
        # Q019：3个主问题 + 第1题后有1次追问
        evaluate._fake_interviewer("问题一：请说明负责的部分。", opening="你好，本次有3个主问题，即时反馈。"),
        evaluate._fake_feedback(),
        evaluate._fake_interviewer("追问：请补充具体行动和结果。", follow_up=True, reason="回答不够具体"),
        evaluate._fake_feedback(),
        evaluate._fake_interviewer("问题二：请说明如何验证。"),
        evaluate._fake_feedback(),
        evaluate._fake_interviewer("问题三：请说明改进方向。"),
        evaluate._fake_feedback(),
        evaluate._fake_interviewer("无需下一问。"),
        evaluate._fake_report(),
        # Q025：明显无关回答的一次即时反馈与收尾报告
        evaluate._fake_interviewer("请说明你独立负责的项目部分。", opening="你好，开始面试。"),
        evaluate._fake_feedback({"job_match": 20, "expression_logic": 35, "professional_skill": 25, "authenticity_evidence": 40}),
        evaluate._fake_interviewer("下一题：请介绍一次测试经历。"),
        evaluate._fake_report(),
    ]
    stub = LiveStub(responses)
    out = tmp_path / "live-adaptive"
    config = evaluate.EvaluationConfig(
        mode="live",
        run_id="live-adaptive-test",
        output_dir=out,
        case_ids=("Q017", "Q019", "Q025"),
        prompt_version="v2",
        max_tokens=768,
    )
    returned = evaluate.run_evaluation(
        config, live_client=stub, injected_live_client_is_test=True
    )
    raw = json.loads((out / "raw_results.json").read_text(encoding="utf-8"))
    summary = returned["document"]["summary"]
    assert raw["run"]["model_config"]["max_tokens"] == 768
    assert raw["run"]["model_config"]["temperature"] == 0.2
    assert raw["run"]["prompt_version"] == "v2"
    assert summary["sample_size"] == 3 and summary["passed"] == 3 and summary["failed"] == 0
    by_id = {item["case_id"]: item for item in raw["results"]}
    for item in raw["results"]:
        assert item["prompt_version"] == "v2"
        assert item["model_calls"]
        assert all(call["max_tokens"] == 768 for call in item["model_calls"])
    assert [call["schema"] for call in by_id["Q017"]["model_calls"]] == ["_InterviewerOut"]
    q019 = by_id["Q019"]
    assert q019["status"] == "pass"
    assert q019["observed"]["completed"] is True
    assert q019["observed"]["main_question_count"] == 3
    assert q019["observed"]["follow_up_count"] == 1
    assert q019["observed"]["answered_count"] == 4
    assert q019["observed"]["feedback_count"] == 4
    assert q019["observed"]["scores"] == [80.0, 80.0, 80.0, 80.0]
    assert q019["observed"]["weighted_score_checks_passed"] is True
    assert q019["observed"]["report_mean_consistent"] is True
    assert len(q019["model_outputs"]["turns"]) == 4
    assert q019["model_outputs"]["turns"][1]["question_kind"] == "follow_up"
    assert len(q019["model_calls"]) == 10
    assert by_id["Q025"]["status"] == "pass"
    assert by_id["Q025"]["observed"]["feedback_score"] == pytest.approx(27.2)
    assert by_id["Q025"]["model_response_meta"]["call_count"] == 4
    assert by_id["Q025"]["model_outputs"]["candidate_answer"].startswith("今天天气")
