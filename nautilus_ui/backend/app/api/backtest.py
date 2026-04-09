# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""
Backtest API endpoints.

POST /api/backtest/                      — start a new backtest
GET  /api/backtest/                      — list user's backtests
GET  /api/backtest/{task_id}             — get status / results
GET  /api/backtest/{task_id}/progress    — SSE real-time progress stream
DELETE /api/backtest/{task_id}           — cancel / delete a backtest
"""

import asyncio
import json
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter
from fastapi import Depends
from fastapi import HTTPException
from fastapi import Query
from fastapi import status
from pydantic import BaseModel
from pydantic import Field
from sqlalchemy import select
from sse_starlette.sse import EventSourceResponse

from app.config import settings
from app.core.security import get_current_user
from app.core.security import get_current_user_from_token
from app.database import async_session_maker
from app.models import BacktestRun
from app.models import Instrument
from app.models import SharedDataset
from app.models import Strategy
from app.models import User
from app.services.backtest_runner import RESULTS_DIR
from app.services.backtest_runner import extract_metrics
from app.services.backtest_runner import generate_runner_script
from app.services.backtest_runner import launch_backtest
from app.services.backtest_runner import read_progress
from app.services.backtest_runner import read_result
from app.services.backtest_runner import terminate_task


router = APIRouter()


# ---------------------------------------------------------------------------
# Request / Response schemas
# ---------------------------------------------------------------------------


class BacktestStartRequest(BaseModel):
    """Request body for starting a backtest."""

    strategy_id: str = Field(..., description="ID of the strategy to run")
    instrument_id: str = Field(..., description="Instrument ID, e.g. 'BTC/USDT.BINANCE'")
    data_type: str = Field(..., description="Data type: 'bar', 'quote_tick', or 'trade_tick'")
    bar_type: str | None = Field(
        default=None,
        description="Full bar type string for bar data, e.g. 'BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL'",
    )
    start_time: str | None = Field(default=None, description="Backtest start time (ISO 8601)")
    end_time: str | None = Field(default=None, description="Backtest end time (ISO 8601)")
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
    error_message: str | None
    result_file_path: str | None
    total_return: float | None
    sharpe_ratio: float | None
    max_drawdown: float | None
    win_rate: float | None
    total_trades: int | None
    started_at: datetime
    completed_at: datetime | None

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


class AvailableDataResponse(BaseModel):
    """Response body for available backtest datasets."""

    bar: list[str]
    quote_tick: bool
    trade_tick: bool


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _is_progress_stale(snapshot: dict) -> bool:
    """
    Return True if the progress timestamp is older than the backtest timeout.

    A stale snapshot means the subprocess stopped updating — either it crashed
    without writing an error file (e.g. a Rust panic / segfault) or the server
    was restarted and lost track of the process.
    """
    ts_str = snapshot.get("timestamp")
    if not ts_str:
        return False
    try:
        ts = datetime.fromisoformat(ts_str)
        age_seconds = (datetime.utcnow() - ts).total_seconds()
        return age_seconds > settings.backtest_timeout_seconds
    except Exception:
        return False


async def _mark_stale_as_error(task_id: str) -> None:
    """Mark a task whose subprocess has silently died as error in the DB."""
    await _update_backtest_run(
        task_id,
        status="error",
        error_message=(
            "Backtest subprocess stopped responding. "
            "It may have crashed (e.g. Rust panic or OOM). "
            "Check server logs for details."
        ),
        completed_at=datetime.utcnow(),
    )


async def _update_backtest_run(
    task_id: str,
    **kwargs: Any,
) -> None:
    """Update a BacktestRun record in the DB (called from async context)."""
    async with async_session_maker() as session:
        result = await session.execute(select(BacktestRun).where(BacktestRun.id == task_id))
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
    """
    Start a new backtest run in an isolated subprocess.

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

        # --- check strategy file exists on disk ---
        if not Path(strategy.file_path).exists():
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Strategy file not found on disk: {strategy.file_path!r}. "
                    "Re-save the strategy."
                ),
            )

        # --- determine catalog path: shared dataset takes priority over private ---
        # First, check if there is a shared dataset for this instrument + data_type.
        # The instrument_id in the request may be a specific contract (e.g. IF2409.CFFEX)
        # while SharedDataset may be keyed on a generic id (e.g. IF.CFFEX).  We check
        # both the exact match and a venue-level match (SYMBOL prefix stripped to root).
        parts_req = request.instrument_id.rsplit(".", 1)
        venue_from_req = parts_req[-1] if len(parts_req) == 2 else request.instrument_id

        # Look up shared dataset by venue only (data_type in the catalog may differ from
        # what the user selected, e.g. raw "trade_tick" converted to "quote_tick").
        dataset_result = await session.execute(
            select(SharedDataset).where(
                SharedDataset.venue == venue_from_req,
            )
        )
        dataset = dataset_result.scalar_one_or_none()

        if dataset is not None:
            # Use shared catalog; catalog_path is already absolute from the conversion script
            catalog_path = str(Path(dataset.catalog_path).absolute())
            # Resolve instrument metadata: prefer exact match, then public by venue,
            # then fall back to the user's own private instrument.
            inst_result = await session.execute(
                select(Instrument).where(
                    Instrument.instrument_id == request.instrument_id,
                    Instrument.user_id == current_user.id,
                )
            )
            instrument = inst_result.scalar_one_or_none()

            if instrument is None:
                inst_result = await session.execute(
                    select(Instrument).where(
                        Instrument.is_public.is_(True),
                        Instrument.venue == venue_from_req,
                    )
                )
                instrument = inst_result.scalar_one_or_none()

            if instrument is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"Instrument {request.instrument_id!r} not found. "
                        f"Please create it first via the Instrument page or chat agent."
                    ),
                )
        else:
            # No shared dataset — fall back to user's private data directory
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
            catalog_path = str(
                Path(settings.data_base_dir).absolute() / f"user_{current_user.id}"
            )

    # --- derive venue from instrument_id (format: SYMBOL.VENUE) ---
    venue_name = venue_from_req

    # When using a shared dataset the actual catalog data_type may differ from what
    # the user requested (e.g. user picks "trade_tick" but catalog stores "quote_tick").
    # Use the dataset's data_type so BacktestDataConfig loads the right data class.
    effective_data_type = dataset.data_type if dataset is not None else request.data_type

    # --- strategies base dir (absolute) ---
    strategies_base_dir = str(Path(settings.strategy_base_dir).absolute())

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
        data_type=effective_data_type,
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

    # Detect and fix any stale/crashed running tasks
    for run in runs:
        if run.status != "running":
            continue
        progress_snapshot = read_progress(run.id)
        if progress_snapshot:
            file_status = progress_snapshot.get("status", "running")
            if file_status in ("done", "error"):
                await _finalize_backtest(run.id)
            elif _is_progress_stale(progress_snapshot):
                await _mark_stale_as_error(run.id)
        else:
            started_age = (datetime.utcnow() - run.started_at).total_seconds()
            if started_age > settings.backtest_timeout_seconds:
                await _mark_stale_as_error(run.id)

    # Re-fetch after potential status updates
    async with async_session_maker() as session:
        result2 = await session.execute(
            select(BacktestRun)
            .where(BacktestRun.user_id == current_user.id)
            .order_by(BacktestRun.started_at.desc())
        )
        runs = result2.scalars().all()

    return {"backtests": runs, "total": len(runs)}


@router.get("/available-data", response_model=AvailableDataResponse)
async def get_available_data(
    instrument_id: str,
    current_user: User = Depends(get_current_user),
) -> dict:
    """Get all available datasets (shared and user) for a specific instrument."""
    bar_types: set[str] = set()
    has_quote_tick = False
    has_trade_tick = False

    # Derive venue from instrument_id for shared dataset lookup
    _parts = instrument_id.rsplit(".", 1)
    venue_key = _parts[-1] if len(_parts) == 2 else instrument_id

    async with async_session_maker() as session:
        # Check SharedDataset (public data) — match by venue so that specific
        # contract IDs (e.g. IF2409.CFFEX) also surface the shared IF dataset.
        result = await session.execute(
            select(SharedDataset).where(
                (SharedDataset.instrument_id == instrument_id)
                | (SharedDataset.venue == venue_key)
            )
        )
        shared_datasets = result.scalars().all()

        for ds in shared_datasets:
            if ds.data_type == "bar" and ds.bar_spec:
                full_bar_type = f"{instrument_id}-{ds.bar_spec}"
                if not ds.bar_spec.startswith(f"{instrument_id}-"):
                    bar_types.add(full_bar_type)
                else:
                    bar_types.add(ds.bar_spec)
            elif ds.data_type == "quote_tick":
                has_quote_tick = True
            elif ds.data_type == "trade_tick":
                has_trade_tick = True

    # Scan User Private Data
    from app.config import settings

    user_data_dir = Path(settings.data_base_dir).absolute() / f"user_{current_user.id}"

    if user_data_dir.exists():
        bar_dir = user_data_dir / "bar"
        if bar_dir.exists():
            for child in bar_dir.iterdir():
                if child.is_dir() and child.name.startswith(instrument_id):
                    # Check if actually contains parquet
                    if any(child.glob("*.parquet")):
                        bar_types.add(child.name)

        quote_tick_dir = user_data_dir / "quote_tick" / instrument_id
        if quote_tick_dir.exists() and any(quote_tick_dir.glob("*.parquet")):
            has_quote_tick = True

        trade_tick_dir = user_data_dir / "trade_tick" / instrument_id
        if trade_tick_dir.exists() and any(trade_tick_dir.glob("*.parquet")):
            has_trade_tick = True

    # Sort descending, so 1-MINUTE is usually preferred but doesn't matter, just sorted
    return {
        "bar": sorted(list(bar_types)),
        "quote_tick": has_quote_tick,
        "trade_tick": has_trade_tick,
    }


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
            if file_status in ("done", "error"):
                # Subprocess finished but DB not yet updated - finalise now
                await _finalize_backtest(task_id)
                async with async_session_maker() as session:
                    result2 = await session.execute(
                        select(BacktestRun).where(BacktestRun.id == task_id)
                    )
                    run = result2.scalar_one_or_none()
            elif _is_progress_stale(progress_snapshot):
                # Subprocess stopped updating — it likely crashed silently
                await _mark_stale_as_error(task_id)
                async with async_session_maker() as session:
                    result2 = await session.execute(
                        select(BacktestRun).where(BacktestRun.id == task_id)
                    )
                    run = result2.scalar_one_or_none()
        else:
            # No progress file and no result file — subprocess crashed before
            # writing anything. Mark as error if the run is old enough.
            started_age = (datetime.utcnow() - run.started_at).total_seconds()
            if started_age > settings.backtest_timeout_seconds:
                await _mark_stale_as_error(task_id)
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
        result2 = await session.execute(select(BacktestRun).where(BacktestRun.id == task_id))
        run2 = result2.scalar_one_or_none()
        if run2:
            await session.delete(run2)
            await session.commit()


@router.get("/{task_id}/progress")
async def backtest_progress_sse(
    task_id: str,
    token: str = Query(..., description="JWT access token"),
) -> EventSourceResponse:
    """
    Server-Sent Events endpoint streaming real-time backtest progress.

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
                # Shield DB write from SSE cancel scope so the connection
                # is not left in a broken state in the pool.
                try:
                    await asyncio.shield(_finalize_backtest(task_id))
                except asyncio.CancelledError:
                    pass
                return

            if file_status == "error":
                error_msg = snapshot.get("message", "Unknown error")
                try:
                    await asyncio.shield(
                        _update_backtest_run(
                            task_id,
                            status="error",
                            error_message=error_msg,
                            completed_at=datetime.utcnow(),
                        )
                    )
                except asyncio.CancelledError:
                    pass
                return

        # Timeout reached
        terminate_task(task_id)
        try:
            await asyncio.shield(
                _update_backtest_run(
                    task_id,
                    status="error",
                    error_message=f"Backtest timed out after {timeout_seconds}s",
                    completed_at=datetime.utcnow(),
                )
            )
        except asyncio.CancelledError:
            pass
        yield {
            "data": json.dumps(
                {
                    "task_id": task_id,
                    "progress": -1.0,
                    "message": f"Timeout after {timeout_seconds}s",
                    "status": "error",
                }
            )
        }

    return EventSourceResponse(event_generator())
