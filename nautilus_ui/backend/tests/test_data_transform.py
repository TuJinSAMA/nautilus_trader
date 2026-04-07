# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Tests for data transformation service."""

import tempfile
from pathlib import Path

import pandas as pd
import pytest

from app.services.data_transform import (
    FieldMapping,
    apply_field_mappings,
    create_bar_type,
    get_nautilus_field_schema,
    transform_csv_to_parquet,
    validate_field_mapping,
)


@pytest.fixture
def sample_bar_data():
    """Create sample bar data for testing."""
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2024-01-01", periods=5, freq="h"),
            "open": [100.0, 101.5, 102.3, 103.1, 104.0],
            "high": [101.0, 102.5, 103.3, 104.1, 105.0],
            "low": [99.5, 100.5, 101.3, 102.1, 103.0],
            "close": [100.5, 102.0, 103.0, 103.5, 104.5],
            "volume": [1000, 1100, 1200, 1300, 1400],
        }
    )


@pytest.fixture
def sample_quote_tick_data():
    """Create sample quote tick data for testing."""
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2024-01-01", periods=5, freq="min"),
            "bid_price": [100.0, 100.1, 100.2, 100.3, 100.4],
            "ask_price": [100.1, 100.2, 100.3, 100.4, 100.5],
            "bid_size": [10.0, 11.0, 12.0, 13.0, 14.0],
            "ask_size": [10.5, 11.5, 12.5, 13.5, 14.5],
        }
    )


@pytest.fixture
def sample_trade_tick_data():
    """Create sample trade tick data for testing."""
    return pd.DataFrame(
        {
            "timestamp": pd.date_range("2024-01-01", periods=5, freq="s"),
            "price": [100.0, 100.1, 100.2, 100.3, 100.4],
            "size": [1.0, 2.0, 3.0, 4.0, 5.0],
            "trade_id": ["t1", "t2", "t3", "t4", "t5"],
            "aggressor_side": [0, 1, 0, 1, 0],
        }
    )


def test_field_mapping_model():
    """Test FieldMapping Pydantic model."""
    mapping = FieldMapping(user_column="open_price", nautilus_field="open")
    assert mapping.user_column == "open_price"
    assert mapping.nautilus_field == "open"


def test_validate_field_mapping_valid():
    """Test field mapping validation with valid mappings."""
    df_columns = ["timestamp", "open", "high", "low", "close", "volume"]
    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="open", nautilus_field="open"),
        FieldMapping(user_column="high", nautilus_field="high"),
        FieldMapping(user_column="low", nautilus_field="low"),
        FieldMapping(user_column="close", nautilus_field="close"),
        FieldMapping(user_column="volume", nautilus_field="volume"),
    ]

    errors = validate_field_mapping("bar", mappings, df_columns)
    assert len(errors) == 0


def test_validate_field_mapping_missing_column():
    """Test field mapping validation with missing column."""
    df_columns = ["timestamp", "open", "high"]
    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="missing_column", nautilus_field="open"),
    ]

    errors = validate_field_mapping("bar", mappings, df_columns)
    assert len(errors) > 0
    assert any("not found" in err for err in errors)


def test_validate_field_mapping_missing_required_field():
    """Test field mapping validation with missing required field."""
    df_columns = ["timestamp", "open"]
    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="open", nautilus_field="open"),
    ]

    errors = validate_field_mapping("bar", mappings, df_columns)
    assert len(errors) > 0
    assert any("high" in err for err in errors)


def test_apply_field_mappings():
    """Test applying field mappings to DataFrame."""
    df = pd.DataFrame({"open_price": [100.0], "high_price": [101.0]})
    mappings = [
        FieldMapping(user_column="open_price", nautilus_field="open"),
        FieldMapping(user_column="high_price", nautilus_field="high"),
    ]

    renamed_df = apply_field_mappings(df, mappings)
    assert "open" in renamed_df.columns
    assert "high" in renamed_df.columns
    assert "open_price" not in renamed_df.columns


def test_create_bar_type():
    """Test bar type string creation."""
    bar_type = create_bar_type("BTC/USDT.BINANCE", "1-HOUR-LAST-EXTERNAL")
    assert bar_type == "BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL"

    bar_type_default = create_bar_type("ETH/USDT.BINANCE")
    assert bar_type_default == "ETH/USDT.BINANCE-1-HOUR-LAST-EXTERNAL"


def test_get_nautilus_field_schema():
    """Test Nautilus field schema retrieval."""
    schema = get_nautilus_field_schema()

    assert "bar" in schema
    assert "quote_tick" in schema
    assert "trade_tick" in schema

    assert "timestamp" in schema["bar"]["required"]
    assert "open" in schema["bar"]["required"]
    assert "volume" in schema["bar"]["optional"]


def test_transform_bar_data(tmp_path, sample_bar_data):
    """Test transformation of bar data to Parquet."""
    csv_path = tmp_path / "test_bars.csv"
    sample_bar_data.to_csv(csv_path, index=False)

    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="open", nautilus_field="open"),
        FieldMapping(user_column="high", nautilus_field="high"),
        FieldMapping(user_column="low", nautilus_field="low"),
        FieldMapping(user_column="close", nautilus_field="close"),
        FieldMapping(user_column="volume", nautilus_field="volume"),
    ]

    result = transform_csv_to_parquet(
        file_path=str(csv_path),
        user_id="test_user",
        instrument_id="BTC/USDT.BINANCE",
        data_type="bar",
        field_mappings=mappings,
        price_precision=2,
        size_precision=6,
        output_dir=str(tmp_path / "output"),
    )

    assert result.success
    assert result.rows_processed == 5
    assert result.output_path is not None


def test_transform_quote_tick_data(tmp_path, sample_quote_tick_data):
    """Test transformation of quote tick data to Parquet."""
    csv_path = tmp_path / "test_quotes.csv"
    sample_quote_tick_data.to_csv(csv_path, index=False)

    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="bid_price", nautilus_field="bid_price"),
        FieldMapping(user_column="ask_price", nautilus_field="ask_price"),
        FieldMapping(user_column="bid_size", nautilus_field="bid_size"),
        FieldMapping(user_column="ask_size", nautilus_field="ask_size"),
    ]

    result = transform_csv_to_parquet(
        file_path=str(csv_path),
        user_id="test_user",
        instrument_id="BTC/USDT.BINANCE",
        data_type="quote_tick",
        field_mappings=mappings,
        price_precision=2,
        size_precision=6,
        output_dir=str(tmp_path / "output"),
    )

    assert result.success
    assert result.rows_processed == 5


def test_transform_trade_tick_data(tmp_path, sample_trade_tick_data):
    """Test transformation of trade tick data to Parquet."""
    csv_path = tmp_path / "test_trades.csv"
    sample_trade_tick_data.to_csv(csv_path, index=False)

    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="price", nautilus_field="price"),
        FieldMapping(user_column="size", nautilus_field="size"),
        FieldMapping(user_column="trade_id", nautilus_field="trade_id"),
        FieldMapping(user_column="aggressor_side", nautilus_field="aggressor_side"),
    ]

    result = transform_csv_to_parquet(
        file_path=str(csv_path),
        user_id="test_user",
        instrument_id="BTC/USDT.BINANCE",
        data_type="trade_tick",
        field_mappings=mappings,
        price_precision=2,
        size_precision=6,
        output_dir=str(tmp_path / "output"),
    )

    assert result.success
    assert result.rows_processed == 5


def test_transform_unsupported_file_type(tmp_path):
    """Test transformation with unsupported file type."""
    txt_path = tmp_path / "test.txt"
    txt_path.write_text("invalid data")

    mappings = [FieldMapping(user_column="col1", nautilus_field="field1")]

    result = transform_csv_to_parquet(
        file_path=str(txt_path),
        user_id="test_user",
        instrument_id="BTC/USDT.BINANCE",
        data_type="bar",
        field_mappings=mappings,
        price_precision=2,
        size_precision=6,
    )

    assert not result.success
    assert "not supported" in result.error.lower()


def test_transform_missing_required_field(tmp_path, sample_bar_data):
    """Test transformation with missing required field."""
    csv_path = tmp_path / "test_bars.csv"
    # Remove close column to simulate missing required field
    incomplete_data = sample_bar_data.drop(columns=["close"])
    incomplete_data.to_csv(csv_path, index=False)

    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="open", nautilus_field="open"),
        FieldMapping(user_column="high", nautilus_field="high"),
        FieldMapping(user_column="low", nautilus_field="low"),
        # Missing close field
    ]

    result = transform_csv_to_parquet(
        file_path=str(csv_path),
        user_id="test_user",
        instrument_id="BTC/USDT.BINANCE",
        data_type="bar",
        field_mappings=mappings,
        price_precision=2,
        size_precision=6,
    )

    assert not result.success
    assert "close" in result.error.lower() or "validation failed" in result.message.lower()


def test_transform_invalid_data_type(tmp_path, sample_bar_data):
    """Test transformation with invalid data type."""
    csv_path = tmp_path / "test_bars.csv"
    sample_bar_data.to_csv(csv_path, index=False)

    mappings = [
        FieldMapping(user_column="timestamp", nautilus_field="timestamp"),
        FieldMapping(user_column="open", nautilus_field="open"),
        FieldMapping(user_column="high", nautilus_field="high"),
        FieldMapping(user_column="low", nautilus_field="low"),
        FieldMapping(user_column="close", nautilus_field="close"),
    ]

    result = transform_csv_to_parquet(
        file_path=str(csv_path),
        user_id="test_user",
        instrument_id="BTC/USDT.BINANCE",
        data_type="invalid_type",
        field_mappings=mappings,
        price_precision=2,
        size_precision=6,
    )

    assert not result.success
    assert "not supported" in result.error.lower() or "unsupported" in result.error.lower()
