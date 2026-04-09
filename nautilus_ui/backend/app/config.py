# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # OpenRouter
    openrouter_api_key: str
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "z-ai/glm-5"

    # Database
    database_url: str = "postgresql+asyncpg://nautilus:nautilus@localhost:5432/nautilus_ui"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Security
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60

    # Backtest
    backtest_timeout_seconds: int = 600  # 10 min
    backtest_max_concurrent: int = 4
    strategy_base_dir: str = "strategies"
    data_base_dir: str = "data"
    shared_data_dir: str = "data/shared"  # Public shared data directory
    uploads_dir: str = "data/uploads"  # User uploaded files directory

    # Environment
    environment: str = "development"

    model_config = {"env_file": ".env", "env_file_encoding": "utf-8"}


settings = Settings()
