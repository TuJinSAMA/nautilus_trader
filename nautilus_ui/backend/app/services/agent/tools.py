# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Agent tool definitions for LangGraph integration."""

from typing import List, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session_maker
from app.models import Instrument
from app.services.data_transform import (
    FieldMapping,
    TransformResult,
    transform_csv_to_parquet,
    get_nautilus_field_schema,
)


class InstrumentInput(BaseModel):
    """Input schema for create_instrument tool."""

    symbol: str = Field(..., description="Trading symbol, e.g., 'BTC/USDT'")
    venue: str = Field(..., description="Exchange or venue name, e.g., 'BINANCE'")
    asset_class: str = Field(..., description="Asset class: 'CRYPTO', 'FX', 'EQUITY', etc.")
    price_precision: int = Field(..., ge=0, description="Number of decimal places for price")
    size_precision: int = Field(..., ge=0, description="Number of decimal places for size/quantity")
    tick_size: str = Field(..., description="Minimum price movement as string, e.g., '0.01'")
    lot_size: str = Field(..., description="Minimum order size as string, e.g., '0.001'")


@tool
async def create_instrument(
    user_id: str,
    symbol: str,
    venue: str,
    asset_class: str,
    price_precision: int,
    size_precision: int,
    tick_size: str,
    lot_size: str,
) -> str:
    """Create an instrument definition for backtesting.

    Required before uploading data. Defines the trading instrument's specifications
    including price/size precision, tick size, and lot size.

    Args:
        user_id: The user ID creating the instrument
        symbol: Trading symbol (e.g., 'BTC/USDT')
        venue: Exchange or venue name (e.g., 'BINANCE')
        asset_class: Asset class ('CRYPTO', 'FX', 'EQUITY')
        price_precision: Number of decimal places for price
        size_precision: Number of decimal places for size/quantity
        tick_size: Minimum price movement as string
        lot_size: Minimum order size as string

    Returns:
        Success message with instrument ID or error message

    Example:
        create_instrument(
            user_id="user-123",
            symbol="BTC/USDT",
            venue="BINANCE",
            asset_class="CRYPTO",
            price_precision=2,
            size_precision=6,
            tick_size="0.01",
            lot_size="0.000001"
        )
    """
    try:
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
        return f"Error creating instrument: {str(e)}"


@tool
async def get_instrument(user_id: str, instrument_id: str) -> str:
    """Get an instrument definition by ID.

    Args:
        user_id: The user ID
        instrument_id: The instrument ID (format: SYMBOL.VENUE, e.g., 'BTC/USDT.BINANCE')

    Returns:
        Instrument details or error message
    """
    try:
        async with async_session_maker() as session:
            result = await session.execute(
                select(Instrument).where(
                    Instrument.user_id == user_id,
                    Instrument.instrument_id == instrument_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if not instrument:
                return f"Instrument '{instrument_id}' not found for this user"

            return (
                f"Instrument '{instrument_id}':\n"
                f"  Asset Class: {instrument.asset_class}\n"
                f"  Price Precision: {instrument.price_precision}\n"
                f"  Size Precision: {instrument.size_precision}\n"
                f"  Tick Size: {instrument.tick_size}\n"
                f"  Lot Size: {instrument.lot_size}\n"
                f"  Created: {instrument.created_at}"
            )

    except Exception as e:
        return f"Error retrieving instrument: {str(e)}"


@tool
async def list_instruments(user_id: str) -> str:
    """List all instruments for a user.

    Args:
        user_id: The user ID

    Returns:
        List of instruments or message if none found
    """
    try:
        async with async_session_maker() as session:
            result = await session.execute(select(Instrument).where(Instrument.user_id == user_id))
            instruments = result.scalars().all()

            if not instruments:
                return "No instruments found for this user"

            instrument_list = []
            for inst in instruments:
                instrument_list.append(
                    f"  - {inst.instrument_id} ({inst.asset_class}): "
                    f"price_prec={inst.price_precision}, size_prec={inst.size_precision}"
                )

            return "Instruments:\n" + "\n".join(instrument_list)

    except Exception as e:
        return f"Error listing instruments: {str(e)}"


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
    bar_spec: Optional[str] = Field(
        default="1-HOUR-LAST-EXTERNAL",
        description="Bar specification (for bar data only)",
    )


@tool
async def transform_data(
    user_id: str,
    file_path: str,
    instrument_id: str,
    data_type: str,
    field_mappings: List[dict],
    bar_spec: Optional[str] = "1-HOUR-LAST-EXTERNAL",
) -> str:
    """Transform user-uploaded CSV/Excel data to Nautilus Parquet format.

    Uses the appropriate DataWranglerV2 class based on data_type.
    Requires an instrument to be created first.

    Args:
        user_id: The user ID performing the transformation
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
            user_id="user-123",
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
        # Validate data_type
        valid_data_types = ["bar", "quote_tick", "trade_tick"]
        if data_type.lower() not in valid_data_types:
            return f"Invalid data_type '{data_type}'. Must be one of: {', '.join(valid_data_types)}"

        # Get instrument details
        async with async_session_maker() as session:
            result = await session.execute(
                select(Instrument).where(
                    Instrument.user_id == user_id,
                    Instrument.instrument_id == instrument_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if not instrument:
                return f"Instrument '{instrument_id}' not found. Please create the instrument first using create_instrument tool."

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
        return f"Error transforming data: {str(e)}"


@tool
def get_field_schema() -> str:
    """Get the Nautilus field schema for data mapping.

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
    """Validate Python strategy code using AST whitelist analysis.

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
    user_id: str,
    strategy_id: str,
    instrument_id: str,
    data_type: str,
    bar_type: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    starting_balance: str = "1_000_000 USD",
) -> str:
    """Execute a backtest in an isolated subprocess.

    Creates a BacktestRunConfig, writes a runner script, and spawns
    a multiprocessing.Process. Returns a task_id for progress polling.

    The backtest runs asynchronously. Use get_backtest_results to check
    progress and retrieve results.

    Args:
        user_id: The user ID running the backtest
        strategy_id: ID of the strategy to backtest
        instrument_id: Instrument ID (e.g., 'BTC/USDT.BINANCE')
        data_type: Type of data: 'bar', 'quote_tick', or 'trade_tick'
        bar_type: Bar type string for bar data (e.g., '1-HOUR-LAST-EXTERNAL')
        start_time: Backtest start time (ISO 8601, optional)
        end_time: Backtest end time (ISO 8601, optional)
        starting_balance: Starting account balance (e.g., '1_000_000 USD')

    Returns:
        Success message with task_id or error message

    Example:
        task_result = run_backtest(
            user_id="user-123",
            strategy_id="strategy-456",
            instrument_id="BTC/USDT.BINANCE",
            data_type="bar",
            bar_type="1-HOUR-LAST-EXTERNAL",
            starting_balance="1_000_000 USD"
        )
    """
    from uuid import uuid4

    from app.models import BacktestRun, Instrument, Strategy
    from app.services.backtest_runner import (
        generate_runner_script,
        launch_backtest,
    )

    try:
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

            # Validate instrument belongs to user
            result = await session.execute(
                select(Instrument).where(
                    Instrument.instrument_id == instrument_id,
                    Instrument.user_id == user_id,
                )
            )
            instrument = result.scalar_one_or_none()

            if not instrument:
                return f"❌ Instrument '{instrument_id}' not found. Please create it first using create_instrument."

        # Derive venue from instrument_id (format: SYMBOL.VENUE)
        parts = instrument_id.rsplit(".", 1)
        venue_name = parts[-1] if len(parts) == 2 else instrument_id

        # Catalog path for user's data
        from pathlib import Path

        from app.config import settings

        catalog_path = str(Path(settings.data_base_dir).absolute() / f"user_{user_id}")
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
        return f"❌ Error starting backtest: {str(e)}"


@tool
async def get_backtest_results(user_id: str, task_id: str) -> str:
    """Fetch backtest results by task_id.

    Returns current status, progress percentage, and performance metrics
    (total return, Sharpe ratio, max drawdown, win rate, total trades)
    when the backtest completes.

    Args:
        user_id: The user ID
        task_id: The backtest task ID returned by run_backtest

    Returns:
        Backtest status and results or error message

    Example:
        result = get_backtest_results(task_id="abc-123")
        if "complete" in result.lower():
            print("Backtest finished successfully")
    """
    from app.models import BacktestRun
    from app.services.backtest_runner import (
        extract_metrics,
        read_progress,
        read_result,
    )

    try:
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
        return f"❌ Error retrieving backtest results: {str(e)}"


# All available tools for the agent
AGENT_TOOLS = [
    create_instrument,
    get_instrument,
    list_instruments,
    transform_data,
    get_field_schema,
    validate_strategy_code,
    run_backtest,
    get_backtest_results,
]
