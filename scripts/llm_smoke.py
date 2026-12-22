"""LLMClient 最小冒烟脚本：先离线自检，再按需用本地 .env 做一次真实调用。

运行（在项目根目录）：
    python scripts/llm_smoke.py --offline
    python scripts/llm_smoke.py --live

--live 会实际消耗少量模型额度，必须先配置本地 .env；脚本不会打印密钥。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.llm_client import LLMClient  # noqa: E402


def run_offline() -> int:
    """用假 SDK 验证请求组装、成功后信封解析，不联网、不读取真实 Key。"""

    class _OfflineCompletions:
        def __init__(self) -> None:
            self.called = False

        def create(self, **kwargs):
            self.called = True
            assert kwargs["model"] == "deepseek-chat"
            assert kwargs["messages"][0]["role"] == "system"
            usage = SimpleNamespace(
                model_dump=lambda **_: {"prompt_tokens": 10, "total_tokens": 24}
            )
            return SimpleNamespace(
                model="deepseek-chat",
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="离线自检成功：这是模拟模型返回。"),
                        finish_reason="stop",
                    )
                ],
                usage=usage,
            )

    completions = _OfflineCompletions()
    stub = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    client = LLMClient(
        env={"LLM_API_KEY": "offline-dummy-not-a-secret"},
        sdk_client=stub,
        sleep_fn=lambda _: None,
    )
    result = client.chat(
        [
            {"role": "system", "content": "你是模拟面试官的离线测试替身，只回复一句确认。"},
            {"role": "user", "content": "请确认离线链路可用。"},
        ],
        temperature=0.2,
        max_tokens=64,
    )
    assert completions.called
    if result["state"] != "success":
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    print("[离线自检] 返回状态：成功（state=success；未联网、未调用真实接口）")
    print("模型替身回复：", result["data"]["content"])
    print("用量统计（usage）：", result["data"]["usage"])
    return 0


def run_live() -> int:
    """使用 .env / 环境变量中的真实配置请求一次，只打印统一信封。"""

    client = LLMClient()
    result = client.chat(
        [
            {"role": "system", "content": "你是简洁的测试助手，用不超过30个汉字回答。"},
            {"role": "user", "content": "请回复：LLM 连通性测试通过。"},
        ],
        temperature=0.2,
        max_tokens=64,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["state"] == "success" else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="LLMClient 离线/真实调用最小示例")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--offline", action="store_true", help="假 SDK，不联网")
    group.add_argument("--live", action="store_true", help="用本地配置真实调用一次")
    options = parser.parse_args()
    return run_offline() if options.offline else run_live()


if __name__ == "__main__":
    raise SystemExit(main())
