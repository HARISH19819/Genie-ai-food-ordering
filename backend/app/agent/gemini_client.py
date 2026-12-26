"""Official Google Gemini Python SDK (``google-genai``) async client wrapper.

Uses ``client.aio.models.generate_content`` and
``client.aio.models.generate_content_stream`` with native JSON Schema
``FunctionDeclaration.parameters_json_schema`` and explicit manual tool
execution (``automatic_function_calling`` disabled).

Never prints or logs API keys and never returns fake responses when
``GEMINI_API_KEY`` is missing or placeholder.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
import logging
from typing import Any, Protocol

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
import httpx

from app.agent.mcp_client import MCPToolDefinition
from app.core.config import get_settings
from app.core.exceptions import AppError, ServiceUnavailableError

logger = logging.getLogger(__name__)

UsageObserver = Callable[[str, int, int, int], None]
_usage_observer: UsageObserver | None = None


def set_usage_observer(observer: UsageObserver | None) -> None:
    """Register an optional non-sensitive token-usage hook (used by evals/run_evals.py)."""
    global _usage_observer
    _usage_observer = observer

RETRYABLE_GEMINI_ERROR_CODES = frozenset(
    {"gemini_overloaded", "gemini_rate_limited", "gemini_timeout"}
)


def is_retryable_gemini_error(exc: AppError) -> bool:
    """Return True strictly for transient Gemini availability/rate/timeout errors."""
    return exc.code in RETRYABLE_GEMINI_ERROR_CODES


@dataclass(frozen=True)
class ModelFunctionCall:
    """Single function/tool call requested by Gemini."""

    name: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ModelTurnResult:
    """Normalized non-streaming response from one Gemini generation step."""

    text: str = ""
    function_calls: list[ModelFunctionCall] = field(default_factory=list)
    raw_content: Any | None = None


@dataclass(frozen=True)
class ModelStreamChunk:
    """Normalized chunk emitted during Gemini streaming generation."""

    text_delta: str = ""
    function_calls: list[ModelFunctionCall] = field(default_factory=list)
    raw_parts: list[Any] = field(default_factory=list)
    raw_content: Any | None = None


class GeminiClientProtocol(Protocol):
    """Protocol allowing deterministic mocked Gemini clients in automated tests."""

    async def generate_turn(
        self,
        *,
        system_instruction: str,
        contents: list[Any],
        tools: list[MCPToolDefinition],
    ) -> ModelTurnResult: ...

    async def stream_turn(
        self,
        *,
        system_instruction: str,
        contents: list[Any],
        tools: list[MCPToolDefinition],
    ) -> AsyncIterator[ModelStreamChunk]: ...


def _strip_schema_meta(schema: dict[str, Any]) -> dict[str, Any]:
    """Strip JSON Schema meta keys not required by Gemini declarations."""
    cleaned: dict[str, Any] = {}
    for key, value in schema.items():
        if key in {"$schema", "title"} and isinstance(value, str):
            continue
        if isinstance(value, dict):
            cleaned[key] = _strip_schema_meta(value)
        elif isinstance(value, list):
            cleaned[key] = [
                _strip_schema_meta(item) if isinstance(item, dict) else item for item in value
            ]
        else:
            cleaned[key] = value
    return cleaned


def build_gemini_tools(mcp_tools: list[MCPToolDefinition]) -> list[types.Tool]:
    """Convert discovered MCP tool definitions into official Gemini ``Tool`` objects."""
    if not mcp_tools:
        return []
    declarations = [
        types.FunctionDeclaration(
            name=tool.name,
            description=tool.description,
            parameters_json_schema=_strip_schema_meta(tool.input_schema),
        )
        for tool in mcp_tools
    ]
    return [types.Tool(function_declarations=declarations)]


def _extract_calls_and_text(response: Any) -> ModelTurnResult:
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        return ModelTurnResult(text=getattr(response, "text", None) or "")
    content = getattr(candidates[0], "content", None)
    parts = getattr(content, "parts", None) or []

    texts: list[str] = []
    calls: list[ModelFunctionCall] = []
    for part in parts:
        fc = getattr(part, "function_call", None)
        if fc is not None and getattr(fc, "name", None):
            calls.append(
                ModelFunctionCall(
                    name=str(fc.name),
                    args=dict(getattr(fc, "args", None) or {}),
                )
            )
            continue
        part_text = getattr(part, "text", None)
        if part_text:
            texts.append(str(part_text))

    return ModelTurnResult(
        text="".join(texts).strip(),
        function_calls=calls,
        raw_content=content,
    )


def _translate_genai_error(exc: Exception) -> ServiceUnavailableError:
    if isinstance(exc, ServiceUnavailableError):
        return exc
    status: int | None = None
    if isinstance(exc, genai_errors.APIError):
        raw_status = getattr(exc, "code", None)
        status = int(raw_status) if isinstance(raw_status, int) else None
        if status == 429:
            translated = ServiceUnavailableError(
                "Gemini API rate limit reached. Please retry shortly.",
                code="gemini_rate_limited",
            )
        elif status in {500, 502, 503, 504}:
            translated = ServiceUnavailableError(
                "Gemini API is temporarily unavailable.",
                code="gemini_overloaded",
            )
        else:
            translated = ServiceUnavailableError(
                "Gemini API request failed.",
                code="gemini_api_error",
                details={"status_code": status} if status else None,
            )
    elif isinstance(exc, (TimeoutError, httpx.TimeoutException)):
        translated = ServiceUnavailableError(
            "Gemini API request timed out.",
            code="gemini_timeout",
        )
    elif isinstance(exc, httpx.TransportError):
        translated = ServiceUnavailableError(
            "Gemini API connection was temporarily interrupted.",
            code="gemini_overloaded",
        )
    else:
        translated = ServiceUnavailableError(
            "Failed to communicate with Gemini API.",
            code="gemini_error",
        )
    logger.warning(
        "Gemini API error code=%s status_code=%s exc=%s",
        translated.code,
        status,
        type(exc).__name__,
    )
    return translated


def _log_usage_metadata(model: str, response: Any) -> None:
    """Log non-sensitive Gemini token counts for spending visibility.

    Never logs API keys, user prompts, tool payloads, or model text.
    """
    usage = getattr(response, "usage_metadata", None)
    if usage is None:
        return
    prompt_tokens = getattr(usage, "prompt_token_count", None)
    output_tokens = getattr(usage, "candidates_token_count", None)
    total_tokens = getattr(usage, "total_token_count", None)
    if prompt_tokens is None and output_tokens is None and total_tokens is None:
        return
    logger.info(
        "Gemini usage model=%s prompt_tokens=%s output_tokens=%s total_tokens=%s",
        model,
        prompt_tokens,
        output_tokens,
        total_tokens,
    )
    if _usage_observer is not None:
        try:
            _usage_observer(
                model,
                int(prompt_tokens or 0),
                int(output_tokens or 0),
                int(total_tokens or 0),
            )
        except Exception:
            pass


class GoogleGeminiClient:
    """Real Google Gemini API client backed by ``google-genai`` async models."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        max_output_tokens: int | None = None,
        timeout_seconds: float | None = None,
    ) -> None:
        settings = get_settings()
        resolved_key = (settings.gemini_api_key if api_key is None else api_key).strip()
        if not resolved_key or resolved_key.startswith("CHANGE_ME"):
            raise ServiceUnavailableError(
                "GEMINI_API_KEY is not configured. Set a valid Gemini API key in .env.",
                code="gemini_not_configured",
            )

        self._model = (model or settings.gemini_model).strip()
        self._max_output_tokens = (
            settings.gemini_max_output_tokens
            if max_output_tokens is None
            else max_output_tokens
        )
        timeout_ms = int((timeout_seconds or settings.genie_request_timeout_seconds) * 1000)
        self._client = genai.Client(
            api_key=resolved_key,
            http_options=types.HttpOptions(timeout=timeout_ms),
        )

    def _build_config(
        self,
        *,
        system_instruction: str,
        tools: list[MCPToolDefinition],
    ) -> types.GenerateContentConfig:
        gemini_tools = build_gemini_tools(tools)
        return types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=gemini_tools or None,
            temperature=0.2,
            max_output_tokens=self._max_output_tokens,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )

    async def generate_turn(
        self,
        *,
        system_instruction: str,
        contents: list[Any],
        tools: list[MCPToolDefinition],
    ) -> ModelTurnResult:
        config = self._build_config(system_instruction=system_instruction, tools=tools)
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model,
                contents=contents,
                config=config,
            )
            _log_usage_metadata(self._model, response)
            return _extract_calls_and_text(response)
        except Exception as exc:
            raise _translate_genai_error(exc) from exc

    async def stream_turn(
        self,
        *,
        system_instruction: str,
        contents: list[Any],
        tools: list[MCPToolDefinition],
    ) -> AsyncIterator[ModelStreamChunk]:
        config = self._build_config(system_instruction=system_instruction, tools=tools)
        last_chunk: Any | None = None
        try:
            stream = await self._client.aio.models.generate_content_stream(
                model=self._model,
                contents=contents,
                config=config,
            )
            async for chunk in stream:
                last_chunk = chunk
                candidates = getattr(chunk, "candidates", None) or []
                if not candidates:
                    continue
                content = getattr(candidates[0], "content", None)
                parts = list(getattr(content, "parts", None) or [])
                delta_parts: list[str] = []
                calls: list[ModelFunctionCall] = []
                for part in parts:
                    fc = getattr(part, "function_call", None)
                    if fc is not None and getattr(fc, "name", None):
                        calls.append(
                            ModelFunctionCall(
                                name=str(fc.name),
                                args=dict(getattr(fc, "args", None) or {}),
                            )
                        )
                        continue
                    txt = getattr(part, "text", None)
                    if txt:
                        delta_parts.append(str(txt))
                yield ModelStreamChunk(
                    text_delta="".join(delta_parts),
                    function_calls=calls,
                    raw_parts=parts,
                    raw_content=content,
                )
            if last_chunk is not None:
                _log_usage_metadata(self._model, last_chunk)
        except Exception as exc:
            raise _translate_genai_error(exc) from exc


def build_user_content(text: str) -> types.Content:
    return types.Content(role="user", parts=[types.Part.from_text(text=text)])


def build_model_content(text: str) -> types.Content:
    return types.Content(role="model", parts=[types.Part.from_text(text=text)])


def build_model_turn_content(
    *,
    raw_contents: list[Any],
    raw_parts: list[Any],
    fallback_text: str,
    function_calls: list[ModelFunctionCall],
) -> types.Content:
    """Preserve original SDK model ``Content``/``Part`` metadata (incl. thought signatures)."""
    if len(raw_contents) == 1 and raw_contents[0] is not None:
        return raw_contents[0]
    if raw_parts:
        return types.Content(role="model", parts=list(raw_parts))
    parts: list[types.Part] = []
    if fallback_text:
        parts.append(types.Part.from_text(text=fallback_text))
    for call in function_calls:
        parts.append(types.Part.from_function_call(name=call.name, args=dict(call.args)))
    return types.Content(role="model", parts=parts)


def build_function_response_content(
    responses: list[tuple[str, dict[str, Any]]],
) -> types.Content:
    return types.Content(
        role="user",
        parts=[
            types.Part.from_function_response(name=name, response=payload)
            for name, payload in responses
        ],
    )
