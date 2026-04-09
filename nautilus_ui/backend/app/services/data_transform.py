# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Data transformation service for converting CSV/Excel to Nautilus Parquet format."""

from pathlib import Path
from typing import Any
from typing import Dict
from typing import List

import pandas as pd
from pydantic import BaseModel
from pydantic import Field

from nautilus_trader.persistence.catalog.parquet import ParquetDataCatalog
from nautilus_trader.persistence.wranglers_v2 import BarDataWranglerV2
from nautilus_trader.persistence.wranglers_v2 import QuoteTickDataWranglerV2
from nautilus_trader.persistence.wranglers_v2 import TradeTickDataWranglerV2


class FieldMapping(BaseModel):
    """Field mapping from user CSV columns to Nautilus schema fields."""

    user_column: str = Field(..., description="Column name in uploaded CSV/Excel")
    nautilus_field: str = Field(..., description="Nautilus schema field name")


class TransformResult(BaseModel):
    """Result of data transformation."""

    success: bool
    message: str
    rows_processed: int | None = None
    output_path: str | None = None
    error: str | None = None


# Nautilus schema field definitions
NAUTILUS_FIELDS = {
    "bar": {
        "timestamp": "ts_event",
        "open": "open",
        "high": "high",
        "low": "low",
        "close": "close",
        "volume": "volume",
    },
    "quote_tick": {
        "timestamp": "ts_event",
        "bid_price": "bid_price",
        "ask_price": "ask_price",
        "bid_size": "bid_size",
        "ask_size": "ask_size",
    },
    "trade_tick": {
        "timestamp": "ts_event",
        "price": "price",
        "size": "size",
        "trade_id": "trade_id",
        "aggressor_side": "aggressor_side",
    },
}


def validate_field_mapping(
    data_type: str,
    field_mappings: List[FieldMapping],
    df_columns: List[str],
) -> List[str]:
    """
    Validate field mappings for the given data type.

    Args:
        data_type: Type of data ('bar', 'quote_tick', 'trade_tick')
        field_mappings: List of field mappings
        df_columns: Available columns in the DataFrame

    Returns:
        List of validation errors (empty if valid)
    """
    errors = []

    # Check that all user columns exist in DataFrame
    user_columns = {fm.user_column for fm in field_mappings}
    for col in user_columns:
        if col not in df_columns:
            errors.append(f"Column '{col}' not found in uploaded file")

    # Check required fields for data type
    required_fields = {
        "bar": ["timestamp", "open", "high", "low", "close"],
        "quote_tick": ["timestamp", "bid_price", "ask_price"],
        "trade_tick": ["timestamp", "price", "size", "trade_id", "aggressor_side"],
    }

    nautilus_fields = {fm.nautilus_field for fm in field_mappings}

    data_type_str = data_type.lower()
    for required in required_fields.get(data_type_str, []):
        if required not in nautilus_fields:
            errors.append(f"Required field '{required}' not mapped for {data_type} data")

    return errors


def apply_field_mappings(
    df: pd.DataFrame,
    field_mappings: List[FieldMapping],
) -> pd.DataFrame:
    """
    Apply field mappings to rename DataFrame columns.

    Args:
        df: Source DataFrame
        field_mappings: List of field mappings

    Returns:
        DataFrame with renamed columns
    """
    rename_map = {fm.user_column: fm.nautilus_field for fm in field_mappings}
    return df.rename(columns=rename_map)


def create_bar_type(
    instrument_id: str,
    bar_spec: str | None = "1-HOUR-LAST-EXTERNAL",
) -> str:
    """
    Create a bar type specification for BarDataWranglerV2.

    Args:
        instrument_id: Instrument ID (e.g., 'BTC/USDT.BINANCE')
        bar_spec: Bar specification (default: '1-HOUR-LAST-EXTERNAL')

    Returns:
        Bar type string (e.g., 'BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL')
    """
    return f"{instrument_id}-{bar_spec}"


def transform_csv_to_parquet(
    file_path: str,
    user_id: str,
    instrument_id: str,
    data_type: str,
    field_mappings: List[FieldMapping],
    price_precision: int,
    size_precision: int,
    bar_spec: str | None = "1-HOUR-LAST-EXTERNAL",
    output_dir: str | None = None,
) -> TransformResult:
    """
    Transform a CSV/Excel file to Nautilus Parquet format.

    Args:
        file_path: Path to uploaded CSV/Excel file
        user_id: User ID for data isolation
        instrument_id: Instrument ID (e.g., 'BTC/USDT.BINANCE')
        data_type: Type of data ('bar', 'quote_tick', 'trade_tick')
        field_mappings: List of field mappings from user columns to Nautilus fields
        price_precision: Price precision for the instrument
        size_precision: Size precision for the instrument
        bar_spec: Bar specification (for bar data, default '1-HOUR-LAST-EXTERNAL')
        output_dir: Optional output directory (default: data/user_{user_id})

    Returns:
        TransformResult with success status and metadata

    Example:
        >>> mappings = [
        ...     FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        ...     FieldMapping(user_column="open_price", nautilus_field="open"),
        ...     FieldMapping(user_column="high_price", nautilus_field="high"),
        ...     FieldMapping(user_column="low_price", nautilus_field="low"),
        ...     FieldMapping(user_column="close_price", nautilus_field="close"),
        ...     FieldMapping(user_column="vol", nautilus_field="volume"),
        ... ]
        >>> result = transform_csv_to_parquet(
        ...     file_path="/data/uploads/user_123/upload_456.csv",
        ...     user_id="user_123",
        ...     instrument_id="BTC/USDT.BINANCE",
        ...     data_type="bar",
        ...     field_mappings=mappings,
        ...     price_precision=2,
        ...     size_precision=6,
        ... )
    """
    try:
        # Read file
        file_path_obj = Path(file_path)
        if file_path_obj.suffix.lower() == ".csv":
            df = pd.read_csv(file_path)
        elif file_path_obj.suffix.lower() in [".xlsx", ".xls"]:
            df = pd.read_excel(file_path)
        else:
            return TransformResult(
                success=False,
                message="Unsupported file type",
                error=f"File extension '{file_path_obj.suffix}' not supported. Use CSV or Excel.",
            )

        # Validate field mappings
        validation_errors = validate_field_mapping(data_type, field_mappings, df.columns.tolist())
        if validation_errors:
            return TransformResult(
                success=False,
                message="Field mapping validation failed",
                error="; ".join(validation_errors),
            )

        # Apply field mappings
        df = apply_field_mappings(df, field_mappings)

        # Initialize output directory
        if output_dir is None:
            output_dir = f"data/user_{user_id}"

        catalog_path = Path(output_dir)
        catalog_path.mkdir(parents=True, exist_ok=True)

        # Create ParquetDataCatalog
        catalog = ParquetDataCatalog(path=str(catalog_path))

        # Transform data based on type
        data_type_lower = data_type.lower()

        if data_type_lower == "bar":
            wrangler = BarDataWranglerV2(
                bar_type=create_bar_type(instrument_id, bar_spec),
                price_precision=price_precision,
                size_precision=size_precision,
            )
            nautilus_data = wrangler.from_pandas(df)

        elif data_type_lower == "quote_tick":
            wrangler = QuoteTickDataWranglerV2(
                instrument_id=instrument_id,
                price_precision=price_precision,
                size_precision=size_precision,
            )
            nautilus_data = wrangler.from_pandas(df)

        elif data_type_lower == "trade_tick":
            wrangler = TradeTickDataWranglerV2(
                instrument_id=instrument_id,
                price_precision=price_precision,
                size_precision=size_precision,
            )
            nautilus_data = wrangler.from_pandas(df)

        else:
            return TransformResult(
                success=False,
                message="Unsupported data type",
                error=f"Data type '{data_type}' not supported. Use 'bar', 'quote_tick', or 'trade_tick'.",
            )

        # Write to catalog
        catalog.write_data(nautilus_data)

        return TransformResult(
            success=True,
            message=f"Successfully transformed {len(nautilus_data)} rows to Parquet",
            rows_processed=len(nautilus_data),
            output_path=str(catalog_path),
        )

    except FileNotFoundError:
        return TransformResult(
            success=False,
            message="File not found",
            error=f"File not found: {file_path}",
        )

    except Exception as e:
        return TransformResult(
            success=False,
            message="Transformation failed",
            error=str(e),
        )


def get_nautilus_field_schema() -> Dict[str, Any]:
    """
    Get the Nautilus field schema for all data types.

    Returns:
        Dictionary with field requirements for each data type
    """
    return {
        "bar": {
            "required": ["timestamp", "open", "high", "low", "close"],
            "optional": ["volume"],
            "field_descriptions": {
                "timestamp": "Event timestamp (ISO format or Unix timestamp)",
                "open": "Opening price",
                "high": "Highest price",
                "low": "Lowest price",
                "close": "Closing price",
                "volume": "Trading volume (default: 1,000,000)",
            },
        },
        "quote_tick": {
            "required": ["timestamp", "bid_price", "ask_price"],
            "optional": ["bid_size", "ask_size"],
            "field_descriptions": {
                "timestamp": "Event timestamp (ISO format or Unix timestamp)",
                "bid_price": "Best bid price",
                "ask_price": "Best ask price",
                "bid_size": "Size at bid (default: 1,000,000)",
                "ask_size": "Size at ask (default: 1,000,000)",
            },
        },
        "trade_tick": {
            "required": ["timestamp", "price", "size", "trade_id", "aggressor_side"],
            "optional": [],
            "field_descriptions": {
                "timestamp": "Event timestamp (ISO format or Unix timestamp)",
                "price": "Trade price",
                "size": "Trade size",
                "trade_id": "Unique trade identifier",
                "aggressor_side": "0 for BUY, 1 for SELL, or boolean (True=BUY)",
            },
        },
    }
