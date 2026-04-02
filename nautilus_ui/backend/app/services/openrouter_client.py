# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""OpenRouter LLM client wrapper for LangChain integration."""

from langchain_openrouter import ChatOpenRouter

from app.config import settings

# System prompt for the trading strategy assistant
SYSTEM_PROMPT = """You are a trading strategy assistant for NautilusTrader.
You help users:
1. Define instruments (symbol, venue, precision, tick size)
2. Upload and transform their data to Parquet format
3. Generate trading strategies from natural language descriptions
4. Run backtests and analyze results

Important rules:
- Always create an instrument definition BEFORE uploading data
- Generated strategy code must inherit from nautilus_trader.trading.strategy.Strategy
- Generated config must inherit from nautilus_trader.config.StrategyConfig with frozen=True
- Never generate code that imports modules outside the allowed whitelist
- Allowed imports: nautilus_trader.*, decimal.Decimal, pandas, numpy (read-only)
"""


def create_openrouter_client() -> ChatOpenRouter:
    """Create and configure OpenRouter LLM client.

    Returns:
        ChatOpenRouter: Configured LangChain OpenRouter client

    Raises:
        ValueError: If OPENROUTER_API_KEY is not configured
    """
    if not settings.openrouter_api_key:
        raise ValueError("OPENROUTER_API_KEY must be configured in environment variables")

    return ChatOpenRouter(
        model=settings.openrouter_model,
        openrouter_api_key=settings.openrouter_api_key,
        openrouter_base_url=settings.openrouter_base_url,
        max_tokens=4096,
    )


# Singleton instance - lazily initialized
_openrouter_client_instance: ChatOpenRouter | None = None


def get_openrouter_client() -> ChatOpenRouter:
    """Get the singleton OpenRouter client instance.

    Creates the client on first call and caches it for subsequent calls.

    Returns:
        ChatOpenRouter: The OpenRouter client instance
    """
    global _openrouter_client_instance

    if _openrouter_client_instance is None:
        _openrouter_client_instance = create_openrouter_client()

    return _openrouter_client_instance


# For convenience, export a pre-configured client
openrouter_client = get_openrouter_client()
