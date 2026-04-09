# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Agent tool definitions for LangGraph integration."""

from __future__ import annotations

from typing import TYPE_CHECKING
from typing import Annotated
from typing import List

from app.database import async_session_maker
from app.models import Instrument
from app.models import SharedDataset
from app.models import Strategy
from app.services.data_transform import FieldMapping
from app.services.data_transform import TransformResult
from app.services.data_transform import get_nautilus_field_schema
from app.services.data_transform import transform_csv_to_parquet
from app.services.strategy_parser import StrategyParseError
from app.services.strategy_parser import extract_class_names
from app.services.strategy_validator import validate_strategy
from app.services.strategy_writer import write_strategy_module
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from pydantic import BaseModel
from pydantic import Field
from sqlalchemy import or_
from sqlalchemy import select


if TYPE_CHECKING:
    from pathlib import Path


class InstrumentInput(BaseModel):
    """Input schema for create_instrument tool."""

    symbol: str = Field(
        ...,
        description=(
            "Trading symbol. Must match the instrument_id prefix before the dot. "
            "For futures with contract codes include the full code, e.g., 'IF2409' not 'IF'. "
            "For crypto: 'BTC/USDT'. For equity: 'AAPL'."
        ),
    )
    venue: str = Field(..., description="Exchange or venue name, e.g., 'BINANCE', 'CFFEX'")
    asset_class: str = Field(..., description="Asset class: 'CRYPTO', 'FX', 'EQUITY', 'CFD', etc.")
    price_precision: int = Field(..., ge=0, description="Number of decimal places for price")
    size_precision: int = Field(..., ge=0, description="Number of decimal places for size/quantity")
    tick_size: str = Field(..., description="Minimum price movement as string, e.g., '0.01'")
    lot_size: str = Field(..., description="Minimum order size as string, e.g., '0.001'")


def _get_user_id(config: RunnableConfig) -> str:
    """
    Extract user_id from RunnableConfig.

    Args:
        config: The RunnableConfig passed to the tool

    Returns:
        User ID string

    Raises:
        ValueError: If user_id is not found in config
    """
    user_id = config.get("configurable", {}).get("user_id")
    if not user_id:
        raise ValueError(
            "user_id not found in config. Ensure the agent is invoked with user context."
        )
    return user_id


@tool
async def create_instrument(
    symbol: str,
    venue: str,
    asset_class: str,
    price_precision: int,
    size_precision: int,
    tick_size: str,
    lot_size: str,
    config: Annotated[RunnableConfig, "Injected config containing user_id"],
) -> str:
    """
    Create an instrument definition for backtesting.

    Required before uploading data. Defines the trading instrument's specifications
    including price/size precision, tick size, and lot size.

    The instrument_id is automatically constructed as "{symbol}.{venue}".
    IMPORTANT: symbol must exactly match what the strategy uses for instrument_id.
    For example, if a strategy references "IF2409.CFFEX", use symbol="IF2409" + venue="CFFEX".
    Do NOT use a generic symbol like "IF" if the strategy uses "IF2409".

    Args:
        symbol: Trading symbol — must match the part before the dot in instrument_id
            (e.g., 'IF2409' for futures, 'BTC/USDT' for crypto, 'AAPL' for equity)
        venue: Exchange or venue name (e.g., 'CFFEX', 'BINANCE', 'NYSE')
        asset_class: Asset class ('CRYPTO', 'FX', 'EQUITY', 'CFD')
        price_precision: Number of decimal places for price
        size_precision: Number of decimal places for size/quantity
        tick_size: Minimum price movement as string
        lot_size: Minimum order size as string

    Returns:
        Success message with instrument ID or error message

    Example:
        create_instrument(
            symbol="IF2409",
            venue="CFFEX",
            asset_class="CFD",
            price_precision=2,
            size_precision=0,
            tick_size="0.2",
            lot_size="1"
        )
    """
    try:
        user_id = _get_user_id(config)
        # Construct instrument_id (format: SYMBOL.VENUE)
        instrument_id = f"{symbol}.{venue}"

        async with async_session_maker() as session:
            # Check if instrument already exists for this user
            result = await session.execute(
                select(Instrument).where(
                    Instrument.user_id == user_id,
                    Instrument.instrument_id == instrument_id,
                )
            )
            existing = result.scalar_one_or_none()

            if existing:
                return f"Instrument '{instrument_id}' already exists for this user with ID: {existing.id}"

            # Create new instrument
            instrument = Instrument(
                user_id=user_id,
                symbol=symbol,
                venue=venue,
                instrument_id=instrument_id,
                asset_class=asset_class,
                price_precision=price_precision,
                size_precision=size_precision,
                tick_size=tick_size,
                lot_size=lot_size,
            )
            session.add(instrument)
            await session.commit()
            await session.refresh(instrument)

            return f"Successfully created instrument '{instrument_id}' with ID: {instrument.id}"

    except Exception as e:
        return f"Error creating instrument: {e!s}"


@tool
async def get_instrument(
    instrument_id: str,
    config: Annotated[RunnableConfig, "Injected config containing user_id"],
) -> str:
    """
    Get an instrument definition by ID (public or user's).

    Args:
        instrument_id: The instrument ID (format: SYMBOL.VENUE, e.g., 'BTC/USDT.BINANCE')

    Returns:
        Instrument details or error message
    """
    try:
        user_id = _get_user_id(config)
        async with async_session_maker() as session:
            # User's private instrument takes precedence over public
            result = await session.execute(
                select(Instrument).where(
                    Instrument.instrument_id == instrument_id,
                    Instrument.user_id == user_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if instrument is None:
                result = await session.execute(
                    select(Instrument).where(
                        Instrument.instrument_id == instrument_id,
                        Instrument.is_public.is_(True),
                    )
                )
                instrument = result.scalar_one_or_none()

            if not instrument:
                return f"Instrument '{instrument_id}' not found"

            is_public_str = " (public)" if instrument.is_public else ""
            return (
                f"Instrument '{instrument_id}'{is_public_str}:\n"
                f"  Asset Class: {instrument.asset_class}\n"
                f"  Price Precision: {instrument.price_precision}\n"
                f"  Size Precision: {instrument.size_precision}\n"
                f"  Tick Size: {instrument.tick_size}\n"
                f"  Lot Size: {instrument.lot_size}\n"
                f"  Created: {instrument.created_at}"
            )

    except Exception as e:
        return f"Error retrieving instrument: {e!s}"


@tool
async def list_instruments(
    config: Annotated[RunnableConfig, "Injected config containing user_id"],
) -> str:
    """
    List all instruments available to the user (includes public instruments).

    Returns:
        List of instruments or message if none found
    """
    try:
        user_id = _get_user_id(config)
        async with async_session_maker() as session:
            result = await session.execute(
                select(Instrument).where(
                    or_(
                        Instrument.user_id == user_id,
                        Instrument.is_public.is_(True),
                    )
                )
            )
            instruments = result.scalars().all()

            if not instruments:
                return "No instruments found"

            instrument_list = []
            for inst in instruments:
                is_public_str = " (public)" if inst.is_public else ""
                instrument_list.append(
                    f"  - {inst.instrument_id}{is_public_str} ({inst.asset_class}): "
                    f"price_prec={inst.price_precision}, size_prec={inst.size_precision}"
                )

            return "Instruments:\n" + "\n".join(instrument_list)

    except Exception as e:
        return f"Error listing instruments: {e!s}"


class FieldMappingInput(BaseModel):
    """Input schema for field mapping in transform_data tool."""

    user_column: str = Field(..., description="Column name in the uploaded CSV/Excel file")
    nautilus_field: str = Field(..., description="Nautilus schema field name")


class TransformDataInput(BaseModel):
    """Input schema for transform_data tool."""

    file_path: str = Field(..., description="Path to uploaded CSV/Excel file")
    instrument_id: str = Field(..., description="Instrument ID (e.g., 'BTC/USDT.BINANCE')")
    data_type: str = Field(
        ...,
        description="Type of data: 'bar', 'quote_tick', or 'trade_tick'",
    )
    field_mappings: List[FieldMappingInput] = Field(
        ...,
        description="List of field mappings from user columns to Nautilus fields",
    )
    bar_spec: str | None = Field(
        default="1-HOUR-LAST-EXTERNAL",
        description="Bar specification (for bar data only)",
    )


@tool
async def transform_data(
    file_path: str,
    instrument_id: str,
    data_type: str,
    field_mappings: List[dict],
    bar_spec: str | None = "1-HOUR-LAST-EXTERNAL",
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    Transform user-uploaded CSV/Excel data to Nautilus Parquet format.

    Uses the appropriate DataWranglerV2 class based on data_type.
    Requires an instrument to be created first.

    Args:
        file_path: Path to the uploaded CSV/Excel file
        instrument_id: Instrument ID (e.g., 'BTC/USDT.BINANCE')
        data_type: Type of data ('bar', 'quote_tick', or 'trade_tick')
        field_mappings: List of field mappings. Each mapping has:
            - user_column: Column name in uploaded file
            - nautilus_field: Nautilus schema field name
        bar_spec: Bar specification (for bar data, default '1-HOUR-LAST-EXTERNAL')

    Returns:
        Success message with parquet location or error message

    Example:
        transform_data(
            file_path="/data/uploads/user_123/upload_456.csv",
            instrument_id="BTC/USDT.BINANCE",
            data_type="bar",
            field_mappings=[
                {"user_column": "timestamp", "nautilus_field": "timestamp"},
                {"user_column": "open_price", "nautilus_field": "open"},
                {"user_column": "high_price", "nautilus_field": "high"},
                {"user_column": "low_price", "nautilus_field": "low"},
                {"user_column": "close_price", "nautilus_field": "close"},
                {"user_column": "volume", "nautilus_field": "volume"},
            ],
            bar_spec="1-HOUR-LAST-EXTERNAL"
        )
    """
    try:
        user_id = _get_user_id(config)
        # Validate data_type
        valid_data_types = ["bar", "quote_tick", "trade_tick"]
        if data_type.lower() not in valid_data_types:
            return f"Invalid data_type '{data_type}'. Must be one of: {', '.join(valid_data_types)}"

        # Get instrument details (user's private takes precedence over public)
        async with async_session_maker() as session:
            result = await session.execute(
                select(Instrument).where(
                    Instrument.instrument_id == instrument_id,
                    Instrument.user_id == user_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if instrument is None:
                result = await session.execute(
                    select(Instrument).where(
                        Instrument.instrument_id == instrument_id,
                        Instrument.is_public.is_(True),
                    )
                )
                instrument = result.scalar_one_or_none()

            if not instrument:
                return (
                    f"Instrument '{instrument_id}' not found. "
                    "Please create the instrument first using create_instrument tool."
                )

            # Check if public instrument - cannot upload data to public instruments
            if instrument.is_public:
                return (
                    f"Instrument '{instrument_id}' is a public instrument. "
                    "Public instruments are read-only. "
                    "Please create your own instrument first using create_instrument tool."
                )

        # Convert field_mappings dict to FieldMapping objects
        mappings = [
            FieldMapping(user_column=fm["user_column"], nautilus_field=fm["nautilus_field"])
            for fm in field_mappings
        ]

        # Transform data
        result: TransformResult = transform_csv_to_parquet(
            file_path=file_path,
            user_id=user_id,
            instrument_id=instrument_id,
            data_type=data_type,
            field_mappings=mappings,
            price_precision=instrument.price_precision,
            size_precision=instrument.size_precision,
            bar_spec=bar_spec,
        )

        if result.success:
            return (
                f"Successfully transformed data:\n"
                f"  - Rows processed: {result.rows_processed}\n"
                f"  - Data type: {data_type}\n"
                f"  - Instrument: {instrument_id}\n"
                f"  - Output path: {result.output_path}\n\n"
                f"Data is now ready for backtesting."
            )
        else:
            return f"Transformation failed: {result.error}"

    except Exception as e:
        return f"Error transforming data: {e!s}"


@tool
def get_field_schema() -> str:
    """
    Get the Nautilus field schema for data mapping.

    Returns the required and optional fields for each data type (bar, quote_tick, trade_tick).
    Use this tool to understand what fields need to be mapped before calling transform_data.

    Returns:
        Field schema information for all data types

    Example:
        >>> result = get_field_schema()
        >>> print(result)
        bar:
          required: timestamp, open, high, low, close
          optional: volume
        ...
    """
    schema = get_nautilus_field_schema()
    output = ["Nautilus Field Schema:\n"]

    for data_type, info in schema.items():
        output.append(f"\n{data_type}:")
        output.append(f"  Required fields: {', '.join(info['required'])}")
        if info["optional"]:
            output.append(f"  Optional fields: {', '.join(info['optional'])}")
        output.append("  Field descriptions:")
        for field, desc in info["field_descriptions"].items():
            output.append(f"    - {field}: {desc}")

    return "\n".join(output)


@tool
def validate_strategy_code(code: str) -> str:
    """
    Validate Python strategy code using AST whitelist analysis.

    Checks that the code:
    - Has no forbidden imports (only nautilus_trader, decimal, pandas, numpy, dataclasses, typing, enum, math allowed)
    - Has no dangerous builtin calls (eval, exec, compile, open, __import__)
    - Defines a class inheriting from Strategy

    Args:
        code: Python source code to validate

    Returns:
        Validation result message

    Example:
        >>> result = validate_strategy_code(strategy_source_code)
        >>> if "valid" in result.lower():
        ...     print("Strategy code is safe to execute")
    """
    from app.services.strategy_validator import validate_strategy

    validation_result = validate_strategy(code)

    if validation_result.valid:
        return "✅ Strategy code is valid and safe to execute. No forbidden imports or dangerous calls detected."
    else:
        return f"❌ Strategy validation failed: {validation_result.error}"


@tool
async def run_backtest(
    strategy_id: str,
    instrument_id: str,
    data_type: str,
    bar_type: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
    starting_balance: str = "1_000_000 USD",
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    Execute a backtest in an isolated subprocess.

    Creates a BacktestRunConfig, writes a runner script, and spawns
    a multiprocessing.Process. Returns a task_id for progress polling.

    The backtest runs asynchronously. Use get_backtest_results to check
    progress and retrieve results.

    Args:
        strategy_id: ID of the strategy to backtest
        instrument_id: Instrument ID (e.g., 'BTC/USDT.BINANCE')
        data_type: Type of data: 'bar', 'quote_tick', or 'trade_tick'
        bar_type: Full bar type string including instrument prefix
            (e.g., 'BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL'). If only the spec part
            is provided (e.g., '1-HOUR-LAST-EXTERNAL'), it will be auto-prefixed.
        start_time: Backtest start time (ISO 8601, optional)
        end_time: Backtest end time (ISO 8601, optional)
        starting_balance: Starting account balance (e.g., '1_000_000 USD')

    Returns:
        Success message with task_id or error message

    Example:
        task_result = run_backtest(
            strategy_id="strategy-456",
            instrument_id="BTC/USDT.BINANCE",
            data_type="bar",
            bar_type="BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL",
            starting_balance="1_000_000 USD"
        )
    """
    from pathlib import Path
    from uuid import uuid4

    from app.config import settings
    from app.models import BacktestRun
    from app.models import Instrument
    from app.models import Strategy
    from app.services.backtest_runner import generate_runner_script
    from app.services.backtest_runner import launch_backtest

    try:
        user_id = _get_user_id(config)
        # Validate data_type
        valid_data_types = ["bar", "quote_tick", "trade_tick"]
        if data_type.lower() not in valid_data_types:
            return (
                f"❌ Invalid data_type '{data_type}'. Must be one of: {', '.join(valid_data_types)}"
            )

        async with async_session_maker() as session:
            # Validate strategy belongs to user
            result = await session.execute(
                select(Strategy).where(
                    Strategy.id == strategy_id,
                    Strategy.user_id == user_id,
                )
            )
            strategy = result.scalar_one_or_none()

            if not strategy:
                return f"❌ Strategy '{strategy_id}' not found or does not belong to user."

            # Check strategy file exists on disk
            if not Path(strategy.file_path).exists():
                return (
                    f"❌ Strategy file not found on disk: {strategy.file_path!r}. "
                    "Please re-save the strategy using save_strategy or update_strategy."
                )

            # Validate instrument (user's private takes precedence over public)
            result = await session.execute(
                select(Instrument).where(
                    Instrument.instrument_id == instrument_id,
                    Instrument.user_id == user_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if instrument is None:
                result = await session.execute(
                    select(Instrument).where(
                        Instrument.instrument_id == instrument_id,
                        Instrument.is_public.is_(True),
                    )
                )
                instrument = result.scalar_one_or_none()

            if not instrument:
                return (
                    f"❌ Instrument '{instrument_id}' not found. "
                    "Please create it first using create_instrument."
                )

            # Determine catalog path based on instrument ownership
            if instrument.is_public:
                # Public instrument: get path from SharedDataset
                dataset_result = await session.execute(
                    select(SharedDataset).where(
                        SharedDataset.instrument_id == instrument_id,
                        SharedDataset.data_type == data_type.lower(),
                    )
                )
                dataset = dataset_result.scalar_one_or_none()
                if not dataset:
                    return (
                        f"❌ No shared data available for "
                        f"'{instrument_id}' ({data_type}). "
                        "Contact admin or upload your own data."
                    )
                catalog_path = dataset.catalog_path
            else:
                # User's private instrument: use user's data directory
                catalog_path = str(Path(settings.data_base_dir).absolute() / f"user_{user_id}")

        # Normalise bar_type: if agent omitted the instrument_id prefix, auto-prepend it
        if bar_type and data_type.lower() == "bar" and not bar_type.startswith(instrument_id):
            bar_type = f"{instrument_id}-{bar_type}"

        # Derive venue from instrument_id (format: SYMBOL.VENUE)
        parts = instrument_id.rsplit(".", 1)
        venue_name = parts[-1] if len(parts) == 2 else instrument_id

        # Strategies base dir (absolute)
        strategies_base_dir = str(Path(settings.strategy_base_dir).absolute())

        task_id = str(uuid4())

        # Generate runner script
        runner_script_path = generate_runner_script(
            task_id=task_id,
            user_id=user_id,
            strategy_module_name=strategy.module_name,
            strategy_class_name=strategy.class_name,
            strategy_config_class_name=strategy.config_class_name,
            strategy_config_json=strategy.config_json,
            instrument_id=instrument_id,
            venue_name=venue_name,
            data_type=data_type,
            catalog_path=catalog_path,
            strategies_base_dir=strategies_base_dir,
            starting_balance=starting_balance,
            bar_type=bar_type,
            start_time=start_time,
            end_time=end_time,
        )

        # Create DB record
        async with async_session_maker() as session:
            run = BacktestRun(
                id=task_id,
                user_id=user_id,
                strategy_id=strategy.id,
                status="pending",
                progress=0.0,
            )
            session.add(run)
            await session.commit()

        # Launch subprocess
        launch_backtest(
            task_id=task_id,
            user_id=user_id,
            runner_script_path=runner_script_path,
        )

        # Mark as running
        async with async_session_maker() as session:
            result = await session.execute(select(BacktestRun).where(BacktestRun.id == task_id))
            run = result.scalar_one_or_none()
            if run:
                run.status = "running"
                await session.commit()

        return (
            f"✅ Backtest started successfully!\n\n"
            f"Task ID: {task_id}\n"
            f"Strategy: {strategy.name}\n"
            f"Instrument: {instrument_id}\n"
            f"Data Type: {data_type}\n\n"
            f"Use get_backtest_results(task_id='{task_id}') to check progress and retrieve results."
        )

    except Exception as e:
        return f"❌ Error starting backtest: {e!s}"


@tool
async def get_backtest_results(
    task_id: str,
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    Fetch backtest results by task_id.

    Returns current status, progress percentage, and performance metrics
    (total return, Sharpe ratio, max drawdown, win rate, total trades)
    when the backtest completes.

    Args:
        task_id: The backtest task ID returned by run_backtest

    Returns:
        Backtest status and results or error message

    Example:
        result = get_backtest_results(task_id="abc-123")
        if "complete" in result.lower():
            print("Backtest finished successfully")
    """
    from app.models import BacktestRun
    from app.services.backtest_runner import RESULTS_DIR
    from app.services.backtest_runner import extract_metrics
    from app.services.backtest_runner import read_progress
    from app.services.backtest_runner import read_result

    try:
        user_id = _get_user_id(config)
        async with async_session_maker() as session:
            # Validate backtest belongs to user
            result = await session.execute(
                select(BacktestRun).where(
                    BacktestRun.id == task_id,
                    BacktestRun.user_id == user_id,
                )
            )
            run = result.scalar_one_or_none()

            if not run:
                return f"❌ Backtest '{task_id}' not found or does not belong to user."

        # Check if still running - sync progress from file
        if run.status in ("pending", "running"):
            progress_snapshot = read_progress(task_id)
            if progress_snapshot:
                file_status = progress_snapshot.get("status", "running")
                file_progress = progress_snapshot.get("progress", run.progress)
                file_message = progress_snapshot.get("message", "")

                if file_status == "done":
                    # Backtest completed - fetch results
                    result_data = read_result(task_id)
                    if result_data and "error" not in result_data:
                        metrics = extract_metrics(result_data)

                        # Update DB with final results
                        async with async_session_maker() as session:
                            result = await session.execute(
                                select(BacktestRun).where(BacktestRun.id == task_id)
                            )
                            run = result.scalar_one_or_none()
                            if run:
                                from datetime import datetime

                                run.status = "done"
                                run.progress = 1.0
                                run.result_file_path = str(
                                    RESULTS_DIR / f"{task_id}.result.json"
                                )
                                run.total_return = metrics.get("total_return")
                                run.sharpe_ratio = metrics.get("sharpe_ratio")
                                run.max_drawdown = metrics.get("max_drawdown")
                                run.win_rate = metrics.get("win_rate")
                                run.total_trades = (
                                    int(metrics["total_trades"])
                                    if metrics.get("total_trades")
                                    else None
                                )
                                run.completed_at = datetime.utcnow()
                                await session.commit()

                        return (
                            f"✅ Backtest Complete!\n\n"
                            f"Task ID: {task_id}\n"
                            f"Status: done\n\n"
                            f"📊 Performance Metrics:\n"
                            f"  • Total Return: {metrics.get('total_return', 'N/A')}%\n"
                            f"  • Sharpe Ratio: {metrics.get('sharpe_ratio', 'N/A')}\n"
                            f"  • Max Drawdown: {metrics.get('max_drawdown', 'N/A')}%\n"
                            f"  • Win Rate: {metrics.get('win_rate', 'N/A')}%\n"
                            f"  • Total Trades: {metrics.get('total_trades', 'N/A')}\n"
                        )
                    else:
                        error_msg = (
                            result_data.get("error", "Unknown error")
                            if result_data
                            else "Result file not found"
                        )
                        return f"❌ Backtest failed with error: {error_msg}"

                elif file_status == "error":
                    error_msg = file_message or "Unknown error"
                    return f"❌ Backtest failed: {error_msg}"

                else:
                    # Still running
                    progress_pct = int(file_progress * 100)
                    return (
                        f"⏳ Backtest in progress...\n\n"
                        f"Task ID: {task_id}\n"
                        f"Status: running\n"
                        f"Progress: {progress_pct}%\n"
                        f"Message: {file_message}\n\n"
                        f"Check again in a few moments with get_backtest_results(task_id='{task_id}')"
                    )

            else:
                # No progress file yet
                return (
                    f"⏳ Backtest starting...\n\n"
                    f"Task ID: {task_id}\n"
                    f"Status: {run.status}\n"
                    f"Progress: {int(run.progress * 100)}%\n\n"
                    f"The backtest subprocess is initializing. Check again shortly."
                )

        # Backtest already completed
        if run.status == "done":
            return (
                f"✅ Backtest Complete!\n\n"
                f"Task ID: {task_id}\n"
                f"Status: done\n\n"
                f"📊 Performance Metrics:\n"
                f"  • Total Return: {run.total_return if run.total_return else 'N/A'}%\n"
                f"  • Sharpe Ratio: {run.sharpe_ratio if run.sharpe_ratio else 'N/A'}\n"
                f"  • Max Drawdown: {run.max_drawdown if run.max_drawdown else 'N/A'}%\n"
                f"  • Win Rate: {run.win_rate if run.win_rate else 'N/A'}%\n"
                f"  • Total Trades: {run.total_trades if run.total_trades else 'N/A'}\n"
            )

        elif run.status == "error":
            return f"❌ Backtest failed: {run.error_message or 'Unknown error'}"

        else:
            return f"Backtest status: {run.status}, Progress: {int(run.progress * 100)}%"

    except Exception as e:
        return f"❌ Error retrieving backtest results: {e!s}"


def _format_shared_dataset(ds: SharedDataset) -> str:
    """Format a single shared dataset for display."""
    date_range = ""
    if ds.start_date and ds.end_date:
        date_range = (
            f" | Date range: "
            f"{ds.start_date.strftime('%Y-%m-%d')} ~ "
            f"{ds.end_date.strftime('%Y-%m-%d')}"
        )
    bar_info = f" | Bar spec: {ds.bar_spec}" if ds.bar_spec else ""
    row_info = f" | Rows: {ds.row_count:,}" if ds.row_count else ""
    return (
        f"  - {ds.name}\n"
        f"    Instrument: {ds.instrument_id} | "
        f"Type: {ds.data_type}{bar_info}{row_info}{date_range}\n"
        f"    Description: {ds.description or 'N/A'}"
    )


@tool
async def list_strategies(
    config: Annotated[RunnableConfig, "Injected config containing user_id"],
) -> str:
    """
    List all strategies created by the current user.

    Use this tool to find the strategy_id needed for run_backtest.
    Should be called before running a backtest to know which strategies
    are available.

    Returns:
        List of strategies with IDs, names, and class names
    """
    try:
        user_id = _get_user_id(config)
        async with async_session_maker() as session:
            result = await session.execute(
                select(Strategy).where(
                    Strategy.user_id == user_id,
                ).order_by(Strategy.created_at.desc())
            )
            strategies = result.scalars().all()

            if not strategies:
                return "No strategies found. Please create a strategy first."

            strategy_list = []
            for s in strategies:
                strategy_list.append(
                    f"  - ID: {s.id}\n"
                    f"    Name: {s.name}\n"
                    f"    Class: {s.class_name}\n"
                    f"    Description: {s.description[:100]}\n"
                    f"    Created: {s.created_at}"
                )

            return f"User strategies ({len(strategies)} total):\n" + "\n".join(
                strategy_list
            )

    except Exception as e:
        return f"Error listing strategies: {e!s}"


@tool
async def list_available_data(
    instrument_id: str | None = None,
    data_type: str | None = None,
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    List all data available for backtesting.

    Returns both public shared datasets and the user's own converted data.
    Call this tool BEFORE running a backtest to check what data exists.

    Args:
        instrument_id: Optional filter by instrument ID (e.g., 'IF.CFFEX')
        data_type: Optional filter by data type ('bar', 'quote_tick', 'trade_tick')
        config: Injected config containing user_id

    Returns:
        Combined list of available datasets from shared and user sources
    """
    try:
        user_id = _get_user_id(config)
        sections = []

        # --- 1. Query shared (public) datasets from DB ---
        shared_datasets = await _query_shared_datasets(instrument_id, data_type)
        if shared_datasets:
            ds_lines = [_format_shared_dataset(ds) for ds in shared_datasets]
            sections.append(
                f"\U0001f4e6 Public Shared Datasets ({len(shared_datasets)}):\n"
                + "\n".join(ds_lines)
            )
        else:
            sections.append("\U0001f4e6 Public Shared Datasets: None found")

        # --- 2. Scan user's own data directory ---
        user_data_dir = _get_user_data_dir(user_id)
        sections.append(_format_user_data_section(user_data_dir))

        has_no_data = not shared_datasets and not (
            user_data_dir.exists()
            and list(user_data_dir.rglob("*.parquet"))
        )
        if has_no_data:
            sections.append(
                "\n\U0001f4a1 Tip: Upload a CSV/Excel file and use transform_data "
                "to convert it, or check if public datasets match your needs."
            )

        return "\n\n".join(sections)

    except Exception as e:
        return f"Error listing available data: {e!s}"


async def _query_shared_datasets(
    instrument_id: str | None,
    data_type: str | None,
) -> list:
    """Query shared datasets from the database."""
    async with async_session_maker() as session:
        query = select(SharedDataset)
        if instrument_id:
            query = query.where(
                SharedDataset.instrument_id == instrument_id
            )
        if data_type:
            query = query.where(
                SharedDataset.data_type == data_type.lower()
            )
        query = query.order_by(SharedDataset.name)
        result = await session.execute(query)
        return list(result.scalars().all())


def _get_user_data_dir(user_id: str) -> Path:
    """Get the user's data directory path."""
    from pathlib import Path

    from app.config import settings

    return Path(settings.data_base_dir).absolute() / f"user_{user_id}"


def _format_user_data_section(user_data_dir: Path) -> str:
    """Format the user data files section."""
    if not user_data_dir.exists():
        return (
            "\U0001f4c2 User Data Files: No data directory yet. "
            "Upload and transform data first."
        )

    parquet_files = sorted(user_data_dir.rglob("*.parquet"))
    if not parquet_files:
        return (
            "\U0001f4c2 User Data Files: No parquet files found. "
            "Upload and transform data first."
        )

    file_lines = []
    for pf in parquet_files:
        rel = pf.relative_to(user_data_dir)
        size_kb = pf.stat().st_size / 1024
        file_lines.append(f"  - {rel} ({size_kb:.1f} KB)")
    return (
        f"\U0001f4c2 User Data Files ({len(parquet_files)} parquet files "
        f"in {user_data_dir}):\n" + "\n".join(file_lines)
    )


@tool
async def save_strategy(
    name: str,
    description: str,
    source_code: str,
    config_json: str = "{}",
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    Save a generated strategy to the database and file system.

    This tool MUST be called after generating strategy code to persist it.
    Validates code safety, extracts class names via AST, writes the module
    to disk, and saves metadata to the database.

    Returns the strategy_id needed for run_backtest.

    Args:
        name: Human-readable strategy name (e.g., 'Simple MA Crossover')
        description: Strategy description
        source_code: Complete Python source code for the strategy
        config_json: Strategy configuration as JSON string (default '{}')

    Returns:
        Success message with strategy_id, or error message

    Example:
        save_strategy(
            name="Simple MA Strategy",
            description="Dual EMA crossover strategy for IF futures",
            source_code="from nautilus_trader...",
            config_json='{"fast_period": 10, "slow_period": 20}'
        )
    """
    import json
    from uuid import uuid4

    try:
        user_id = _get_user_id(config)

        # 1. Parse config_json
        try:
            config_dict = json.loads(config_json) if config_json else {}
        except json.JSONDecodeError as e:
            return f"❌ Invalid config_json: {e}"

        # 2. Validate source code safety
        validation_result = validate_strategy(source_code)
        if not validation_result.valid:
            return f"❌ Strategy validation failed: {validation_result.error}"

        # 3. Extract class names via AST
        try:
            strategy_class_name, config_class_name = extract_class_names(source_code)
        except StrategyParseError as e:
            return f"❌ {e}"

        # 4. Write strategy module to disk
        module_name = f"strategy_{uuid4().hex[:12]}"
        try:
            file_path, module_import_path = write_strategy_module(
                user_id=user_id,
                strategy_name=name,
                source_code=source_code,
                module_name=module_name,
                class_name=strategy_class_name,
                config_class_name=config_class_name,
            )
        except Exception as e:
            return f"❌ Failed to write strategy module: {e}"

        # 5. Save to database
        strategy_id = str(uuid4())
        async with async_session_maker() as session:
            strategy = Strategy(
                id=strategy_id,
                user_id=user_id,
                name=name,
                description=description,
                module_name=module_name,
                class_name=strategy_class_name,
                config_class_name=config_class_name,
                config_json=config_dict,
                source_code=source_code,
                file_path=file_path,
            )
            session.add(strategy)
            await session.commit()

        return (
            f"✅ Strategy saved successfully!\n\n"
            f"Strategy ID: {strategy_id}\n"
            f"Name: {name}\n"
            f"Class: {strategy_class_name}\n"
            f"Config Class: {config_class_name}\n"
            f"File: {file_path}\n\n"
            f"Use this strategy_id for run_backtest: '{strategy_id}'"
        )

    except Exception as e:
        return f"❌ Error saving strategy: {e}"


@tool
async def get_strategy_detail(
    strategy_id: str,
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    Get full details of a strategy including source code.

    Use this to show the user their strategy's current code, configuration,
    and metadata. Useful before making updates to a strategy.

    Args:
        strategy_id: The strategy ID to look up

    Returns:
        Strategy details including source code, or error message
    """
    try:
        user_id = _get_user_id(config)
        async with async_session_maker() as session:
            result = await session.execute(
                select(Strategy).where(
                    Strategy.id == strategy_id,
                    Strategy.user_id == user_id,
                )
            )
            strategy = result.scalar_one_or_none()

            if not strategy:
                return f"❌ Strategy '{strategy_id}' not found or does not belong to user."

            config_str = ""
            if strategy.config_json:
                import json
                config_str = json.dumps(strategy.config_json, indent=2)

            return (
                f"📋 Strategy Details\n\n"
                f"ID: {strategy.id}\n"
                f"Name: {strategy.name}\n"
                f"Description: {strategy.description}\n"
                f"Class: {strategy.class_name}\n"
                f"Config Class: {strategy.config_class_name}\n"
                f"Module: {strategy.module_name}\n"
                f"Config: {config_str}\n"
                f"Created: {strategy.created_at}\n"
                f"Updated: {strategy.updated_at}\n\n"
                f"--- Source Code ---\n"
                f"{strategy.source_code}"
            )

    except Exception as e:
        return f"❌ Error retrieving strategy: {e}"


@tool
async def update_strategy(
    strategy_id: str,
    source_code: str,
    name: str | None = None,
    description: str | None = None,
    config_json: str | None = None,
    config: Annotated[RunnableConfig, "Injected config containing user_id"] = None,
) -> str:
    """
    Update an existing strategy with new source code or metadata.

    Re-validates the code, rewrites the file on disk, and updates the
    database record. The strategy_id remains the same so existing
    backtest references are preserved.

    Args:
        strategy_id: ID of the strategy to update
        source_code: New complete Python source code
        name: Optional new strategy name
        description: Optional new strategy description
        config_json: Optional new config as JSON string

    Returns:
        Success message or error message

    Example:
        update_strategy(
            strategy_id="abc-123",
            source_code="from nautilus_trader...",
            name="Updated MA Strategy"
        )
    """
    import json
    from datetime import datetime

    try:
        user_id = _get_user_id(config)

        # 1. Look up existing strategy
        async with async_session_maker() as session:
            result = await session.execute(
                select(Strategy).where(
                    Strategy.id == strategy_id,
                    Strategy.user_id == user_id,
                )
            )
            strategy = result.scalar_one_or_none()

            if not strategy:
                return (
                    f"❌ Strategy '{strategy_id}' not found or "
                    "does not belong to user."
                )

            # 2. Validate new source code
            validation_result = validate_strategy(source_code)
            if not validation_result.valid:
                return (
                    f"❌ Strategy validation failed: "
                    f"{validation_result.error}"
                )

            # 3. Extract class names from new code
            try:
                strategy_class_name, config_class_name = extract_class_names(
                    source_code
                )
            except StrategyParseError as e:
                return f"❌ {e}"

            # 4. Rewrite module file (reuse existing module_name)
            try:
                file_path, _ = write_strategy_module(
                    user_id=user_id,
                    strategy_name=name or strategy.name,
                    source_code=source_code,
                    module_name=strategy.module_name,
                    class_name=strategy_class_name,
                    config_class_name=config_class_name,
                )
            except Exception as e:
                return f"❌ Failed to write strategy module: {e}"

            # 5. Parse config_json if provided
            config_dict = strategy.config_json
            if config_json is not None:
                try:
                    config_dict = json.loads(config_json)
                except json.JSONDecodeError as e:
                    return f"❌ Invalid config_json: {e}"

            # 6. Update DB record
            strategy.source_code = source_code
            strategy.class_name = strategy_class_name
            strategy.config_class_name = config_class_name
            strategy.file_path = file_path
            strategy.config_json = config_dict
            if name is not None:
                strategy.name = name
            if description is not None:
                strategy.description = description
            strategy.updated_at = datetime.utcnow()

            await session.commit()

        return (
            f"✅ Strategy updated successfully!\n\n"
            f"Strategy ID: {strategy_id}\n"
            f"Name: {name or strategy.name}\n"
            f"Class: {strategy_class_name}\n"
            f"Config Class: {config_class_name}\n"
            f"File: {file_path}"
        )

    except Exception as e:
        return f"❌ Error updating strategy: {e}"


# All available tools for the agent
AGENT_TOOLS = [
    create_instrument,
    get_instrument,
    list_instruments,
    save_strategy,
    get_strategy_detail,
    update_strategy,
    list_strategies,
    list_available_data,
    transform_data,
    get_field_schema,
    validate_strategy_code,
    run_backtest,
    get_backtest_results,
]
