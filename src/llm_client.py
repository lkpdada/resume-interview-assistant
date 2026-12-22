"""DeepSeek / OpenAI 兼容接口的统一封装（成员 1 维护）。

对外只返回 contracts.Envelope 四字段字典，不把 SDK 异常、请求头或密钥
直接暴露给上层。v0.1 只实现非流式 chat 与 JSON chat，不包含工具调用。
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar

from dotenv import load_dotenv
from pydantic import BaseModel, ValidationError

try:  # 允许仅做契约/存储离线自检时没有安装 SDK。
    import openai
except ImportError:  # pragma: no cover - 由配置测试覆盖缺依赖提示
    openai = None  # type: ignore[assignment]

from src.contracts import (
    EnvelopeDict,
    ErrorCode,
    fail,
    ok,
)

DEFAULT_BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_RETRIES = 2
DEFAULT_BACKOFF_SECONDS = 0.5
ALLOWED_ROLES = frozenset({"system", "user", "assistant"})

SchemaT = TypeVar("SchemaT", bound=BaseModel)


class _ClientConfigError(RuntimeError):
    """内部使用：构造 SDK 客户端失败的配置类错误。"""


def _classify_exception(exc: Exception) -> tuple[ErrorCode, str, bool]:
    """把底层异常映射为安全、可读的错误；第三个值表示是否可重试。"""

    if openai is None:
        return (
            ErrorCode.CONFIG_ERROR,
            "缺少 openai 依赖，请先按 README 安装依赖。",
            False,
        )

    if isinstance(exc, openai.APITimeoutError):
        return (ErrorCode.TIMEOUT, "模型服务响应超时，请稍后重试。", True)
    if isinstance(exc, openai.RateLimitError):
        return (
            ErrorCode.RATE_LIMITED,
            "模型服务限流或额度受限，请稍后重试。",
            True,
        )
    if isinstance(exc, openai.APIConnectionError):
        return (
            ErrorCode.UPSTREAM_ERROR,
            "暂时无法连接模型服务，请检查网络后重试。",
            True,
        )
    if isinstance(
        exc,
        (
            openai.AuthenticationError,
            openai.PermissionDeniedError,
            openai.NotFoundError,
        ),
    ):
        return (
            ErrorCode.CONFIG_ERROR,
            "模型服务鉴权或地址配置失败，请检查 LLM_API_KEY、LLM_BASE_URL 和模型名。",
            False,
        )
    if isinstance(exc, openai.BadRequestError):
        return (
            ErrorCode.INPUT_INVALID,
            "模型服务拒绝了本次请求，请检查模型名、输入长度和请求参数。",
            False,
        )
    if isinstance(exc, openai.APIStatusError):
        status = getattr(exc, "status_code", None)
        if status == 429:
            return (
                ErrorCode.RATE_LIMITED,
                "模型服务限流或额度受限，请稍后重试。",
                True,
            )
        if status == 408:
            return (ErrorCode.TIMEOUT, "模型服务响应超时，请稍后重试。", True)
        if status in (401, 402, 403, 404):
            return (
                ErrorCode.CONFIG_ERROR,
                "模型服务的鉴权、余额或模型配置异常，请联系组长检查配置。",
                False,
            )
        if status in (400, 422):
            return (
                ErrorCode.INPUT_INVALID,
                "模型服务认为请求内容无效，请检查输入长度与请求参数。",
                False,
            )
        if isinstance(status, int) and status >= 500:
            return (
                ErrorCode.UPSTREAM_ERROR,
                "模型服务暂时不可用，请稍后重试。",
                True,
            )
        return (
            ErrorCode.UPSTREAM_ERROR,
            "模型服务返回了未预期的状态，请稍后重试或联系组长。",
            False,
        )

    return (
        ErrorCode.INTERNAL_ERROR,
        "模型调用发生未预期异常，请检查配置或联系组长。",
        False,
    )


class LLMClient:
    """统一模型调用入口。

    环境变量（默认值见 .env.example）：
      LLM_API_KEY              真实密钥，只放本地 .env 或环境变量
      LLM_BASE_URL             OpenAI 兼容服务地址
      LLM_MODEL                模型名
      LLM_TIMEOUT_SECONDS      单次请求超时，默认 30 秒
      LLM_MAX_RETRIES          瞬时错误重试次数，默认 2（总尝试 3 次）

    sdk_client / sleep_fn 仅用于测试依赖注入，业务代码不要传。
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int | None = None,
        backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
        env: Mapping[str, str] | None = None,
        sdk_client: Any | None = None,
        sleep_fn: Callable[[float], None] | None = None,
    ) -> None:
        # override=False：不覆盖调用方或系统已经设置好的环境变量。
        if env is None:
            load_dotenv(override=False)
        source: Mapping[str, str] = os.environ if env is None else env

        self.api_key = api_key if api_key is not None else source.get("LLM_API_KEY")
        self.base_url = (
            base_url
            if base_url is not None
            else source.get("LLM_BASE_URL", DEFAULT_BASE_URL)
        )
        self.model = (
            model if model is not None else source.get("LLM_MODEL", DEFAULT_MODEL)
        )
        self.timeout_seconds = (
            timeout_seconds
            if timeout_seconds is not None
            else _parse_float(source.get("LLM_TIMEOUT_SECONDS"), DEFAULT_TIMEOUT_SECONDS)
        )
        self.max_retries = (
            max_retries
            if max_retries is not None
            else _parse_int(source.get("LLM_MAX_RETRIES"), DEFAULT_MAX_RETRIES)
        )
        self.backoff_seconds = backoff_seconds
        self._sdk_client = sdk_client
        self._sleep = sleep_fn or time.sleep
        self._config_error = self._validate_config(sdk_injected=sdk_client is not None)

    def __repr__(self) -> str:
        return (
            f"LLMClient(base_url={self.base_url!r}, model={self.model!r}, "
            f"timeout_seconds={self.timeout_seconds!r}, max_retries={self.max_retries!r})"
        )

    def _validate_config(self, *, sdk_injected: bool) -> str | None:
        if not sdk_injected and (not isinstance(self.api_key, str) or not self.api_key.strip()):
            return "未配置 LLM_API_KEY，请先复制 .env.example 为 .env 并在本地填入密钥。"
        if not isinstance(self.base_url, str) or not self.base_url.strip():
            return "LLM_BASE_URL 不能为空。"
        if not isinstance(self.model, str) or not self.model.strip():
            return "LLM_MODEL 不能为空。"
        if (
            isinstance(self.timeout_seconds, bool)
            or not isinstance(self.timeout_seconds, (int, float))
            or self.timeout_seconds <= 0
        ):
            return "LLM_TIMEOUT_SECONDS 必须是大于 0 的数字。"
        if (
            isinstance(self.max_retries, bool)
            or not isinstance(self.max_retries, int)
            or self.max_retries < 0
        ):
            return "LLM_MAX_RETRIES 必须是大于等于 0 的整数。"
        if (
            isinstance(self.backoff_seconds, bool)
            or not isinstance(self.backoff_seconds, (int, float))
            or self.backoff_seconds < 0
        ):
            return "backoff_seconds 必须是大于等于 0 的数字。"
        return None

    def _get_sdk_client(self) -> Any:
        if self._sdk_client is not None:
            return self._sdk_client
        try:
            from openai import OpenAI
        except ImportError as exc:  # pragma: no cover - 环境缺依赖时
            raise _ClientConfigError(
                "缺少 openai 依赖，请先按 README 安装依赖。"
            ) from exc
        try:
            self._sdk_client = OpenAI(
                api_key=self.api_key,
                base_url=self.base_url,
                timeout=self.timeout_seconds,
                max_retries=0,  # 重试统一由本模块有限次控制
            )
        except Exception as exc:
            raise _ClientConfigError(
                "模型客户端初始化失败，请检查 LLM_BASE_URL、LLM_MODEL 和依赖版本。"
            ) from exc
        return self._sdk_client

    @staticmethod
    def _normalise_messages(
        messages: Sequence[Mapping[str, Any]],
    ) -> tuple[list[dict[str, str]] | None, str | None]:
        if isinstance(messages, (str, bytes)) or not isinstance(messages, Sequence):
            return None, "messages 必须是消息字典组成的非空列表。"
        if not messages:
            return None, "messages 不能为空。"
        cleaned: list[dict[str, str]] = []
        for index, item in enumerate(messages):
            if not isinstance(item, Mapping):
                return None, f"messages[{index}] 必须是包含 role、content 的字典。"
            role = item.get("role")
            content = item.get("content")
            if role not in ALLOWED_ROLES:
                return (
                    None,
                    f"messages[{index}].role 只允许 system、user、assistant。",
                )
            if not isinstance(content, str) or not content.strip():
                return None, f"messages[{index}].content 必须是非空字符串。"
            cleaned.append({"role": role, "content": content})
        return cleaned, None

    @staticmethod
    def _validate_generation_options(
        temperature: float, max_tokens: int | None
    ) -> str | None:
        if (
            isinstance(temperature, bool)
            or not isinstance(temperature, (int, float))
            or not 0 <= temperature <= 2
        ):
            return "temperature 必须是 0 到 2 之间的数字。"
        if max_tokens is not None and (
            isinstance(max_tokens, bool)
            or not isinstance(max_tokens, int)
            or max_tokens <= 0
        ):
            return "max_tokens 必须是大于 0 的整数或 None。"
        return None

    def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        response_format: Mapping[str, Any] | None = None,
    ) -> EnvelopeDict:
        """发送非流式对话请求。成功时 data 含 content/model/finish_reason/usage。"""

        cleaned, message_error = self._normalise_messages(messages)
        if message_error is not None:
            return fail(ErrorCode.INPUT_INVALID, message_error)
        option_error = self._validate_generation_options(temperature, max_tokens)
        if option_error is not None:
            return fail(ErrorCode.INPUT_INVALID, option_error)
        if self._config_error is not None:
            return fail(ErrorCode.CONFIG_ERROR, self._config_error)
        try:
            sdk = self._get_sdk_client()
        except _ClientConfigError as exc:
            return fail(ErrorCode.CONFIG_ERROR, str(exc))

        request: dict[str, Any] = {
            "model": self.model,
            "messages": cleaned,
            "temperature": float(temperature),
        }
        if max_tokens is not None:
            request["max_tokens"] = max_tokens
        if response_format is not None:
            request["response_format"] = dict(response_format)

        attempts = self.max_retries + 1
        last_error: tuple[ErrorCode, str] | None = None
        for attempt in range(attempts):
            try:
                response = sdk.chat.completions.create(**request)
            except Exception as exc:  # SDK 和网络异常在边界统一转为信封
                code, public_message, retryable = _classify_exception(exc)
                last_error = (code, public_message)
                if not retryable or attempt == attempts - 1:
                    return fail(code, public_message)
                try:
                    self._sleep(self.backoff_seconds * (2**attempt))
                except Exception:
                    return fail(code, public_message)
                continue

            try:
                choices = response.choices
                if not choices:
                    return fail(ErrorCode.INVALID_MODEL_OUTPUT, "模型没有返回可用内容，请重试。")
                content = choices[0].message.content
                finish_reason = getattr(choices[0], "finish_reason", None)
            except (AttributeError, IndexError, TypeError):
                return fail(ErrorCode.INVALID_MODEL_OUTPUT, "模型返回结构异常，请重试。")
            if not isinstance(content, str) or not content.strip():
                return fail(ErrorCode.INVALID_MODEL_OUTPUT, "模型返回了空内容，请重试。")

            usage = getattr(response, "usage", None)
            usage_data: dict[str, Any] | None
            if hasattr(usage, "model_dump"):
                usage_data = usage.model_dump(mode="json")
            elif isinstance(usage, Mapping):
                usage_data = dict(usage)
            else:
                usage_data = None
            return ok(
                {
                    "content": content,
                    "model": getattr(response, "model", None) or self.model,
                    "finish_reason": finish_reason,
                    "usage": usage_data,
                }
            )

        # 理论上不可达；保留失败收口，绝不把异常/密钥返回给调用方。
        if last_error is not None:
            return fail(*last_error)
        return fail(ErrorCode.INTERNAL_ERROR, "模型调用失败，请稍后重试。")

    def chat_json(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        schema: type[SchemaT] | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> EnvelopeDict:
        """要求模型返回 JSON 对象并校验；失败返回 INVALID_MODEL_OUTPUT。

        传入 Pydantic 模型类时，成功信封的 data.content 是校验后的 dict。
        """

        raw = self.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        if raw["state"] != "success":
            return raw
        content = raw["data"]["content"]
        try:
            parsed = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            return fail(
                ErrorCode.INVALID_MODEL_OUTPUT,
                "模型没有返回合法 JSON，请重试或调整 Prompt。",
            )
        if schema is not None:
            try:
                validated = schema.model_validate(parsed)
            except ValidationError:
                return fail(
                    ErrorCode.INVALID_MODEL_OUTPUT,
                    f"模型返回的 JSON 不符合 {schema.__name__} 约定字段，请重试或检查 Prompt。",
                )
            parsed = validated.model_dump(mode="json")
        elif not isinstance(parsed, dict):
            return fail(
                ErrorCode.INVALID_MODEL_OUTPUT,
                "模型返回的 JSON 顶层必须是对象，请检查 Prompt。",
            )
        data = dict(raw["data"])
        data["content"] = parsed
        return ok(data)


def _parse_float(value: Any, default: float) -> float:
    if value is None or not str(value).strip():
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return -1.0  # 交给 _validate_config 给出可读的 CONFIG_ERROR


def _parse_int(value: Any, default: int) -> int:
    if value is None or not str(value).strip():
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return -1


def call_llm(
    messages: Sequence[Mapping[str, Any]],
    *,
    temperature: float = 0.2,
    max_tokens: int | None = None,
    response_format: Mapping[str, Any] | None = None,
) -> EnvelopeDict:
    """一次性调用便捷函数；需要复用连接时请直接实例化 LLMClient。"""

    return LLMClient().chat(
        messages,
        temperature=temperature,
        max_tokens=max_tokens,
        response_format=response_format,
    )


__all__ = [
    "DEFAULT_BACKOFF_SECONDS",
    "DEFAULT_BASE_URL",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_MODEL",
    "DEFAULT_TIMEOUT_SECONDS",
    "LLMClient",
    "call_llm",
]
