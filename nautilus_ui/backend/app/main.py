# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import select

from app.api import agent
from app.api import auth
from app.api import backtest
from app.api import chat
from app.api import instruments
from app.api import public_data
from app.api import strategy
from app.api import upload
from app.database import async_session_maker
from app.models import BacktestRun
from app.services.backtest_runner import read_progress


async def _recover_stale_backtests() -> None:
    """
    On startup, mark any 'running' tasks that were never resolved as errors.

    This handles the common case where the server was restarted while a backtest
    subprocess was in flight.  Since ``_active_tasks`` is in-memory, those
    processes can no longer be monitored — we mark them as errors immediately.
    """
    async with async_session_maker() as session:
        result = await session.execute(
            select(BacktestRun).where(BacktestRun.status == "running")
        )
        stale_runs = result.scalars().all()

        if not stale_runs:
            return

        now = datetime.utcnow()
        for run in stale_runs:
            # If the subprocess wrote a progress file, check its content.
            snapshot = read_progress(run.id)
            file_status = snapshot.get("status") if snapshot else None

            if file_status == "done":
                # Subprocess finished — will be finalised on next GET request
                continue
            if file_status == "error":
                error_msg = snapshot.get("message", "Unknown error") if snapshot else "Unknown error"
            else:
                error_msg = (
                    "Backtest subprocess was lost on server restart. "
                    "Please re-run the backtest."
                )

            run.status = "error"
            run.error_message = error_msg
            run.completed_at = now

        await session.commit()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await _recover_stale_backtests()
    yield


app = FastAPI(
    lifespan=lifespan,
    title="NautilusTrader UI API",
    description="Backend API for NautilusTrader Web UI",
    version="1.0.0",
)

# CORS middleware for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://localhost:5174"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth.router, prefix="/api/auth", tags=["authentication"])
app.include_router(agent.router, prefix="/ws", tags=["agent"])
app.include_router(chat.router, prefix="/api/chat", tags=["chat"])
app.include_router(upload.router, prefix="/api/upload", tags=["upload"])
app.include_router(instruments.router, prefix="/api/instruments", tags=["instruments"])
app.include_router(strategy.router, prefix="/api/strategy", tags=["strategy"])
app.include_router(backtest.router, prefix="/api/backtest", tags=["backtest"])
app.include_router(public_data.router, prefix="/api/public", tags=["public-data"])


@app.get("/")
async def root() -> dict:
    """Root endpoint."""
    return {"message": "NautilusTrader UI API", "version": "1.0.0"}


@app.get("/health")
async def health() -> dict:
    """Health check endpoint."""
    return {"status": "healthy"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        # Exclude generated runner/result files from hot-reload triggers.
        # WatchFiles would otherwise restart the server every time a backtest
        # runner script is written, breaking in-flight SSE connections.
        reload_excludes=["runners/*", "results/*", "strategies/*"],
    )
