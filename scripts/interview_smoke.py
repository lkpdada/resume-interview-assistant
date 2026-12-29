"""面试引擎冒烟脚本（成员 2）：离线假模型，或按需真实调用。

运行（在项目根目录）：
    python scripts/interview_smoke.py --offline
    python scripts/interview_smoke.py --live

--live 会实际消耗少量模型额度，必须先配置本地 .env；脚本只打印会话摘要与
统一信封的错误信息，不打印密钥。两种模式都使用临时目录保存会话，不污染
data/sessions/。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.contracts import ok  # noqa: E402
from src.interview import (  # noqa: E402
    finish_interview,
    start_interview,
    submit_answer,
)

JOB = "Python 后端开发实习生（虚构岗位）：要求熟悉 Python 与 SQL，能说明项目中的个人职责。"
RESUME = (
    "【虚构脱敏简历】林同学，某高校大三。课程项目：图书管理后端（虚构）。"
    "独立完成借阅接口与 SQLite 表结构设计，用课程脚本做过接口测试。"
    "未提供真实公司、学校或联系方式。"
)
ANSWERS = [
    "我独立写了借阅和归还接口，用 SQLite 建了图书表和借阅记录表。",
    "借书时我先查询库存状态，状态允许才写入借阅记录；没有做并发测试。",
    "我用课程提供的脚本测了正常借书、还书和库存不足三种情况，没有性能数据。",
    "我负责接口实现和表结构设计，测试脚本由课程提供，我按用例执行并记录结果。",
]


def _fake_client() -> Any:
    """按 schema 名称返回预设 JSON，模拟一场 3 道主问题、无追问的面试。"""

    class _FakeClient:
        def __init__(self) -> None:
            self.next_question_calls = 0
            self.calls = 0

        def chat_json(
            self,
            messages: list[dict[str, str]],
            *,
            schema: Any = None,
            temperature: float = 0.2,
            max_tokens: int | None = None,
        ) -> dict[str, Any]:
            self.calls += 1
            name = getattr(schema, "__name__", "")
            if name == "_FeedbackOut":
                return ok(
                    {
                        "content": {
                            "comment": "能说明具体行动，结果证据偏少。",
                            "dimension_scores": {
                                "job_match": 80,
                                "expression_logic": 78,
                                "professional_skill": 72,
                                "authenticity_evidence": 68,
                            },
                            "rubric_reasons": [
                                "回答与后端岗位相关",
                                "提到具体实现行动",
                                "没有可核实的测试数据",
                            ],
                            "evidence": ["用 SQLite 建了图书表和借阅记录表"],
                            "suggested_answer": "补充实际测试范围与观察结果，不编造数据。",
                            "confidence": "medium",
                        }
                    }
                )
            if name == "_ReportOut":
                return ok(
                    {
                        "content": {
                            "summary": "整体能说明个人职责，结果证据仍需补充（离线模拟）。",
                            "strengths": ["能区分个人职责与团队工作"],
                            "gaps": ["缺少并发场景和验证结果"],
                            "actionable_advice": [
                                "准备一条“行动—结果—验证”的证据链",
                                "补强并发借阅的原子性说明",
                            ],
                            "insufficient_info": ["未提供真实上线情况"],
                        }
                    }
                )
            if self.next_question_calls == 0:
                self.next_question_calls += 1
                return ok(
                    {
                        "content": {
                            "opening": "你好，本次面试有 3 个主问题，按即时反馈进行。",
                            "should_follow_up": False,
                            "reason": "",
                            "question": "你在图书管理项目里独立负责哪一部分？",
                            "focus_dimension": "岗位匹配",
                        }
                    }
                )
            self.next_question_calls += 1
            if self.next_question_calls == 2:
                question = "借阅接口如何避免同一本书被重复借出？"
            elif self.next_question_calls == 3:
                question = "你如何验证接口实现的正确性？"
            else:
                question = "（主问题已问完，不应展示）"
            return ok(
                {
                    "content": {
                        "opening": "",
                        "should_follow_up": False,
                        "reason": "",
                        "question": question,
                        "focus_dimension": "专业能力",
                    }
                }
            )

    return _FakeClient()


def _run(client: Any, label: str) -> int:
    with tempfile.TemporaryDirectory(prefix="interview_smoke_") as temp_dir:
        started = start_interview(
            JOB,
            RESUME,
            question_count=3,
            feedback_mode="immediate",
            client=client,
            sessions_dir=temp_dir,
        )
        if started["state"] != "success":
            print(json.dumps(started, ensure_ascii=False, indent=2))
            return 1
        record = started["data"]["record"]
        print(f"[{label}] 开场：{started['data']['opening']}")
        print(f"[{label}] 首问：{started['data']['question']['text']}")

        for index, answer in enumerate(ANSWERS):
            if record["interview_state"]["status"] == "completed":
                break
            result = submit_answer(
                record,
                answer,
                client=client,
                sessions_dir=temp_dir,
            )
            if result["state"] != "success":
                print(json.dumps(result, ensure_ascii=False, indent=2))
                return 1
            record = result["data"]["record"]
            if result["data"]["feedback"] is not None:
                print(
                    f"[{label}] 第 {index + 1} 题即时评分："
                    f"{result['data']['feedback']['score']}"
                )
            next_question = result["data"]["question"]
            if next_question is not None:
                print(f"[{label}] 下一问：{next_question['text']}")

        if record["interview_state"]["status"] != "completed":
            finished = finish_interview(record, client=client, sessions_dir=temp_dir)
            if finished["state"] != "success":
                print(json.dumps(finished, ensure_ascii=False, indent=2))
                return 1
            record = finished["data"]["record"]

        report = record.get("evaluation_report") or {}
        print(
            f"[{label}] 完成：主问题={record['interview_state']['question_count']}，"
            f"实际提问={len(record['interview_state']['questions'])}，"
            f"已回答={len(record['interview_state']['answers'])}，"
            f"逐题反馈={len(record['question_feedbacks'])}，"
            f"总分={report.get('total_score')}"
        )
        print(f"[{label}] 报告摘要：{report.get('summary', '')}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="面试引擎离线/真实调用冒烟")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--offline", action="store_true", help="假模型，不联网")
    group.add_argument("--live", action="store_true", help="用本地 .env 真实调用")
    options = parser.parse_args()

    if options.offline:
        return _run(_fake_client(), "离线自检")
    from src.llm_client import LLMClient

    return _run(LLMClient(), "真实调用")


if __name__ == "__main__":
    raise SystemExit(main())
