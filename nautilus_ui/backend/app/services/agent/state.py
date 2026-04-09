# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Agent state schema for LangGraph."""

from operator import add
from typing import Annotated

from pydantic import BaseModel


class AgentState(BaseModel):
    """
    State schema for the trading agent.

    This schema defines the structure of the agent's state that persists
    across the conversation and tool calls.
    """

    messages: Annotated[list, add] = []
    context: dict = {}

    class Config:
        """Pydantic config."""

        arbitrary_types_allowed = True
