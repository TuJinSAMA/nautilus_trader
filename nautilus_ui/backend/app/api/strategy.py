# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Strategy API endpoints."""

from datetime import datetime
from typing import List
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import get_current_user
from app.database import async_session_maker
from app.models import Strategy, User
from app.services.strategy_validator import validate_strategy
from app.services.strategy_writer import write_strategy_module, delete_strategy_module


router = APIRouter()


class StrategyCreate(BaseModel):
    """Schema for creating a strategy."""

    name: str = Field(..., description="Strategy name", min_length=1, max_length=200)
    description: str = Field(..., description="Strategy description", min_length=1)
    source_code: str = Field(..., description="Python source code for the strategy")
    config_json: dict = Field(default_factory=dict, description="Strategy configuration parameters")


class StrategyResponse(BaseModel):
    """Schema for strategy response."""

    id: str
    user_id: str
    name: str
    description: str
    module_name: str
    class_name: str
    config_class_name: str
    config_json: dict
    source_code: str
    file_path: str
    created_at: datetime
    updated_at: datetime

    class Config:
        from_attributes = True


class StrategyListResponse(BaseModel):
    """Schema for strategy list response."""

    strategies: List[StrategyResponse]
    total: int


class StrategyValidationRequest(BaseModel):
    """Schema for strategy validation request."""

    source_code: str = Field(..., description="Python source code to validate")


class StrategyValidationResponse(BaseModel):
    """Schema for strategy validation response."""

    valid: bool
    error: str = ""
    message: str


@router.post("/", response_model=StrategyResponse, status_code=status.HTTP_201_CREATED)
async def create_strategy(
    strategy_data: StrategyCreate, current_user: User = Depends(get_current_user)
) -> Strategy:
    """Create a new strategy.

    Validates the source code using AST whitelist, writes to file system,
    and saves metadata to database.

    Args:
        strategy_data: Strategy creation data
        current_user: Current authenticated user

    Returns:
        Created strategy

    Raises:
        HTTPException: If validation fails or database error
    """
    validation_result = validate_strategy(strategy_data.source_code)
    if not validation_result.valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Strategy validation failed: {validation_result.error}",
        )

    import ast

    try:
        tree = ast.parse(strategy_data.source_code)

        class_names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name) and base.id == "Strategy":
                        class_names.append(node.name)
                    elif isinstance(base, ast.Attribute) and base.attr == "Strategy":
                        class_names.append(node.name)

        if not class_names:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No Strategy class found in source code",
            )

        strategy_class_name = class_names[0]

        config_class_names = []
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                for base in node.bases:
                    if isinstance(base, ast.Name) and base.id == "StrategyConfig":
                        config_class_names.append(node.name)
                    elif isinstance(base, ast.Attribute) and base.attr == "StrategyConfig":
                        config_class_names.append(node.name)

        config_class_name = (
            config_class_names[0] if config_class_names else f"{strategy_class_name}Config"
        )

    except SyntaxError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Syntax error in source code: {e}",
        )

    module_name = f"strategy_{uuid4().hex[:12]}"

    try:
        file_path, module_import_path = write_strategy_module(
            user_id=current_user.id,
            strategy_name=strategy_data.name,
            source_code=strategy_data.source_code,
            module_name=module_name,
            class_name=strategy_class_name,
            config_class_name=config_class_name,
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to write strategy module: {str(e)}",
        )

    async with async_session_maker() as session:
        strategy = Strategy(
            id=str(uuid4()),
            user_id=current_user.id,
            name=strategy_data.name,
            description=strategy_data.description,
            module_name=module_name,
            class_name=strategy_class_name,
            config_class_name=config_class_name,
            config_json=strategy_data.config_json,
            source_code=strategy_data.source_code,
            file_path=file_path,
        )
        session.add(strategy)
        await session.commit()
        await session.refresh(strategy)

        return strategy


@router.get("/", response_model=StrategyListResponse)
async def list_strategies(current_user: User = Depends(get_current_user)) -> dict:
    """List all strategies for the current user.

    Args:
        current_user: Current authenticated user

    Returns:
        List of strategies and total count
    """
    async with async_session_maker() as session:
        result = await session.execute(
            select(Strategy)
            .where(Strategy.user_id == current_user.id)
            .order_by(Strategy.created_at.desc())
        )
        strategies = result.scalars().all()

        return {
            "strategies": strategies,
            "total": len(strategies),
        }


@router.get("/{strategy_id}", response_model=StrategyResponse)
async def get_strategy(
    strategy_id: str, current_user: User = Depends(get_current_user)
) -> Strategy:
    """Get a strategy by ID.

    Args:
        strategy_id: Strategy ID
        current_user: Current authenticated user

    Returns:
        Strategy details

    Raises:
        HTTPException: If strategy not found or access denied
    """
    async with async_session_maker() as session:
        result = await session.execute(
            select(Strategy).where(Strategy.id == strategy_id, Strategy.user_id == current_user.id)
        )
        strategy = result.scalar_one_or_none()

        if not strategy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Strategy {strategy_id} not found",
            )

        return strategy


@router.put("/{strategy_id}", response_model=StrategyResponse)
async def update_strategy(
    strategy_id: str, strategy_data: StrategyCreate, current_user: User = Depends(get_current_user)
) -> Strategy:
    """Update a strategy.

    Validates new source code and updates both file system and database.

    Args:
        strategy_id: Strategy ID
        strategy_data: Strategy update data
        current_user: Current authenticated user

    Returns:
        Updated strategy

    Raises:
        HTTPException: If validation fails, strategy not found, or access denied
    """
    validation_result = validate_strategy(strategy_data.source_code)
    if not validation_result.valid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Strategy validation failed: {validation_result.error}",
        )

    async with async_session_maker() as session:
        result = await session.execute(
            select(Strategy).where(Strategy.id == strategy_id, Strategy.user_id == current_user.id)
        )
        strategy = result.scalar_one_or_none()

        if not strategy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Strategy {strategy_id} not found",
            )

        module_name = strategy.module_name
        import ast

        try:
            tree = ast.parse(strategy_data.source_code)
            class_names = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    for base in node.bases:
                        if isinstance(base, ast.Name) and base.id == "Strategy":
                            class_names.append(node.name)
                        elif isinstance(base, ast.Attribute) and base.attr == "Strategy":
                            class_names.append(node.name)

            if not class_names:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="No Strategy class found in source code",
                )

            strategy_class_name = class_names[0]

            config_class_names = []
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    for base in node.bases:
                        if isinstance(base, ast.Name) and base.id == "StrategyConfig":
                            config_class_names.append(node.name)
                        elif isinstance(base, ast.Attribute) and base.attr == "StrategyConfig":
                            config_class_names.append(node.name)

            config_class_name = (
                config_class_names[0] if config_class_names else strategy.config_class_name
            )

        except SyntaxError as e:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Syntax error in source code: {e}",
            )

        try:
            file_path, module_import_path = write_strategy_module(
                user_id=current_user.id,
                strategy_name=strategy_data.name,
                source_code=strategy_data.source_code,
                module_name=module_name,
                class_name=strategy_class_name,
                config_class_name=config_class_name,
            )
        except Exception as e:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"Failed to write strategy module: {str(e)}",
            )

        strategy.name = strategy_data.name
        strategy.description = strategy_data.description
        strategy.source_code = strategy_data.source_code
        strategy.config_json = strategy_data.config_json
        strategy.class_name = strategy_class_name
        strategy.config_class_name = config_class_name
        strategy.file_path = file_path
        strategy.updated_at = datetime.utcnow()

        await session.commit()
        await session.refresh(strategy)

        return strategy


@router.delete("/{strategy_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_strategy(strategy_id: str, current_user: User = Depends(get_current_user)) -> None:
    """Delete a strategy.

    Removes from database and file system.

    Args:
        strategy_id: Strategy ID
        current_user: Current authenticated user

    Raises:
        HTTPException: If strategy not found or access denied
    """
    async with async_session_maker() as session:
        result = await session.execute(
            select(Strategy).where(Strategy.id == strategy_id, Strategy.user_id == current_user.id)
        )
        strategy = result.scalar_one_or_none()

        if not strategy:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Strategy {strategy_id} not found",
            )

        try:
            delete_strategy_module(user_id=current_user.id, module_name=strategy.module_name)
        except Exception:
            pass

        await session.delete(strategy)
        await session.commit()


@router.post("/validate", response_model=StrategyValidationResponse)
async def validate_strategy_endpoint(
    validation_request: StrategyValidationRequest, current_user: User = Depends(get_current_user)
) -> dict:
    """Validate strategy source code without saving.

    Args:
        validation_request: Strategy validation request
        current_user: Current authenticated user

    Returns:
        Validation result
    """
    result = validate_strategy(validation_request.source_code)

    if result.valid:
        return {
            "valid": True,
            "error": "",
            "message": "✅ Strategy code is valid and safe to execute.",
        }
    else:
        return {
            "valid": False,
            "error": result.error,
            "message": f"❌ Strategy validation failed: {result.error}",
        }
