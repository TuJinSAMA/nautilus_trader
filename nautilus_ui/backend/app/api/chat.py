# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Chat session REST API endpoints."""

from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter
from fastapi import HTTPException
from fastapi import status
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy import select

from app.core.security import decode_access_token
from app.database import async_session_maker
from app.models import ChatMessage
from app.models import ChatSession
from app.models import User


router = APIRouter()


class ChatSessionResponse(BaseModel):
    """Schema for chat session response."""

    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int = 0

    class Config:
        from_attributes = True


class ChatSessionListResponse(BaseModel):
    """Schema for chat session list response."""

    sessions: list[ChatSessionResponse]
    total: int


class ChatSessionCreate(BaseModel):
    """Schema for creating a new session."""

    title: str | None = None


class ChatSessionUpdate(BaseModel):
    """Schema for updating a session."""

    title: str


class ChatMessageResponse(BaseModel):
    """Schema for chat message response."""

    id: str
    role: str
    content: str
    tool_calls: dict | None
    created_at: datetime

    class Config:
        from_attributes = True


class ChatHistoryResponse(BaseModel):
    """Schema for chat history response."""

    messages: list[ChatMessageResponse]
    total: int


async def get_current_user(token: str) -> User:
    """Get current user from JWT token."""
    payload = decode_access_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
        )

    async with async_session_maker() as session:
        result = await session.execute(select(User).where(User.id == user_id))
        user = result.scalar_one_or_none()
        if not user:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="User not found",
            )
        return user


@router.get("/sessions", response_model=ChatSessionListResponse)
async def list_sessions(
    token: str,
    include_deleted: bool = False,
) -> dict:
    """
    List all chat sessions for the current user.

    Args:
        token: JWT authentication token
        include_deleted: Whether to include soft-deleted sessions

    Returns:
        List of chat sessions ordered by last update time
    """
    user = await get_current_user(token)

    async with async_session_maker() as session:
        query = select(ChatSession).where(ChatSession.user_id == user.id)

        if not include_deleted:
            query = query.where(ChatSession.is_deleted == False)

        query = query.order_by(ChatSession.updated_at.desc())

        count_query = select(func.count()).select_from(query.subquery())
        total = (await session.execute(count_query)).scalar()

        result = await session.execute(query)
        sessions = result.scalars().all()

        session_ids = [s.id for s in sessions]
        if session_ids:
            count_result = await session.execute(
                select(ChatMessage.session_id, func.count(ChatMessage.id))
                .where(ChatMessage.session_id.in_(session_ids))
                .group_by(ChatMessage.session_id)
            )
            message_counts = dict(count_result.all())
        else:
            message_counts = {}

        return {
            "sessions": [
                ChatSessionResponse(
                    id=s.id,
                    title=s.title,
                    created_at=s.created_at,
                    updated_at=s.updated_at,
                    message_count=message_counts.get(s.id, 0),
                )
                for s in sessions
            ],
            "total": total,
        }


@router.post("/sessions", response_model=ChatSessionResponse)
async def create_session(
    token: str,
    data: ChatSessionCreate | None = None,
) -> dict:
    """
    Create a new chat session.

    Args:
        token: JWT authentication token
        data: Optional session creation data

    Returns:
        Newly created chat session
    """
    user = await get_current_user(token)

    async with async_session_maker() as session:
        new_session = ChatSession(
            id=str(uuid4()),
            user_id=user.id,
            title=data.title if data and data.title else "New Chat",
            is_deleted=False,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )
        session.add(new_session)
        await session.commit()
        await session.refresh(new_session)

        return ChatSessionResponse(
            id=new_session.id,
            title=new_session.title,
            created_at=new_session.created_at,
            updated_at=new_session.updated_at,
            message_count=0,
        )


@router.get("/sessions/{session_id}", response_model=ChatSessionResponse)
async def get_session(
    session_id: str,
    token: str,
) -> dict:
    """
    Get a specific chat session.

    Args:
        session_id: Session ID
        token: JWT authentication token

    Returns:
        Chat session details
    """
    user = await get_current_user(token)

    async with async_session_maker() as session:
        result = await session.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user.id,
                ChatSession.is_deleted == False,
            )
        )
        chat_session = result.scalar_one_or_none()

        if not chat_session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        count_result = await session.execute(
            select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id)
        )
        message_count = count_result.scalar()

        return ChatSessionResponse(
            id=chat_session.id,
            title=chat_session.title,
            created_at=chat_session.created_at,
            updated_at=chat_session.updated_at,
            message_count=message_count,
        )


@router.patch("/sessions/{session_id}/title", response_model=ChatSessionResponse)
async def update_session_title(
    session_id: str,
    token: str,
    data: ChatSessionUpdate,
) -> dict:
    """
    Update a session's title.

    Args:
        session_id: Session ID
        token: JWT authentication token
        data: New title data

    Returns:
        Updated chat session
    """
    user = await get_current_user(token)

    async with async_session_maker() as session:
        result = await session.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user.id,
                ChatSession.is_deleted == False,
            )
        )
        chat_session = result.scalar_one_or_none()

        if not chat_session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        chat_session.title = data.title
        chat_session.updated_at = datetime.utcnow()
        await session.commit()

        return ChatSessionResponse(
            id=chat_session.id,
            title=chat_session.title,
            created_at=chat_session.created_at,
            updated_at=chat_session.updated_at,
            message_count=0,
        )


@router.delete("/sessions/{session_id}")
async def delete_session(
    session_id: str,
    token: str,
) -> dict:
    """
    Soft delete a chat session.

    Args:
        session_id: Session ID
        token: JWT authentication token

    Returns:
        Success message
    """
    user = await get_current_user(token)

    async with async_session_maker() as session:
        result = await session.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user.id,
            )
        )
        chat_session = result.scalar_one_or_none()

        if not chat_session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        chat_session.is_deleted = True
        chat_session.updated_at = datetime.utcnow()
        await session.commit()

        return {"message": "Session deleted successfully"}


@router.get("/sessions/{session_id}/messages", response_model=ChatHistoryResponse)
async def get_session_messages(
    session_id: str,
    token: str,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    """
    Get messages for a specific session.

    Args:
        session_id: Session ID
        token: JWT authentication token
        limit: Maximum number of messages to return
        offset: Offset for pagination

    Returns:
        List of messages in the session
    """
    user = await get_current_user(token)

    async with async_session_maker() as session:
        session_result = await session.execute(
            select(ChatSession).where(
                ChatSession.id == session_id,
                ChatSession.user_id == user.id,
                ChatSession.is_deleted == False,
            )
        )
        if not session_result.scalar_one_or_none():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found",
            )

        limit = min(limit, 100)

        count_result = await session.execute(
            select(func.count(ChatMessage.id)).where(ChatMessage.session_id == session_id)
        )
        total = count_result.scalar()

        result = await session.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        messages = result.scalars().all()

        return {
            "messages": messages,
            "total": total,
        }
