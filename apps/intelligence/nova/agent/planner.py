"""Bounded execution plan generation and adaptive step revision for NOVA M3."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

from nova.ipc.protocol import AgentBudgetConfig, ModelSettings
from nova.models.provider import CancellationToken, ChatMessage, ChatRequest, ModelProvider, ProviderError
from nova.tools.registry import TypedToolRegistry

PLAN_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "steps": {
            "type": "array",
            "items": {"type": "string"},
            "minItems": 2,
            "maxItems": 6,
        },
        "rationale": {"type": "string"},
    },
    "required": ["steps", "rationale"],
}

PLANNER_SYSTEM_PROMPT = (
    "You are NOVA's task planner. Break the user's objective into 2 to 5 concise, verifiable action steps "
    "using only NOVA's registered workspace, file, git, project, and system tools. "
    "Return strictly valid JSON matching the requested schema."
)


@dataclass
class ExecutionPlan:
    steps: list[str]
    rationale: str


def _default_fallback_plan(objective: str, max_steps: int) -> ExecutionPlan:
    base = [
        f"Inspect approved context for: {objective[:72]}",
        "Execute validated tool operations within policy",
        "Verify actual tool outcomes and summarize findings",
    ]
    return ExecutionPlan(
        steps=base[: max(1, min(max_steps, len(base)))],
        rationale="Fallback structured execution plan.",
    )


def build_execution_plan(
    *,
    objective: str,
    settings: ModelSettings,
    registry: TypedToolRegistry,
    provider: ModelProvider,
    budget: AgentBudgetConfig,
    cancel_token: CancellationToken,
) -> ExecutionPlan:
    """Generate a concise bounded execution plan via the configured local model."""
    if os.getenv("NOVA_AGENT_SKIP_LLM_PLAN", "") == "1":
        return _default_fallback_plan(objective, budget.max_steps)

    tool_names = ", ".join(t.name for t in registry.list_tools())
    req = ChatRequest(
        model=settings.model,
        host=settings.host,
        messages=[
            ChatMessage(role="system", content=PLANNER_SYSTEM_PROMPT),
            ChatMessage(
                role="user",
                content=(
                    f"Available tools: {tool_names}\n"
                    f"Maximum allowed steps: {budget.max_steps}\n"
                    f"Objective: {objective}\n"
                    "Respond with JSON {\"steps\": [...], \"rationale\": \"...\"}."
                ),
            ),
        ],
        context_length=settings.context_length,
        keep_alive=settings.keep_alive,
        temperature=0.0,
        thinking_enabled=False,
        format_schema=PLAN_JSON_SCHEMA,
        max_tokens=220,
        timeout_sec=30.0,
    )

    chunks: list[str] = []
    try:
        for chunk in provider.stream_chat(req, cancel_token):
            if cancel_token.cancelled:
                return _default_fallback_plan(objective, budget.max_steps)
            if chunk.tool_calls and not chunk.delta:
                return _default_fallback_plan(objective, budget.max_steps)
            if chunk.delta:
                chunks.append(chunk.delta)
    except ProviderError:
        return _default_fallback_plan(objective, budget.max_steps)

    raw_text = "".join(chunks).strip()
    if not raw_text:
        return _default_fallback_plan(objective, budget.max_steps)

    try:
        parsed = json.loads(raw_text)
        raw_steps = parsed.get("steps") if isinstance(parsed, dict) else None
        rationale = str(parsed.get("rationale") or "Model-generated task plan.") if isinstance(parsed, dict) else ""
        if isinstance(raw_steps, list):
            clean_steps = [str(s).strip()[:160] for s in raw_steps if str(s).strip()]
            if clean_steps:
                return ExecutionPlan(
                    steps=clean_steps[: budget.max_steps],
                    rationale=rationale[:300] or "Model-generated task plan.",
                )
    except (json.JSONDecodeError, TypeError, ValueError):
        pass

    return _default_fallback_plan(objective, budget.max_steps)
