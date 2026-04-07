# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""WebSocket chat endpoint for AI agent interaction."""

import json
from datetime import datetime
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.websocket import manager
from app.database import async_session_maker
from app.models import ChatMessage, User
from app.services.agent.graph import run_agent


router = APIRouter()


class ChatMessageResponse(BaseModel):
    """Schema for chat message response."""

    id: str
    role: str
    content: str
    tool_calls: Optional[dict]
    created_at: datetime

    class Config:
        from_attributes = True


class ChatHistoryResponse(BaseModel):
    """Schema for chat history response."""

    messages: list[ChatMessageResponse]
    total: int


@router.get("/history", response_model=ChatHistoryResponse)
async def get_chat_history(
    limit: int = 50,
    offset: int = 0,
    token: str = Query(...),
) -> dict:
    """Get chat history for the current user.

    Args:
        limit: Number of messages to return (max 100)
        offset: Offset for pagination
        token: JWT authentication token

    Returns:
        List of chat messages ordered by creation time
    """
    user = await get_user_from_token(token)
    if not user:
        from fastapi import HTTPException, status as http_status

        raise HTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    limit = min(limit, 100)

    async with async_session_maker() as session:
        count_result = await session.execute(
            select(ChatMessage).where(ChatMessage.user_id == user.id)
        )
        total = len(count_result.scalars().all())

        result = await session.execute(
            select(ChatMessage)
            .where(ChatMessage.user_id == user.id)
            .order_by(ChatMessage.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        messages = result.scalars().all()

        return {
            "messages": messages,
            "total": total,
        }


async def get_user_from_token(token: str) -> Optional[User]:
    """Get user from JWT token.

    Args:
        token: JWT token

    Returns:
        User if valid, None otherwise
    """
    from app.core.security import decode_access_token

    try:
        payload = decode_access_token(token)
        if not payload:
            return None

        user_id = payload.get("sub")
        if not user_id:
            return None

        async with async_session_maker() as session:
            result = await session.execute(select(User).where(User.id == user_id))
            user = result.scalar_one_or_none()
            return user

    except Exception:
        return None


@router.websocket("/chat")
async def chat_endpoint(
    websocket: WebSocket,
    token: str = Query(...),
):
    """WebSocket endpoint for chat with AI agent.

    This endpoint provides a streaming chat interface for the trading agent.
    Messages are streamed in both directions (user -> agent, agent -> user).

    Protocol:
        Client -> Server: {"type": "message", "content": "user message"}
        Server -> Client: {"type": "chunk", "content": "partial response"}
        Server -> Client: {"type": "tool_call", "tool": "name", "args": {...}}
        Server -> Client: {"type": "tool_result", "tool": "name", "result": "..."}
        Server -> Client: {"type": "complete", "content": "full response"}

    Args:
        websocket: WebSocket connection
        token: JWT authentication token
    """
    user = await get_user_from_token(token)
    if not user:
        await websocket.close(code=4001, reason="Invalid authentication token")
        return

    await manager.connect(websocket, user.id)

    try:
        while True:
            data = await websocket.receive_text()

            try:
                message_data = json.loads(data)
            except json.JSONDecodeError:
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "error",
                            "content": "Invalid JSON format",
                        }
                    )
                )
                continue

            if message_data.get("type") != "message":
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "error",
                            "content": "Message type must be 'message'",
                        }
                    )
                )
                continue

            user_message = message_data.get("content", "").strip()
            if not user_message:
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "error",
                            "content": "Message content cannot be empty",
                        }
                    )
                )
                continue

            await save_chat_message(user.id, "user", user_message)

            try:
                result = await run_agent(user_id=user.id, message=user_message)

                assistant_message = result.get("messages", [])[-1]

                if hasattr(assistant_message, "content"):
                    response_content = assistant_message.content
                else:
                    response_content = str(assistant_message)

                intermediate_messages = result.get("messages", [])[:-1]
                for msg in intermediate_messages:
                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                        for tool_call in msg.tool_calls:
                            await websocket.send_text(
                                json.dumps(
                                    {
                                        "type": "tool_call",
                                        "tool": tool_call.get("name"),
                                        "args": tool_call.get("args"),
                                    }
                                )
                            )

                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "chunk",
                            "content": response_content,
                        }
                    )
                )

                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "complete",
                            "content": response_content,
                        }
                    )
                )

                await save_chat_message(user.id, "assistant", response_content)

            except Exception as e:
                error_message = f"Agent error: {str(e)}"
                await websocket.send_text(
                    json.dumps(
                        {
                            "type": "error",
                            "content": error_message,
                        }
                    )
                )

    except WebSocketDisconnect:
        manager.disconnect(websocket, user.id)
    except Exception as e:
        manager.disconnect(websocket, user.id)
        await websocket.close(code=1011, reason=f"Internal error: {str(e)}")


async def save_chat_message(
    user_id: str, role: str, content: str, tool_calls: Optional[dict] = None
) -> None:
    """Save a chat message to the database.

    Args:
        user_id: User ID
        role: Message role (user, assistant, tool)
        content: Message content
        tool_calls: Optional tool call information
    """
    async with async_session_maker() as session:
        message = ChatMessage(
            id=str(uuid4()),
            user_id=user_id,
            role=role,
            content=content,
            tool_calls=tool_calls,
            created_at=datetime.utcnow(),
        )
        session.add(message)
        await session.commit()
