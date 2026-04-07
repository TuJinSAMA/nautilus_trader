# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Backtest API endpoints.

POST /api/backtest/                      — start a new backtest
GET  /api/backtest/                      — list user's backtests
GET  /api/backtest/{task_id}             — get status / results
GET  /api/backtest/{task_id}/progress    — SSE real-time progress stream
DELETE /api/backtest/{task_id}           — cancel / delete a backtest
"""

import asyncio
import json
from datetime import datetime
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sse_starlette.sse import EventSourceResponse

from app.config import settings
from app.core.security import get_current_user, get_current_user_from_token
from app.database import async_session_maker
from app.models import BacktestRun, Instrument, Strategy, User
from app.services.backtest_runner import (
    RESULTS_DIR,
    extract_metrics,
    generate_runner_script,
    get_active_task_ids,
    is_task_alive,
    launch_backtest,
    read_progress,
    read_result,
    terminate_task,
)

router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class BacktestStartRequest(BaseModel):
    """Request body for starting a backtest."""

    strategy_id: str = Field(..., description="ID of the strategy to run")
    instrument_id: str = Field(
        ..., description="Instrument ID, e.g. 'BTC/USDT.BINANCE'"
    )
    data_type: str = Field(
        ..., description="Data type: 'bar', 'quote_tick', or 'trade_tick'"
    )
    bar_type: Optional[str] = Field(
        default=None,
        description="Full bar type string for bar data, e.g. 'BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL'",
    )
    start_time: Optional[str] = Field(
        default=None, description="Backtest start time (ISO 8601)"
    )
    end_time: Optional[str] = Field(
        default=None, description="Backtest end time (ISO 8601)"
    )
    starting_balance: str = Field(
        default="1_000_000 USD", description="Starting account balance, e.g. '1_000_000 USD'"
    )


class BacktestStatusResponse(BaseModel):
    """Response body for a backtest run."""

    id: str
    user_id: str
    strategy_id: str
    status: str
    progress: float
    error_message: Optional[str]
    result_file_path: Optional[str]
    total_return: Optional[float]
    sharpe_ratio: Optional[float]
    max_drawdown: Optional[float]
    win_rate: Optional[float]
    total_trades: Optional[int]
    started_at: datetime
    completed_at: Optional[datetime]

    class Config:
        from_attributes = True


class BacktestListResponse(BaseModel):
    """Response body for listing backtests."""

    backtests: list[BacktestStatusResponse]
    total: int


class BacktestStartResponse(BaseModel):
    """Response body when a backtest is successfully started."""

    task_id: str
    message: str


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


async def _update_backtest_run(
    task_id: str,
    **kwargs: Any,
) -> None:
    """Update a BacktestRun record in the DB (called from async context)."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(BacktestRun).where(BacktestRun.id == task_id)
        )
        run = result.scalar_one_or_none()
        if run is None:
            return
        for key, value in kwargs.items():
            setattr(run, key, value)
        await session.commit()


async def _finalize_backtest(task_id: str) -> None:
    """Read result file and persist metrics to DB on completion."""
    result_data = read_result(task_id)
    if result_data is None:
        await _update_backtest_run(
            task_id,
            status="error",
            error_message="Result file not found",
            completed_at=datetime.utcnow(),
        )
        return

    if "error" in result_data:
        await _update_backtest_run(
            task_id,
            status="error",
            error_message=result_data["error"],
            completed_at=datetime.utcnow(),
        )
        return

    metrics = extract_metrics(result_data)
    result_file_path = str(RESULTS_DIR / f"{task_id}.result.json")

    await _update_backtest_run(
        task_id,
        status="done",
        progress=1.0,
        result_file_path=result_file_path,
        total_return=metrics.get("total_return"),
        sharpe_ratio=metrics.get("sharpe_ratio"),
        max_drawdown=metrics.get("max_drawdown"),
        win_rate=metrics.get("win_rate"),
        total_trades=int(metrics["total_trades"]) if metrics.get("total_trades") else None,
        completed_at=datetime.utcnow(),
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.post("/", response_model=BacktestStartResponse, status_code=status.HTTP_201_CREATED)
async def start_backtest(
    request: BacktestStartRequest,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Start a new backtest run in an isolated subprocess.

    Validates strategy and instrument, generates a runner script, spawns
    a child process, creates a ``BacktestRun`` DB record, and returns the
    ``task_id`` for progress polling via SSE.
    """
    # --- validate strategy belongs to user ---
    async with async_session_maker() as session:
        strat_result = await session.execute(
            select(Strategy).where(
                Strategy.id == request.strategy_id,
                Strategy.user_id == current_user.id,
            )
        )
        strategy = strat_result.scalar_one_or_none()
        if strategy is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Strategy {request.strategy_id!r} not found",
            )

        # --- validate instrument belongs to user ---
        inst_result = await session.execute(
            select(Instrument).where(
                Instrument.instrument_id == request.instrument_id,
                Instrument.user_id == current_user.id,
            )
        )
        instrument = inst_result.scalar_one_or_none()
        if instrument is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Instrument {request.instrument_id!r} not found",
            )

    # --- derive venue from instrument_id (format: SYMBOL.VENUE) ---
    parts = request.instrument_id.rsplit(".", 1)
    venue_name = parts[-1] if len(parts) == 2 else request.instrument_id

    # --- catalog path for this user's data ---
    catalog_path = str((
        (lambda p: p.absolute())(
            __import__("pathlib").Path(settings.data_base_dir) / f"user_{current_user.id}"
        )
    ))

    # --- strategies base dir (absolute) ---
    strategies_base_dir = str(
        __import__("pathlib").Path(settings.strategy_base_dir).absolute()
    )

    task_id = str(uuid4())

    # --- generate runner script ---
    runner_script_path = generate_runner_script(
        task_id=task_id,
        user_id=current_user.id,
        strategy_module_name=strategy.module_name,
        strategy_class_name=strategy.class_name,
        strategy_config_class_name=strategy.config_class_name,
        strategy_config_json=strategy.config_json,
        instrument_id=request.instrument_id,
        venue_name=venue_name,
        data_type=request.data_type,
        catalog_path=catalog_path,
        strategies_base_dir=strategies_base_dir,
        starting_balance=request.starting_balance,
        bar_type=request.bar_type,
        start_time=request.start_time,
        end_time=request.end_time,
    )

    # --- create DB record ---
    async with async_session_maker() as session:
        run = BacktestRun(
            id=task_id,
            user_id=current_user.id,
            strategy_id=strategy.id,
            status="pending",
            progress=0.0,
        )
        session.add(run)
        await session.commit()

    # --- launch subprocess ---
    launch_backtest(
        task_id=task_id,
        user_id=current_user.id,
        runner_script_path=runner_script_path,
    )

    # --- mark as running ---
    await _update_backtest_run(task_id, status="running", progress=0.0)

    return {
        "task_id": task_id,
        "message": f"Backtest started. Stream progress at /api/backtest/{task_id}/progress",
    }


@router.get("/", response_model=BacktestListResponse)
async def list_backtests(
    current_user: User = Depends(get_current_user),
) -> dict:
    """List all backtest runs for the current user (newest first)."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(BacktestRun)
            .where(BacktestRun.user_id == current_user.id)
            .order_by(BacktestRun.started_at.desc())
        )
        runs = result.scalars().all()

    return {"backtests": runs, "total": len(runs)}


@router.get("/{task_id}", response_model=BacktestStatusResponse)
async def get_backtest(
    task_id: str,
    current_user: User = Depends(get_current_user),
) -> BacktestRun:
    """Get the current status and results of a backtest run."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(BacktestRun).where(
                BacktestRun.id == task_id,
                BacktestRun.user_id == current_user.id,
            )
        )
        run = result.scalar_one_or_none()

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backtest {task_id!r} not found",
        )

    # Sync in-flight progress from file when the run is still active
    if run.status == "running":
        progress_snapshot = read_progress(task_id)
        if progress_snapshot:
            run.progress = progress_snapshot.get("progress", run.progress)
            file_status = progress_snapshot.get("status", "running")
            if file_status in ("done", "error") and run.status == "running":
                # Subprocess finished but DB not yet updated – finalise now
                await _finalize_backtest(task_id)
                async with async_session_maker() as session:
                    result2 = await session.execute(
                        select(BacktestRun).where(BacktestRun.id == task_id)
                    )
                    run = result2.scalar_one_or_none()

    return run


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_backtest(
    task_id: str,
    current_user: User = Depends(get_current_user),
) -> None:
    """Cancel a running backtest and delete its DB record."""
    async with async_session_maker() as session:
        result = await session.execute(
            select(BacktestRun).where(
                BacktestRun.id == task_id,
                BacktestRun.user_id == current_user.id,
            )
        )
        run = result.scalar_one_or_none()

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backtest {task_id!r} not found",
        )

    terminate_task(task_id)

    async with async_session_maker() as session:
        result2 = await session.execute(
            select(BacktestRun).where(BacktestRun.id == task_id)
        )
        run2 = result2.scalar_one_or_none()
        if run2:
            await session.delete(run2)
            await session.commit()


@router.get("/{task_id}/progress")
async def backtest_progress_sse(
    task_id: str,
    token: str = Query(..., description="JWT access token"),
) -> EventSourceResponse:
    """Server-Sent Events endpoint streaming real-time backtest progress.

    Clients connect here with ``?token=<jwt>`` (standard bearer header cannot
    be set for SSE in browsers).  The stream sends progress objects every 500 ms
    and closes automatically when the backtest finishes or errors.

    Event data format::

        {
            "task_id": "...",
            "progress": 0.0–1.0,
            "message": "...",
            "status": "running" | "done" | "error"
        }
    """
    # Authenticate via query-param token
    user = await get_current_user_from_token(token)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    # Verify ownership
    async with async_session_maker() as session:
        result = await session.execute(
            select(BacktestRun).where(
                BacktestRun.id == task_id,
                BacktestRun.user_id == user.id,
            )
        )
        run = result.scalar_one_or_none()

    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Backtest {task_id!r} not found",
        )

    timeout_seconds = settings.backtest_timeout_seconds

    async def event_generator():
        elapsed = 0.0
        poll_interval = 0.5  # seconds

        while elapsed < timeout_seconds:
            await asyncio.sleep(poll_interval)
            elapsed += poll_interval

            snapshot = read_progress(task_id)

            if snapshot is None:
                # Subprocess hasn't written yet — send heartbeat
                yield {"data": json.dumps({"task_id": task_id, "heartbeat": True})}
                continue

            yield {"data": json.dumps(snapshot)}

            file_status = snapshot.get("status", "running")

            if file_status == "done":
                # Persist metrics to DB before closing the stream
                await _finalize_backtest(task_id)
                return

            if file_status == "error":
                error_msg = snapshot.get("message", "Unknown error")
                await _update_backtest_run(
                    task_id,
                    status="error",
                    error_message=error_msg,
                    completed_at=datetime.utcnow(),
                )
                return

        # Timeout reached
        terminate_task(task_id)
        await _update_backtest_run(
            task_id,
            status="error",
            error_message=f"Backtest timed out after {timeout_seconds}s",
            completed_at=datetime.utcnow(),
        )
        yield {
            "data": json.dumps({
                "task_id": task_id,
                "progress": -1.0,
                "message": f"Timeout after {timeout_seconds}s",
                "status": "error",
            })
        }

    return EventSourceResponse(event_generator())
