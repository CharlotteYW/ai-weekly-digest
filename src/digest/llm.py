"""Thin wrapper around the Anthropic API that returns structured JSON via forced tool use."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any, Callable, Protocol

log = logging.getLogger(__name__)


class MalformedOutput(ValueError):
    """The model's structured output does not match the schema."""


def strict_schema(schema: dict) -> dict:
    """Copy of `schema` with `additionalProperties: false` on every object,
    as structured outputs require."""
    out = {k: v for k, v in schema.items()}
    if "object" in _types(out):
        out["additionalProperties"] = False
        out["properties"] = {k: strict_schema(v) for k, v in out.get("properties", {}).items()}
    if "array" in _types(out) and isinstance(out.get("items"), dict):
        out["items"] = strict_schema(out["items"])
    return out


def _types(schema: dict) -> set[str]:
    t = schema.get("type")
    return set(t) if isinstance(t, list) else {t} if t else set()


def coerce_to_schema(value: Any, schema: dict, path: str = "$") -> Any:
    """Repair a common model quirk: a nested array/object returned as a JSON string.

    Strings are parsed where the schema expects an array or object; the result is
    checked recursively. Raises MalformedOutput if the structure cannot be repaired.
    """
    types = _types(schema)
    if isinstance(value, str) and types & {"array", "object"}:
        try:
            value = json.loads(value)
        except json.JSONDecodeError as exc:
            raise MalformedOutput(f"{path}: expected {'/'.join(sorted(types))}, got unparseable string") from exc
    if value is None and "null" in types:
        return None
    if "array" in types and isinstance(value, list):
        item_schema = schema.get("items", {})
        return [coerce_to_schema(v, item_schema, f"{path}[{i}]") for i, v in enumerate(value)]
    if "object" in types and isinstance(value, dict):
        props = schema.get("properties", {})
        return {k: coerce_to_schema(v, props[k], f"{path}.{k}") if k in props else v for k, v in value.items()}
    if types & {"array", "object"} and not types & {"string", "integer", "number", "boolean", "null"}:
        raise MalformedOutput(f"{path}: expected {'/'.join(sorted(types))}, got {type(value).__name__}")
    return value


class LLM(Protocol):
    usage: dict[str, dict[str, int]]

    def structured(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        tool_name: str,
        schema: dict,
        max_tokens: int = 4096,
    ) -> dict: ...


class AnthropicLLM:
    def __init__(self, api_key: str | None = None):
        import anthropic

        self._client = anthropic.Anthropic(api_key=api_key, max_retries=4)
        self.usage: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "input": 0, "output": 0})

    def structured(
        self,
        *,
        model: str,
        system: str,
        prompt: str,
        tool_name: str,
        schema: dict,
        max_tokens: int = 4096,
    ) -> dict:
        """Asks for a JSON response matching `schema` (structured outputs).

        `tool_name` only labels the call in logs. Retries once, with twice the
        token budget, if the output is cut off or cannot be repaired to fit.
        """
        try:
            return self._call(model, system, prompt, tool_name, schema, max_tokens)
        except MalformedOutput as exc:
            log.warning("%s returned malformed output (%s); retrying once", tool_name, exc)
            return self._call(model, system, prompt, tool_name, schema, max_tokens * 2)

    def _call(self, model: str, system: str, prompt: str, tool_name: str, schema: dict, max_tokens: int) -> dict:
        # Structured outputs work on every model, unlike forced tool use, which
        # some models (e.g. Sonnet 5.5) reject. Sent via extra_body so it works
        # regardless of the installed SDK version.
        resp = self._client.messages.create(
            model=model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            extra_body={"output_config": {"format": {"type": "json_schema", "schema": strict_schema(schema)}}},
        )
        u = self.usage[model]
        u["calls"] += 1
        u["input"] += resp.usage.input_tokens
        u["output"] += resp.usage.output_tokens
        if resp.stop_reason == "max_tokens":
            raise MalformedOutput(f"output cut off at max_tokens={max_tokens}")
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise MalformedOutput(f"response is not valid JSON ({exc})") from exc
        if not isinstance(data, dict):
            raise MalformedOutput("response is not a JSON object")
        return coerce_to_schema(data, schema)


class FakeLLM:
    """For tests and offline dry runs: routes each call to a handler by tool name."""

    def __init__(self, handlers: dict[str, Callable[[str], dict]]):
        self.handlers = handlers
        self.calls: list[tuple[str, str]] = []
        self.usage: dict[str, dict[str, int]] = defaultdict(lambda: {"calls": 0, "input": 0, "output": 0})

    def structured(self, *, model, system, prompt, tool_name, schema, max_tokens=4096) -> dict:
        self.calls.append((tool_name, prompt))
        self.usage[model]["calls"] += 1
        return coerce_to_schema(self.handlers[tool_name](prompt), schema)
