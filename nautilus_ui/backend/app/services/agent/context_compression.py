# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Context compression service for managing large conversation histories."""

import json
import logging

from app.models.chat_message import ChatMessage
from app.services.agent.token_utils import get_messages_to_compress
from app.services.agent.token_utils import get_recent_messages
from app.services.agent.token_utils import should_compress_context
from app.services.openrouter_client import openrouter_client
from langchain_core.messages import HumanMessage
from tenacity import retry
from tenacity import retry_if_exception_type
from tenacity import stop_after_attempt
from tenacity import wait_exponential


logger = logging.getLogger(__name__)


SUMMARY_PROMPT = """Summarize the following conversation history in a concise way that captures:
1. Key decisions and outcomes
2. Important context about the user's trading strategy preferences
3. Any instruments, strategies, or backtests discussed
4. Tools that were used and their results

Be thorough but concise. The summary will be used as context for future conversations.

Conversation:
{conversation}

Summary:"""


@retry(
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=1, min=2, max=10),
    retry=retry_if_exception_type(Exception),
    reraise=True,
)
async def compress_messages(messages: list[ChatMessage]) -> str:
    """
    Compress a list of messages into a summary with retry logic.

    Args:
        messages: List of chat messages to compress

    Returns:
        Summary string
    """
    conversation_text = []
    for msg in messages:
        role = msg.role.upper()
        content = msg.content
        if msg.tool_calls:
            tool_info = json.dumps(msg.tool_calls, indent=2)
            content += f"\n\nTool Calls:\n{tool_info}"
        conversation_text.append(f"{role}: {content}")

    conversation = "\n\n".join(conversation_text)

    try:
        response = await openrouter_client.ainvoke(
            [HumanMessage(content=SUMMARY_PROMPT.format(conversation=conversation))]
        )
        return response.content
    except Exception as e:
        logger.error(f"Failed to compress messages: {e}")
        words = " ".join(msg.content.split()[:50] for msg in messages[:3])
        return f"[Context compression failed. Recent messages: {words[:200]}...]"


async def prepare_context(
    messages: list[ChatMessage],
) -> list[tuple[str, str]]:
    """
    Prepare messages for LLM context, compressing if necessary.

    This function:
    1. Checks if context exceeds token limit
    2. If so, keeps recent messages and compresses older ones into a summary
    3. Returns formatted messages ready for LLM consumption

    Args:
        messages: List of chat messages from database

    Returns:
        List of (role, content) tuples ready for LLM
    """
    if not messages:
        return []

    if not should_compress_context(messages):
        return [(msg.role, msg.content) for msg in messages]

    recent_messages = get_recent_messages(messages)
    old_messages = get_messages_to_compress(messages)

    summary = await compress_messages(old_messages)

    context = [("system", f"Previous conversation summary:\n{summary}")]

    for msg in recent_messages:
        context.append((msg.role, msg.content))

    return context


def format_messages_for_display(messages: list[ChatMessage]) -> list[dict]:
    """
    Format messages for API response.

    Args:
        messages: List of chat messages

    Returns:
        List of message dicts
    """
    return [
        {
            "id": msg.id,
            "role": msg.role,
            "content": msg.content,
            "tool_calls": msg.tool_calls,
            "created_at": msg.created_at.isoformat(),
        }
        for msg in messages
    ]
