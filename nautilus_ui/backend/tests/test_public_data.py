#!/usr/bin/env python3
# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Tests for public/shared data API endpoints."""

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Instrument, SharedDataset


@pytest.mark.asyncio
async def test_list_public_instruments(client: AsyncClient, db_session: AsyncSession):
    """Test listing public instruments."""
    # Create test public instrument
    public_instrument = Instrument(
        id="test-public-inst",
        user_id=None,  # No owner for public instrument
        symbol="TEST",
        venue="TEST_VENUE",
        instrument_id="TEST.TEST_VENUE",
        asset_class="CRYPTO",
        price_precision=2,
        size_precision=0,
        tick_size="0.01",
        lot_size="1",
        is_public=True,
    )
    db_session.add(public_instrument)
    await db_session.commit()

    # Make request (no auth required)
    response = await client.get("/api/public/instruments")
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0

    # Find our test instrument
    test_inst = next((inst for inst in data if inst["instrument_id"] == "TEST.TEST_VENUE"), None)
    assert test_inst is not None
    assert test_inst["symbol"] == "TEST"
    assert test_inst["venue"] == "TEST_VENUE"
    assert test_inst["is_public"] is None  # Don't expose internal fields


@pytest.mark.asyncio
async def test_list_public_instruments_with_filters(client: AsyncClient, db_session: AsyncSession):
    """Test listing public instruments with filters."""
    # Create two public instruments
    inst1 = Instrument(
        id="test-public-inst-1",
        user_id=None,
        symbol="BTC",
        venue="BINANCE",
        instrument_id="BTC/USDT.BINANCE",
        asset_class="CRYPTO",
        price_precision=2,
        size_precision=3,
        tick_size="0.01",
        lot_size="0.001",
        is_public=True,
    )
    inst2 = Instrument(
        id="test-public-inst-2",
        user_id=None,
        symbol="EUR",
        venue="FOREX",
        instrument_id="EUR/USD.FOREX",
        asset_class="FX",
        price_precision=5,
        size_precision=0,
        tick_size="0.00001",
        lot_size="1000",
        is_public=True,
    )
    db_session.add_all([inst1, inst2])
    await db_session.commit()

    # Filter by venue
    response = await client.get("/api/public/instruments?venue=BINANCE")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["venue"] == "BINANCE"

    # Filter by asset_class
    response = await client.get("/api/public/instruments?asset_class=FX")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["asset_class"] == "FX"


@pytest.mark.asyncio
async def test_get_public_instrument(client: AsyncClient, db_session: AsyncSession):
    """Test getting a specific public instrument by ID."""
    # Create test public instrument
    public_instrument = Instrument(
        id="test-get-public-inst",
        user_id=None,
        symbol="ETH",
        venue="BINANCE",
        instrument_id="ETH/USDT.BINANCE",
        asset_class="CRYPTO",
        price_precision=2,
        size_precision=3,
        tick_size="0.01",
        lot_size="0.001",
        is_public=True,
    )
    db_session.add(public_instrument)
    await db_session.commit()

    # Make request
    response = await client.get(f"/api/public/instruments/{public_instrument.id}")
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == public_instrument.id
    assert data["symbol"] == "ETH"
    assert data["venue"] == "BINANCE"


@pytest.mark.asyncio
async def test_get_nonexistent_public_instrument(client: AsyncClient):
    """Test getting a non-existent public instrument."""
    response = await client.get("/api/public/instruments/nonexistent-id")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_list_shared_datasets(client: AsyncClient, db_session: AsyncSession):
    """Test listing shared datasets."""
    # Create test shared dataset
    shared_dataset = SharedDataset(
        id="test-shared-dataset",
        name="Test Dataset",
        description="A test shared dataset",
        instrument_id="TEST.TEST_VENUE",
        venue="TEST_VENUE",
        data_type="bar",
        bar_spec="1-HOUR-LAST",
        file_path="/data/shared/test.parquet",
        row_count=1000,
    )
    db_session.add(shared_dataset)
    await db_session.commit()

    # Make request (no auth required)
    response = await client.get("/api/public/datasets")
    assert response.status_code == 200

    data = response.json()
    assert isinstance(data, list)
    assert len(data) > 0

    # Find our test dataset
    test_ds = next((ds for ds in data if ds["name"] == "Test Dataset"), None)
    assert test_ds is not None
    assert test_ds["instrument_id"] == "TEST.TEST_VENUE"
    assert test_ds["data_type"] == "bar"


@pytest.mark.asyncio
async def test_list_shared_datasets_with_filters(client: AsyncClient, db_session: AsyncSession):
    """Test listing shared datasets with filters."""
    # Create two datasets
    ds1 = SharedDataset(
        id="test-ds-1",
        name="Test Dataset 1",
        instrument_id="TEST1.TEST_VENUE",
        venue="TEST_VENUE",
        data_type="bar",
        bar_spec="1-HOUR-LAST",
        file_path="/data/shared/test1.parquet",
    )
    ds2 = SharedDataset(
        id="test-ds-2",
        name="Test Dataset 2",
        instrument_id="TEST2.TEST_VENUE",
        venue="OTHER_VENUE",
        data_type="trade_tick",
        file_path="/data/shared/test2.parquet",
    )
    db_session.add_all([ds1, ds2])
    await db_session.commit()

    # Filter by venue
    response = await client.get("/api/public/datasets?venue=TEST_VENUE")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["venue"] == "TEST_VENUE"

    # Filter by data_type
    response = await client.get("/api/public/datasets?data_type=bar")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["data_type"] == "bar"


@pytest.mark.asyncio
async def test_get_shared_dataset(client: AsyncClient, db_session: AsyncSession):
    """Test getting a specific shared dataset by ID."""
    # Create test shared dataset
    shared_dataset = SharedDataset(
        id="test-get-ds",
        name="Test Get Dataset",
        instrument_id="TEST.TEST_VENUE",
        venue="TEST_VENUE",
        data_type="bar",
        bar_spec="1-MINUTE-LAST",
        file_path="/data/shared/test_get.parquet",
        row_count=5000,
    )
    db_session.add(shared_dataset)
    await db_session.commit()

    # Make request
    response = await client.get(f"/api/public/datasets/{shared_dataset.id}")
    assert response.status_code == 200

    data = response.json()
    assert data["id"] == shared_dataset.id
    assert data["name"] == "Test Get Dataset"
    assert data["row_count"] == 5000


@pytest.mark.asyncio
async def test_get_nonexistent_shared_dataset(client: AsyncClient):
    """Test getting a non-existent shared dataset."""
    response = await client.get("/api/public/datasets/nonexistent-id")
    assert response.status_code == 404
