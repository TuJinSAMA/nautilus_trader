# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Token counting utilities for LLM context management."""

import json

from app.models.chat_message import ChatMessage


MAX_CONTEXT_TOKENS = 200_000
RECENT_MESSAGES_COUNT = 20
TOKENS_PER_CHAR_ESTIMATE = 0.25  # ~4 chars per token for English text


def estimate_tokens(text: str) -> int:
    """
    Estimate the number of tokens in a text string.

    Uses a simple heuristic: ~4 characters per token on average.
    This is a rough estimate that works reasonably well for English text.

    Args:
        text: The text to estimate tokens for

    Returns:
        Estimated number of tokens
    """
    if not text:
        return 0
    return int(len(text) * TOKENS_PER_CHAR_ESTIMATE)


def estimate_message_tokens(message: ChatMessage | dict) -> int:
    """
    Estimate the number of tokens in a chat message.

    Args:
        message: Chat message (either ORM model or dict)

    Returns:
        Estimated number of tokens
    """
    if isinstance(message, dict):
        content = message.get("content", "")
        role = message.get("role", "")
    else:
        content = message.content
        role = message.role

    tokens = estimate_tokens(content) + estimate_tokens(role)

    if isinstance(message, dict):
        tool_calls = message.get("tool_calls")
    else:
        tool_calls = message.tool_calls

    if tool_calls:
        tokens += estimate_tokens(json.dumps(tool_calls))

    return tokens


def estimate_messages_tokens(messages: list[ChatMessage | dict]) -> int:
    """
    Estimate the total tokens in a list of messages.

    Args:
        messages: List of chat messages

    Returns:
        Total estimated tokens
    """
    return sum(estimate_message_tokens(msg) for msg in messages)


def should_compress_context(messages: list[ChatMessage | dict]) -> bool:
    """
    Check if context compression is needed.

    Args:
        messages: List of chat messages

    Returns:
        True if compression is needed, False otherwise
    """
    return estimate_messages_tokens(messages) > MAX_CONTEXT_TOKENS


def get_recent_messages(
    messages: list[ChatMessage], count: int = RECENT_MESSAGES_COUNT
) -> list[ChatMessage]:
    """
    Get the most recent N messages.

    Args:
        messages: List of chat messages
        count: Number of recent messages to return

    Returns:
        List of recent messages
    """
    return messages[-count:] if len(messages) > count else messages


def get_messages_to_compress(
    messages: list[ChatMessage], count: int = RECENT_MESSAGES_COUNT
) -> list[ChatMessage]:
    """
    Get messages to compress (all except recent ones).

    Args:
        messages: List of chat messages
        count: Number of recent messages to exclude

    Returns:
        List of messages to compress
    """
    return messages[:-count] if len(messages) > count else []
