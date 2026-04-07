# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, agent, upload, instruments, strategy, backtest
from app.config import settings

app = FastAPI(
    title="NautilusTrader UI API",
    description="Backend API for NautilusTrader Web UI",
    version="1.0.0",
)

# CORS middleware for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173", "http://localhost:5174"],  # React dev servers
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(auth.router, prefix="/api/auth", tags=["authentication"])
app.include_router(agent.router, prefix="/ws", tags=["agent"])
app.include_router(upload.router, prefix="/api/upload", tags=["upload"])
app.include_router(instruments.router, prefix="/api/instruments", tags=["instruments"])
app.include_router(strategy.router, prefix="/api/strategy", tags=["strategy"])
app.include_router(backtest.router, prefix="/api/backtest", tags=["backtest"])


@app.get("/")
async def root() -> dict:
    """Root endpoint."""
    return {"message": "NautilusTrader UI API", "version": "1.0.0"}


@app.get("/health")
async def health() -> dict:
    """Health check endpoint."""
    return {"status": "healthy"}
