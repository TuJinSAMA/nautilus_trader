# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""End-to-end tests for Phase 2: Data Pipeline"""

import os
import tempfile
import uuid

import pytest
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete

from app.main import app
from app.database import async_session_maker
from app.models import User, Instrument


@pytest.fixture
async def client():
    """Create async HTTP client for testing"""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=30.0
    ) as ac:
        yield ac


@pytest.fixture
async def auth_token(client):
    """Create user and return auth token"""
    # Use unique email for each test
    unique_email = f"test_{uuid.uuid4()}@example.com"

    # Register user
    register_response = await client.post(
        "/api/auth/register", json={"email": unique_email, "password": "testpassword123"}
    )
    assert register_response.status_code == 201

    # Login
    login_response = await client.post(
        "/api/auth/login", json={"email": unique_email, "password": "testpassword123"}
    )
    assert login_response.status_code == 200

    data = login_response.json()
    return data["access_token"]


@pytest.mark.asyncio
async def test_e2e_phase2_workflow(client, auth_token):
    """Test complete Phase 2 workflow: Instrument -> Upload -> Transform"""

    headers = {"Authorization": f"Bearer {auth_token}"}

    # Step 1: Get instrument presets
    print("\n=== Step 1: Get Instrument Presets ===")
    presets_response = await client.get("/api/instruments/presets")
    assert presets_response.status_code == 200
    presets = presets_response.json()
    assert len(presets) > 0
    print(f"✓ Got {len(presets)} instrument presets")

    # Step 2: Create instrument from preset
    print("\n=== Step 2: Create Instrument ===")
    btc_preset = next(p for p in presets if "BTC" in p["name"])

    create_instrument_response = await client.post(
        "/api/instruments/",
        headers=headers,
        json={
            "symbol": btc_preset["symbol"],
            "venue": btc_preset["venue"],
            "instrument_id": f"{btc_preset['symbol']}.{btc_preset['venue']}",
            "asset_class": btc_preset["asset_class"],
            "price_precision": btc_preset["price_precision"],
            "size_precision": btc_preset["size_precision"],
            "tick_size": btc_preset["tick_size"],
            "lot_size": btc_preset["lot_size"],
        },
    )
    assert create_instrument_response.status_code == 201
    instrument = create_instrument_response.json()
    instrument_id = instrument["id"]
    print(f"✓ Created instrument: {instrument['symbol']} (ID: {instrument_id})")

    # Step 3: List instruments (verify user isolation)
    print("\n=== Step 3: List Instruments ===")
    list_response = await client.get("/api/instruments/", headers=headers)
    assert list_response.status_code == 200
    instruments = list_response.json()
    assert len(instruments) == 1
    assert instruments[0]["id"] == instrument_id
    print(f"✓ Listed {len(instruments)} instrument(s)")

    # Step 4: Create test CSV file
    print("\n=== Step 4: Create Test CSV Data ===")
    csv_content = """timestamp,open,high,low,close,volume
2024-01-01 00:00:00,42000.50,42500.00,41800.00,42300.00,1000.5
2024-01-01 00:01:00,42300.00,42400.00,42200.00,42350.00,850.3
2024-01-01 00:02:00,42350.00,42600.00,42300.00,42500.00,920.7
2024-01-01 00:03:00,42500.00,42700.00,42450.00,42650.00,1100.2
2024-01-01 00:04:00,42650.00,42800.00,42600.00,42750.00,780.6
"""

    # Create temporary CSV file
    with tempfile.NamedTemporaryFile(mode="w", suffix=".csv", delete=False) as f:
        f.write(csv_content)
        csv_file_path = f.name

    try:
        # Step 5: Upload CSV file
        print("\n=== Step 5: Upload CSV File ===")
        with open(csv_file_path, "rb") as csv_file:
            upload_response = await client.post(
                "/api/upload/",
                headers=headers,
                files={"file": ("test_btc_data.csv", csv_file, "text/csv")},
                data={"instrument_id": instrument_id},
            )

        assert upload_response.status_code == 201
        upload_data = upload_response.json()
        upload_id = upload_data["upload_id"]
        print(f"✓ Uploaded file: {upload_data['filename']}")
        print(f"  - File type: {upload_data['file_type']}")
        print(f"  - Rows: {upload_data['rows']}")
        print(f"  - Columns: {len(upload_data['columns'])}")

        # Step 6: Verify column extraction
        print("\n=== Step 6: Verify Column Extraction ===")
        assert len(upload_data["columns"]) == 6
        column_names = [col["name"] for col in upload_data["columns"]]
        assert "timestamp" in column_names
        assert "open" in column_names
        assert "high" in column_names
        assert "low" in column_names
        assert "close" in column_names
        assert "volume" in column_names

        for col in upload_data["columns"]:
            print(f"  - {col['name']}: {col['dtype']} (sample: {col['sample_values'][:2]})")
        print("✓ Column extraction successful")

        # Step 7: Get upload info
        print("\n=== Step 7: Get Upload Info ===")
        info_response = await client.get(f"/api/upload/{upload_id}", headers=headers)
        assert info_response.status_code == 200
        info_data = info_response.json()
        assert info_data["upload_id"] == upload_id
        assert info_data["filename"].endswith(".csv")
        print(f"✓ Retrieved upload info for {info_data['filename']}")

        # Step 8: Get specific instrument
        print("\n=== Step 8: Get Specific Instrument ===")
        get_instrument_response = await client.get(
            f"/api/instruments/{instrument_id}", headers=headers
        )
        assert get_instrument_response.status_code == 200
        instrument_data = get_instrument_response.json()
        assert instrument_data["id"] == instrument_id
        assert instrument_data["symbol"] == btc_preset["symbol"]
        print(f"✓ Retrieved instrument: {instrument_data['symbol']}")

        # Step 9: Delete instrument (cleanup)
        print("\n=== Step 9: Delete Instrument ===")
        delete_response = await client.delete(f"/api/instruments/{instrument_id}", headers=headers)
        assert delete_response.status_code == 204
        print("✓ Deleted instrument")

        # Verify deletion
        list_response = await client.get("/api/instruments/", headers=headers)
        assert len(list_response.json()) == 0
        print("✓ Instrument deletion verified")

    finally:
        # Clean up temporary file
        if os.path.exists(csv_file_path):
            os.unlink(csv_file_path)


@pytest.mark.asyncio
async def test_instrument_duplicate_prevention(client, auth_token):
    """Test that duplicate instruments are prevented"""

    headers = {"Authorization": f"Bearer {auth_token}"}

    # Create first instrument
    create_response1 = await client.post(
        "/api/instruments/",
        headers=headers,
        json={
            "symbol": "ETH/USDT",
            "venue": "BINANCE",
            "instrument_id": "ETH/USDT.BINANCE",
            "asset_class": "CRYPTO",
            "price_precision": 2,
            "size_precision": 5,
            "tick_size": "0.01",
            "lot_size": "0.00001",
        },
    )
    assert create_response1.status_code == 201
    instrument1 = create_response1.json()

    # Try to create duplicate instrument
    create_response2 = await client.post(
        "/api/instruments/",
        headers=headers,
        json={
            "symbol": "ETH/USDT",
            "venue": "BINANCE",
            "instrument_id": "ETH/USDT.BINANCE",
            "asset_class": "CRYPTO",
            "price_precision": 2,
            "size_precision": 5,
            "tick_size": "0.01",
            "lot_size": "0.00001",
        },
    )
    assert create_response2.status_code == 400
    error_data = create_response2.json()
    assert "already exists" in error_data["detail"].lower()
    print("✓ Duplicate prevention working correctly")


@pytest.mark.asyncio
async def test_file_type_validation(client, auth_token):
    """Test that only CSV and Excel files are accepted"""

    headers = {"Authorization": f"Bearer {auth_token}"}

    # Create a text file (invalid)
    with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", delete=False) as f:
        f.write("This is a text file")
        txt_file_path = f.name

    try:
        with open(txt_file_path, "rb") as txt_file:
            upload_response = await client.post(
                "/api/upload/",
                headers=headers,
                files={"file": ("test.txt", txt_file, "text/plain")},
            )

        assert upload_response.status_code == 400
        error_data = upload_response.json()
        assert "unsupported file type" in error_data["detail"].lower()
        print("✓ Invalid file type rejected correctly")

    finally:
        if os.path.exists(txt_file_path):
            os.unlink(txt_file_path)


@pytest.mark.asyncio
async def test_excel_file_upload(client, auth_token):
    """Test Excel file upload"""

    headers = {"Authorization": f"Bearer {auth_token}"}

    # Create a simple Excel file
    try:
        import pandas as pd

        df = pd.DataFrame(
            {
                "timestamp": ["2024-01-01 00:00:00", "2024-01-01 00:01:00"],
                "open": [100.0, 101.0],
                "high": [102.0, 103.0],
                "low": [99.0, 100.0],
                "close": [101.5, 102.5],
                "volume": [1000, 1100],
            }
        )

        with tempfile.NamedTemporaryFile(suffix=".xlsx", delete=False) as f:
            excel_file_path = f.name
            df.to_excel(excel_file_path, index=False)

        with open(excel_file_path, "rb") as excel_file:
            upload_response = await client.post(
                "/api/upload/",
                headers=headers,
                files={
                    "file": (
                        "test.xlsx",
                        excel_file,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )

        assert upload_response.status_code == 201
        upload_data = upload_response.json()
        assert upload_data["file_type"] == "Excel"
        assert upload_data["rows"] == 2
        assert len(upload_data["columns"]) == 6
        print("✓ Excel file upload successful")

    finally:
        if "excel_file_path" in locals() and os.path.exists(excel_file_path):
            os.unlink(excel_file_path)


if __name__ == "__main__":
    # Run tests manually
    import sys

    pytest.main([__file__, "-v", "-s"] + sys.argv[1:])
