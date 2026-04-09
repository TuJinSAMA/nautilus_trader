# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""WebSocket chat endpoint for AI agent interaction."""

import asyncio
import json
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter
from fastapi import Query
from fastapi import WebSocket
from fastapi import WebSocketDisconnect
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.core.websocket import manager
from app.database import async_session_maker
from app.models import ChatMessage
from app.models import ChatSession
from app.models import User
from app.services.agent.graph import run_agent
from app.services.agent.title_generator import generate_session_title


router = APIRouter()


async def get_user_from_token(token: str) -> User | None:
    """
    Get user from JWT token.

    Args:
        token: JWT token

    Returns:
        User if valid, None otherwise
    """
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


async def get_or_create_session(
    session: AsyncSession, user_id: str, session_id: str | None
) -> ChatSession:
    """
    Get existing session or create a new one.

    Args:
        session: Database session
        user_id: User ID
        session_id: Optional session ID (None to create new)

    Returns:
        ChatSession instance
    """
    if session_id:
        result = await session.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user_id,
                ChatSession.is_deleted == False,
            )
        )
        existing = result.scalar_one_or_none()
        if existing:
            return existing

    new_session = ChatSession(
        id=str(uuid4()),
        user_id=user_id,
        title="New Chat",
        is_deleted=False,
        created_at=datetime.utcnow(),
        updated_at=datetime.utcnow(),
    )
    session.add(new_session)
    await session.flush()
    return new_session


async def get_session_history(session: AsyncSession, session_id: str) -> list[ChatMessage]:
    """
    Get all messages for a session.

    Args:
        session: Database session
        session_id: Session ID

    Returns:
        List of ChatMessage objects
    """
    result = await session.execute(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at.asc())
    )
    return list(result.scalars().all())


async def save_chat_message(
    session: AsyncSession,
    session_id: str,
    user_id: str,
    role: str,
    content: str,
    tool_calls: dict | None = None,
) -> ChatMessage:
    """
    Save a chat message to the database.

    Args:
        session: Database session
        session_id: Session ID
        user_id: User ID
        role: Message role (user, assistant, tool)
        content: Message content
        tool_calls: Optional tool call information

    Returns:
        Saved ChatMessage instance
    """
    message = ChatMessage(
        id=str(uuid4()),
        session_id=session_id,
        role=role,
        content=content,
        tool_calls=tool_calls,
        created_at=datetime.utcnow(),
    )
    session.add(message)
    return message


async def update_session_timestamp(session: AsyncSession, session_id: str) -> None:
    """
    Update session's updated_at timestamp.

    Args:
        session: Database session
        session_id: Session ID
    """
    result = await session.execute(select(ChatSession).where(ChatSession.id == session_id))
    chat_session = result.scalar_one_or_none()
    if chat_session:
        chat_session.updated_at = datetime.utcnow()


@router.websocket("/chat/{session_id}")
async def chat_endpoint(
    websocket: WebSocket,
    session_id: str,
    token: str = Query(...),
):
    """
    WebSocket endpoint for chat with AI agent.

    This endpoint provides a streaming chat interface for the trading agent.
    Messages are streamed in both directions (user -> agent, agent -> user).

    Protocol:
        Client -> Server: {"type": "message", "content": "user message"}
        Server -> Client: {"type": "chunk", "content": "partial response"}
        Server -> Client: {"type": "tool_call", "tool": "name", "args": {...}}
        Server -> Client: {"type": "tool_result", "tool": "name", "result": "..."}
        Server -> Client: {"type": "complete", "content": "full response", "session_id": "..."}
        Server -> Client: {"type": "error", "content": "error message"}

    Args:
        websocket: WebSocket connection
        session_id: Session ID (or "new" to create a new session)
        token: JWT authentication token
    """
    user = await get_user_from_token(token)
    if not user:
        await websocket.close(code=4001, reason="Invalid authentication token")
        return

    await manager.connect(websocket, user.id)

    current_session_id = None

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

            async with async_session_maker() as db_session:
                effective_session_id = (
                    None if session_id == "new" else (current_session_id or session_id)
                )

                chat_session = await get_or_create_session(
                    db_session, user.id, effective_session_id
                )
                current_session_id = chat_session.id

                if effective_session_id is None:
                    current_session_id = chat_session.id
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "session_created",
                                "session_id": current_session_id,
                            }
                        )
                    )

                history = await get_session_history(db_session, chat_session.id)

                await save_chat_message(
                    db_session,
                    chat_session.id,
                    user.id,
                    "user",
                    user_message,
                )

                if len(history) == 0:
                    asyncio.create_task(
                        generate_and_update_title(user.id, chat_session.id, user_message)
                    )

                try:
                    full_content = ""

                    async with asyncio.timeout(120):
                        async for event in run_agent(
                            user_id=user.id,
                            session_id=chat_session.id,
                            message=user_message,
                            history=history,
                        ):
                            await websocket.send_text(json.dumps(event))
                            if event["type"] == "chunk":
                                full_content += event["content"]

                    await save_chat_message(
                        db_session,
                        chat_session.id,
                        user.id,
                        "assistant",
                        full_content,
                    )

                    await update_session_timestamp(db_session, chat_session.id)
                    await db_session.commit()

                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "complete",
                                "content": full_content,
                                "session_id": current_session_id,
                            }
                        )
                    )

                except TimeoutError:
                    await db_session.rollback()
                    await websocket.send_text(
                        json.dumps(
                            {
                                "type": "error",
                                "content": "Agent timed out after 120 seconds. Please try again.",
                            }
                        )
                    )
                except Exception as e:
                    await db_session.rollback()
                    error_message = f"Agent error: {e!s}"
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
        await websocket.close(code=1011, reason=f"Internal error: {e!s}")


async def generate_and_update_title(user_id: str, session_id: str, first_message: str) -> None:
    """
    Generate and update session title asynchronously.

    Args:
        user_id: User ID
        session_id: Session ID
        first_message: First message content
    """
    try:
        title = await generate_session_title(first_message)
        async with async_session_maker() as session:
            result = await session.execute(select(ChatSession).where(ChatSession.id == session_id))
            chat_session = result.scalar_one_or_none()
            if chat_session:
                chat_session.title = title
                await session.commit()
    except Exception:
        pass
