# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""LangGraph agent compilation and execution."""

from langgraph.prebuilt import create_react_agent

from app.services.agent.tools import AGENT_TOOLS
from app.services.openrouter_client import openrouter_client


def create_trading_agent():
    """Create a ReAct agent with trading tools.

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


async def run_agent(user_id: str, message: str):
    """Run the trading agent with a user message.

    Args:
        user_id: The user ID making the request
        message: The user's message

    Returns:
        Agent response
    """
    from app.services.agent.prompts import SYSTEM_PROMPT
    from app.services.agent.state import AgentState

    # Prepare initial state
    initial_state = {
        "messages": [("user", message)],
        "context": {"user_id": user_id},
    }

    # Run the agent
    result = await trading_agent.ainvoke(initial_state)

    return result
