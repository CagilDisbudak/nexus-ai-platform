"""Token counting and context-window checks (LLM-011).

Counts use LiteLLM's bundled tokenizers, which work offline. For models without a known tokenizer the count
is an approximation and is reported as an estimate.
"""

from __future__ import annotations

from typing import Any, cast

import litellm

from nexus_gateway.errors import ProblemError

_DEFAULT_TOKENIZER_MODEL = "gpt-4o"


def count_message_tokens(
    messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None = None
) -> int:
    return int(
        litellm.token_counter(
            model=_DEFAULT_TOKENIZER_MODEL, messages=messages, tools=cast(Any, tools)
        )
    )


def count_text_tokens(text: str) -> int:
    if not text:
        return 0
    return int(litellm.token_counter(model=_DEFAULT_TOKENIZER_MODEL, text=text))


def ensure_fits_context(
    *, prompt_tokens: int, max_tokens: int, context_window: int, alias: str
) -> None:
    """Reserve the requested output budget inside the model's context window."""
    if prompt_tokens + max_tokens > context_window:
        raise ProblemError(
            400,
            "context_window_exceeded",
            f"The prompt ({prompt_tokens} tokens) plus max_tokens ({max_tokens}) exceeds the context window "
            f"of {alias} ({context_window} tokens). Shorten the conversation or lower max_tokens.",
            extra={"prompt_tokens": prompt_tokens, "context_window": context_window},
        )
