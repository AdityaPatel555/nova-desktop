"""Context-window budgeting and conversation history preparation."""

from __future__ import annotations

from nova.ipc.protocol import MessageRecord
from nova.models.provider import ChatMessage


def estimate_tokens(text: str) -> int:
    """Conservative token estimator (~3 chars per token + per-message framing overhead)."""
    if not text:
        return 8
    return max(1, (len(text) + 2) // 3 + 8)


def prepare_chat_messages(
    *,
    system_prompt: str,
    history: list[MessageRecord],
    context_length: int = 4096,
    max_history_messages: int = 40,
) -> list[ChatMessage]:
    """Assemble [system, ...recent_turns] within the model's context_length budget.

    Reserves output token headroom and keeps whole messages newest-first.
    """
    usable_history = [
        m
        for m in history
        if m.role in ("user", "assistant")
        and m.content.strip() != ""
        and m.status in ("completed", "cancelled")
    ]

    response_reserve = min(1024, max(256, context_length // 4))
    clean_system = system_prompt.strip()
    system_tokens = estimate_tokens(clean_system) if clean_system else 0
    budget = max(256, context_length - response_reserve - system_tokens)

    selected: list[ChatMessage] = []
    used_tokens = 0

    for idx, msg in enumerate(reversed(usable_history)):
        if len(selected) >= max_history_messages:
            break
        cost = estimate_tokens(msg.content)
        if idx == 0:
            # Always keep the latest user turn so a long prompt is still sent rather than dropped.
            selected.append(ChatMessage(role=msg.role, content=msg.content))
            used_tokens += cost
            continue
        if used_tokens + cost > budget:
            break
        selected.append(ChatMessage(role=msg.role, content=msg.content))
        used_tokens += cost

    selected.reverse()
    if clean_system:
        return [ChatMessage(role="system", content=clean_system), *selected]
    return selected
