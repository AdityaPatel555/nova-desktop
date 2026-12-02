"""Typed M3 tool registry with Pydantic I/O validation, schemas, and bounded execution."""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from nova.ipc.protocol import PermissionCategory, RiskLevel, ToolMetadata
from nova.models.provider import CancellationToken


class ToolNotFoundError(Exception):
    """Raised when a model or caller requests an unregistered tool."""


class ToolValidationError(Exception):
    """Raised when tool inputs or outputs fail strict schema validation."""


class ToolTimeoutError(Exception):
    """Raised when tool execution exceeds its configured timeout."""


@dataclass
class ToolExecutionContext:
    """Trusted runtime context injected by the agent engine, never by the model."""

    task_id: str
    invocation_id: str
    approved_roots: tuple[Path, ...]
    data_dir: Path
    cancel_token: CancellationToken
    max_output_bytes: int = 32_768
    recovery_dir: Path | None = None
    approved_execution_plan: dict[str, Any] | None = None


@dataclass(frozen=True)
class ToolDefinition:
    """Strongly typed definition of an executable NOVA tool."""

    name: str
    description: str
    input_model: type[BaseModel]
    output_model: type[BaseModel]
    permission_category: PermissionCategory
    risk_level: RiskLevel
    handler: Callable[[Any, ToolExecutionContext], BaseModel]
    timeout_sec: float = 10.0
    idempotent: bool = True
    reversible: bool = True
    cancellable: bool = True
    version: str = "1.0.0"
    wire_name: str = ""
    target_extractor: Callable[[Any], str] | None = None
    requires_explicit_approval: bool | None = None

    def __post_init__(self) -> None:
        if not self.wire_name:
            object.__setattr__(self, "wire_name", self.name.replace(".", "_"))

    def metadata(self) -> ToolMetadata:
        return ToolMetadata(
            name=self.name,
            wire_name=self.wire_name,
            version=self.version,
            description=self.description,
            permission_category=self.permission_category,
            risk_level=self.risk_level,
            timeout_sec=self.timeout_sec,
            idempotent=self.idempotent,
            reversible=self.reversible,
            cancellable=self.cancellable,
            input_schema=self.input_model.model_json_schema(),
            output_schema=self.output_model.model_json_schema(),
        )

    def to_ollama_schema(self) -> dict[str, Any]:
        raw_schema = dict(self.input_model.model_json_schema())
        raw_props = raw_schema.get("properties") or {}
        compact_props: dict[str, Any] = {}
        for pname, pmeta in raw_props.items():
            cleaned: dict[str, Any] = {}
            for k in ("type", "description", "enum", "default", "anyOf"):
                if k in pmeta:
                    cleaned[k] = pmeta[k]
            if not cleaned:
                cleaned["type"] = "string"
            compact_props[pname] = cleaned
        params: dict[str, Any] = {
            "type": "object",
            "properties": compact_props,
        }
        if raw_schema.get("required"):
            params["required"] = list(raw_schema["required"])
        return {
            "type": "function",
            "function": {
                "name": self.wire_name,
                "description": self.description,
                "parameters": params,
            },
        }


@dataclass
class ToolExecutionOutput:
    """Verified structured result wrapper produced after schema + byte bounds check."""

    tool_name: str
    data: dict[str, Any]
    summary: str
    output_hash: str
    duration_ms: float
    truncated: bool = False
    model_payload_json: str = ""
    artifacts: list[str] = field(default_factory=list)


def _truncate_utf8(text: str, max_bytes: int) -> tuple[str, bool]:
    encoded = text.encode("utf-8", errors="replace")
    if len(encoded) <= max_bytes:
        return text, False
    suffix = "\n... [truncated to byte limit]"
    keep = max(0, max_bytes - len(suffix.encode("utf-8")))
    clipped = encoded[:keep].decode("utf-8", errors="ignore") + suffix
    return clipped, True


class TypedToolRegistry:
    """Central typed registry validating tool names, arguments, outputs, and timeouts."""

    def __init__(self) -> None:
        self._by_name: dict[str, ToolDefinition] = {}
        self._by_wire: dict[str, ToolDefinition] = {}

    def register(self, tool: ToolDefinition) -> None:
        if tool.name in self._by_name:
            raise ValueError(f"Duplicate tool name '{tool.name}'.")
        if tool.wire_name in self._by_wire:
            raise ValueError(f"Duplicate wire name '{tool.wire_name}'.")
        self._by_name[tool.name] = tool
        self._by_wire[tool.wire_name] = tool

    def resolve(self, name: str) -> ToolDefinition:
        if name in self._by_name:
            return self._by_name[name]
        if name in self._by_wire:
            return self._by_wire[name]
        raise ToolNotFoundError(f"Tool '{name}' is not registered.")

    def list_tools(self) -> list[ToolDefinition]:
        return list(self._by_name.values())

    def list_metadata(self) -> list[ToolMetadata]:
        return [t.metadata() for t in self._by_name.values()]

    def to_ollama_tools(self, names: list[str] | None = None) -> list[dict[str, Any]]:
        if names is None:
            return [t.to_ollama_schema() for t in self._by_name.values()]
        return [self.resolve(n).to_ollama_schema() for n in names]

    def validate_input(self, tool: ToolDefinition, raw_args: Any) -> BaseModel:
        if raw_args is None:
            raw_args = {}
        if not isinstance(raw_args, dict):
            raise ToolValidationError(
                f"Arguments for '{tool.name}' must be a JSON object, got {type(raw_args).__name__}."
            )
        try:
            return tool.input_model.model_validate(raw_args)
        except ValidationError as exc:
            first = exc.errors(include_url=False)[0]
            loc = ".".join(str(x) for x in first.get("loc", [])) or "params"
            raise ToolValidationError(
                f"Invalid arguments for '{tool.name}' at {loc}: {first.get('msg')}"
            ) from exc

    def extract_target(self, tool: ToolDefinition, validated_args: BaseModel) -> str:
        if tool.target_extractor is not None:
            return tool.target_extractor(validated_args)
        data = validated_args.model_dump()
        for key in ("path", "target_path", "subpath", "app_name", "profile"):
            val = data.get(key)
            if isinstance(val, str) and val:
                return val
        return tool.name

    def invoke(
        self,
        tool: ToolDefinition,
        validated_args: BaseModel,
        ctx: ToolExecutionContext,
        *,
        summary_builder: Callable[[dict[str, Any]], str] | None = None,
    ) -> ToolExecutionOutput:
        start = time.monotonic()

        pool = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="nova-tool")
        fut = pool.submit(tool.handler, validated_args, ctx)
        try:
            raw_out = fut.result(timeout=tool.timeout_sec)
        except concurrent.futures.TimeoutError as exc:
            ctx.cancel_token.cancel()
            pool.shutdown(wait=False, cancel_futures=True)
            raise ToolTimeoutError(
                f"Tool '{tool.name}' exceeded timeout of {tool.timeout_sec}s."
            ) from exc
        else:
            pool.shutdown(wait=True)

        elapsed_ms = round((time.monotonic() - start) * 1000.0, 2)
        try:
            validated_out = tool.output_model.model_validate(
                raw_out.model_dump() if isinstance(raw_out, BaseModel) else raw_out
            )
        except ValidationError as exc:
            raise ToolValidationError(
                f"Tool '{tool.name}' returned malformed output: {exc}"
            ) from exc

        out_dict = validated_out.model_dump()
        canonical_json = json.dumps(out_dict, sort_keys=True, ensure_ascii=False)
        output_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()[:16]

        bounded_json, truncated = _truncate_utf8(canonical_json, ctx.max_output_bytes)
        if summary_builder is not None:
            summary = summary_builder(out_dict)
        else:
            summary = f"{tool.name} succeeded ({elapsed_ms} ms)"

        return ToolExecutionOutput(
            tool_name=tool.name,
            data=out_dict,
            summary=summary,
            output_hash=output_hash,
            duration_ms=elapsed_ms,
            truncated=truncated,
            model_payload_json=bounded_json,
        )
