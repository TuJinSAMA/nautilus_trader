# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""LangGraph agent compilation and execution."""

import logging
from typing import AsyncGenerator

from app.models.chat_message import ChatMessage
from app.services.agent.context_compression import prepare_context
from app.services.agent.prompts import SYSTEM_PROMPT
from app.services.agent.tools import AGENT_TOOLS
from app.services.openrouter_client import openrouter_client
from langchain_core.messages import AIMessage
from langchain_core.messages import HumanMessage
from langchain_core.messages import SystemMessage
from langgraph.prebuilt import create_react_agent


logger = logging.getLogger(__name__)


def create_trading_agent():
    """
    Create a ReAct agent with trading tools.

    This agent uses LangGraph's create_react_agent pattern with LLM-driven
    tool calling (NOT hardcoded keyword routing).

    Returns:
        Compiled LangGraph agent
    """
    agent = create_react_agent(
        openrouter_client,
        AGENT_TOOLS,
    )
    return agent


# Global agent instance
trading_agent = create_trading_agent()


async def run_agent(
    user_id: str,
    session_id: str,
    message: str,
    history: list[ChatMessage] | None = None,
) -> AsyncGenerator[dict, None]:
    """
    Run the trading agent with a user message, streaming events as they occur.

    Yields dicts with types:
      - {"type": "chunk", "content": "..."} — incremental LLM token
      - {"type": "tool_call", "tool": "...", "args": {...}} — tool invocation
      - {"type": "tool_result", "tool": "...", "result": "..."} — tool result

    Args:
        user_id: The user ID making the request
        session_id: The session ID for this conversation
        message: The user's message
        history: Previous conversation history (from database)
    """
    messages = []
    messages.append(SystemMessage(content=SYSTEM_PROMPT))

    if history:
        try:
            context = await prepare_context(history)
            for role, content in context:
                if role == "user":
                    messages.append(HumanMessage(content=content))
                elif role == "assistant":
                    messages.append(AIMessage(content=content))
                elif role == "system":
                    messages.append(SystemMessage(content=content))
        except Exception as e:
            logger.warning(f"Failed to prepare context: {e}. Using last 3 messages.")
            for msg in history[-3:]:
                if msg.role == "user":
                    messages.append(HumanMessage(content=msg.content))
                elif msg.role == "assistant":
                    messages.append(AIMessage(content=msg.content))

    messages.append(HumanMessage(content=message))

    config = {
        "configurable": {
            "user_id": user_id,
            "session_id": session_id,
        }
    }

    async for event in trading_agent.astream_events(
        {"messages": messages}, config=config, version="v2"
    ):
        kind = event["event"]

        if kind == "on_chat_model_stream":
            chunk = event["data"]["chunk"]
            # chunk.content may be a string or a list of content blocks
            content = chunk.content
            if isinstance(content, list):
                # Extract text from content blocks
                text = "".join(
                    block.get("text", "") if isinstance(block, dict) else str(block)
                    for block in content
                )
            else:
                text = content or ""
            if text:
                yield {"type": "chunk", "content": text}

        elif kind == "on_tool_start":
            tool_name = event.get("name", "unknown_tool")
            tool_input = event["data"].get("input", {})
            yield {
                "type": "tool_call",
                "tool": tool_name,
                "args": tool_input,
            }

        elif kind == "on_tool_end":
            tool_name = event.get("name", "unknown_tool")
            output = event["data"].get("output", "")
            result_str = str(output)[:500] if output is not None else ""
            yield {
                "type": "tool_result",
                "tool": tool_name,
                "result": result_str,
            }
