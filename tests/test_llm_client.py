"""离线单测：无需真实 API Key，不发起任何网络请求。"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import openai
import pytest
from pydantic import BaseModel, Field

from src.contracts import ErrorCode
from src.llm_client import LLMClient


class _StubCompletions:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class _StubSDK:
    def __init__(self, *outcomes):
        self.completions = _StubCompletions(outcomes)
        self.chat = SimpleNamespace(completions=self.completions)


def _response(content="你好，我是模拟面试官。", finish_reason="stop"):
    usage = SimpleNamespace(model_dump=lambda **kwargs: {"prompt_tokens": 8, "total_tokens": 20})
    return SimpleNamespace(
        model="deepseek-chat",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content), finish_reason=finish_reason
            )
        ],
        usage=usage,
    )


def _request():
    return httpx.Request("POST", "https://api.example.test/chat/completions")


def _client(stub, sleeps=None, **overrides):
    sleeps = sleeps if sleeps is not None else []
    env = {
        "LLM_API_KEY": "sk-test-secret-should-never-appear",
        "LLM_BASE_URL": "https://api.example.test",
        "LLM_MODEL": "deepseek-chat",
    }
    options = dict(env=env, sdk_client=stub, sleep_fn=sleeps.append, backoff_seconds=0.1)
    options.update(overrides)
    return LLMClient(**options), sleeps


def _assert_no_secret(envelope) -> None:
    assert "sk-test-secret-should-never-appear" not in json.dumps(envelope, ensure_ascii=False)
    assert "simulated upstream secret" not in json.dumps(envelope, ensure_ascii=False)


def test_success_has_envelope_and_cleaned_request() -> None:
    stub = _StubSDK(_response())
    client, sleeps = _client(stub)
    result = client.chat(
        [
            {"role": "system", "content": "你是面试官", "private_extra": "drop"},
            {"role": "user", "content": "请提问"},
        ],
        temperature=0.3,
        max_tokens=256,
        response_format={"type": "json_object"},
    )
    assert set(result) == {"state", "data", "error_code", "message"}
    assert result["state"] == "success"
    assert result["error_code"] is None
    assert result["data"]["content"] == "你好，我是模拟面试官。"
    assert result["data"]["finish_reason"] == "stop"
    assert result["data"]["usage"]["total_tokens"] == 20
    assert sleeps == []
    assert len(stub.completions.calls) == 1
    request = stub.completions.calls[0]
    assert request["model"] == "deepseek-chat"
    assert request["messages"] == [
        {"role": "system", "content": "你是面试官"},
        {"role": "user", "content": "请提问"},
    ]
    assert request["temperature"] == 0.3
    assert request["max_tokens"] == 256
    assert request["response_format"] == {"type": "json_object"}
    _assert_no_secret(result)
    assert "sk-test-secret-should-never-appear" not in repr(client)


def test_no_retry_on_auth_or_bad_request() -> None:
    request = _request()
    auth_error = openai.AuthenticationError(
        "simulated upstream secret", response=httpx.Response(401, request=request), body=None
    )
    stub = _StubSDK(auth_error, _response())
    client, sleeps = _client(stub)
    result = client.chat([{"role": "user", "content": "hi"}])
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.CONFIG_ERROR
    assert len(stub.completions.calls) == 1 and sleeps == []
    _assert_no_secret(result)

    bad_request = openai.BadRequestError(
        "simulated upstream secret", response=httpx.Response(400, request=request), body=None
    )
    stub2 = _StubSDK(bad_request, _response())
    client2, sleeps2 = _client(stub2)
    result2 = client2.chat([{"role": "user", "content": "hi"}])
    assert result2["error_code"] == ErrorCode.INPUT_INVALID
    assert len(stub2.completions.calls) == 1 and sleeps2 == []


def test_transient_errors_retry_with_backoff_then_succeed() -> None:
    request = _request()
    timeout = openai.APITimeoutError(request=request)
    rate_limit = openai.RateLimitError(
        "simulated upstream secret",
        response=httpx.Response(429, request=request),
        body=None,
    )
    stub = _StubSDK(timeout, rate_limit, _response("重试后成功"))
    client, sleeps = _client(stub)
    result = client.chat([{"role": "user", "content": "请开始面试"}])
    assert result["state"] == "success"
    assert result["data"]["content"] == "重试后成功"
    assert len(stub.completions.calls) == 3
    assert sleeps == pytest.approx([0.1, 0.2])
    _assert_no_secret(result)


def test_exhausted_retries_stop_at_limit_and_return_safe_error() -> None:
    request = _request()
    errors = [
        openai.RateLimitError(
            "simulated upstream secret",
            response=httpx.Response(429, request=request),
            body=None,
        )
        for _ in range(3)
    ]
    stub = _StubSDK(*errors)
    client, sleeps = _client(stub)
    result = client.chat([{"role": "user", "content": "hi"}])
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.RATE_LIMITED
    assert "限流或额度受限" in result["message"]
    assert len(stub.completions.calls) == 3
    assert sleeps == pytest.approx([0.1, 0.2])
    _assert_no_secret(result)

    stub_conn = _StubSDK(
        openai.APIConnectionError(request=request),
        openai.InternalServerError(
            "simulated upstream secret", response=httpx.Response(500, request=request), body=None
        ),
    )
    client2, sleeps2 = _client(stub_conn, max_retries=1)
    result2 = client2.chat([{"role": "user", "content": "hi"}])
    assert result2["error_code"] == ErrorCode.UPSTREAM_ERROR
    assert len(stub_conn.completions.calls) == 2
    assert sleeps2 == pytest.approx([0.1])
    _assert_no_secret(result2)


def test_unexpected_exception_is_not_leaked_or_retried() -> None:
    stub = _StubSDK(RuntimeError("simulated upstream secret"))
    client, sleeps = _client(stub)
    result = client.chat([{"role": "user", "content": "hi"}])
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.INTERNAL_ERROR
    assert len(stub.completions.calls) == 1 and sleeps == []
    _assert_no_secret(result)


def test_missing_or_bad_config_returns_config_error_without_calling_sdk() -> None:
    stub = _StubSDK(_response())
    missing = LLMClient(env={}, sdk_client=None, sleep_fn=lambda _: None)
    result = missing.chat([{"role": "user", "content": "hi"}])
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.CONFIG_ERROR
    assert len(stub.completions.calls) == 0

    bad_options = LLMClient(
        env={"LLM_API_KEY": "sk-test-secret-should-never-appear"},
        timeout_seconds=0,
        max_retries=-1,
        sdk_client=stub,
    )
    result2 = bad_options.chat([{"role": "user", "content": "hi"}])
    assert result2["error_code"] == ErrorCode.CONFIG_ERROR
    assert len(stub.completions.calls) == 0
    _assert_no_secret(result2)


@pytest.mark.parametrize(
    "messages",
    [
        [],
        "请提问",
        [{"role": "system", "content": "   "}],
        [{"role": "tool", "content": "不允许的角色"}],
        [{"role": "user", "content": None}],
        ["not-a-mapping"],
    ],
)
def test_invalid_messages_return_input_invalid_without_network(messages) -> None:
    stub = _StubSDK()
    client, sleeps = _client(stub)
    result = client.chat(messages)
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.INPUT_INVALID
    assert len(stub.completions.calls) == 0 and sleeps == []


@pytest.mark.parametrize(
    "options",
    [
        {"temperature": -0.1},
        {"temperature": 2.1},
        {"temperature": True},
        {"max_tokens": 0},
        {"max_tokens": True},
    ],
)
def test_invalid_generation_options_return_input_invalid(options) -> None:
    stub = _StubSDK()
    client, _ = _client(stub)
    result = client.chat([{"role": "user", "content": "hi"}], **options)
    assert result["error_code"] == ErrorCode.INPUT_INVALID
    assert len(stub.completions.calls) == 0


@pytest.mark.parametrize("content", ["", "   ", None])
def test_empty_model_content_is_invalid_output_without_retry(content) -> None:
    stub = _StubSDK(_response(content))
    client, sleeps = _client(stub)
    result = client.chat([{"role": "user", "content": "hi"}])
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.INVALID_MODEL_OUTPUT
    assert len(stub.completions.calls) == 1 and sleeps == []


class _Extraction(BaseModel):
    summary: str = Field(min_length=1)
    score: int = Field(ge=0, le=100)


def test_chat_json_with_schema_returns_validated_dict() -> None:
    stub = _StubSDK(_response('{"summary": "回答具体", "score": 88, "extra": "保留"}'))
    client, _ = _client(stub)
    result = client.chat_json(
        [{"role": "user", "content": "只输出 JSON"}], schema=_Extraction, max_tokens=200
    )
    assert result["state"] == "success"
    assert result["data"]["content"] == {"summary": "回答具体", "score": 88}
    assert result["data"]["model"] == "deepseek-chat"
    request = stub.completions.calls[0]
    assert request["response_format"] == {"type": "json_object"}
    assert request["max_tokens"] == 200
    # 上层拿到的是普通 dict，可直接按公共契约传阅和序列化。
    json.dumps(result, ensure_ascii=False)


@pytest.mark.parametrize(
    "content, schema",
    [
        ("not json", None),
        ('["数组不是对象"]', None),
        ('{"summary": "", "score": 120}', _Extraction),
        ('{"summary": "缺少分值"}', _Extraction),
    ],
)
def test_chat_json_rejects_invalid_content_or_schema(content, schema) -> None:
    stub = _StubSDK(_response(content))
    client, sleeps = _client(stub)
    result = client.chat_json([{"role": "user", "content": "只输出 JSON"}], schema=schema)
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.INVALID_MODEL_OUTPUT
    assert len(stub.completions.calls) == 1 and sleeps == []


def test_chat_json_propagates_transport_error_without_second_request() -> None:
    stub = _StubSDK(
        openai.AuthenticationError(
            "simulated upstream secret",
            response=httpx.Response(401, request=_request()),
            body=None,
        ),
        _response('{"summary": "不该被调用", "score": 1}'),
    )
    client, _ = _client(stub)
    result = client.chat_json([{"role": "user", "content": "只输出 JSON"}], schema=_Extraction)
    assert result["state"] == "error"
    assert result["error_code"] == ErrorCode.CONFIG_ERROR
    assert len(stub.completions.calls) == 1
    _assert_no_secret(result)
