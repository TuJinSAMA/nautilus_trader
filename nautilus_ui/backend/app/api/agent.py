# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from fastapi import APIRouter

router = APIRouter()


@router.websocket("/chat")
async def chat_endpoint():
    """WebSocket endpoint for chat with AI agent (placeholder)."""
    pass
