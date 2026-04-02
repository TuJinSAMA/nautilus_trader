# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from fastapi import APIRouter

router = APIRouter()


@router.post("/")
async def start_backtest():
    """Start a new backtest (placeholder)."""
    return {"message": "Start backtest endpoint - to be implemented"}


@router.get("/{task_id}")
async def get_backtest_status(task_id: str):
    """Get backtest status/results (placeholder)."""
    return {"message": f"Get backtest {task_id} status endpoint - to be implemented"}


@router.get("/{task_id}/progress")
async def backtest_progress(task_id: str):
    """SSE endpoint for backtest progress (placeholder)."""
    return {"message": f"Backtest {task_id} progress SSE endpoint - to be implemented"}
