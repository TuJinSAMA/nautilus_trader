# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Session title generation service."""

from app.services.openrouter_client import openrouter_client
from langchain_core.messages import HumanMessage


TITLE_PROMPT = """Generate a short, descriptive title (max 6 words) for this chat conversation.
The title should capture the main topic or intent.

User message: "{message}"

Title:"""


async def generate_session_title(first_message: str) -> str:
    """
    Generate a session title from the first message.

    Args:
        first_message: The first user message in the session

    Returns:
        Generated title string (max 6 words)
    """
    try:
        truncated_message = first_message[:500] if len(first_message) > 500 else first_message

        response = await openrouter_client.ainvoke(
            [HumanMessage(content=TITLE_PROMPT.format(message=truncated_message))]
        )

        title = response.content.strip()

        if len(title) > 100:
            title = title[:97] + "..."

        return title

    except Exception:
        words = first_message.split()[:6]
        return " ".join(words) if words else "New Chat"
