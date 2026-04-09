# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""File upload API endpoints for CSV/Excel data processing."""

import uuid
from pathlib import Path
from typing import List

from fastapi import APIRouter
from fastapi import Depends
from fastapi import File
from fastapi import HTTPException
from fastapi import UploadFile
from fastapi import status
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy import select

from app.api.auth import get_current_user
from app.config import settings
from app.database import async_session_maker
from app.models import Instrument
from app.models import User


router = APIRouter()

# Directory for uploaded files (from config)
UPLOADS_DIR = Path(settings.uploads_dir)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


class ColumnInfo(BaseModel):
    """Information about a column in the uploaded file."""

    name: str
    dtype: str
    sample_values: List[str]


class UploadResponse(BaseModel):
    """Response after successful file upload."""

    upload_id: str
    filename: str
    file_type: str
    rows: int
    columns: List[ColumnInfo]
    file_path: str


class FieldMapping(BaseModel):
    """Field mapping from user columns to Nautilus schema."""

    user_column: str
    nautilus_field: str


@router.post("/", response_model=UploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_file(
    file: UploadFile = File(...),
    instrument_id: str | None = None,
    current_user: User = Depends(get_current_user),
) -> dict:
    """
    Upload CSV or Excel file for data processing.

    Files are stored in user-specific directories and parsed to extract
    column information for field mapping.

    Args:
        file: Uploaded file (CSV or Excel)
        instrument_id: Optional instrument ID to associate with this data
        current_user: Authenticated user

    Returns:
        Upload metadata including column information
    """
    import pandas as pd

    # Validate file type
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No filename provided",
        )

    filename = file.filename.lower()
    if not (filename.endswith(".csv") or filename.endswith(".xlsx") or filename.endswith(".xls")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type. Only CSV and Excel files are supported.",
        )

    # Create user-specific directory
    user_data_dir = UPLOADS_DIR / f"user_{current_user.id}"
    user_data_dir.mkdir(parents=True, exist_ok=True)

    # Generate unique upload ID
    upload_id = str(uuid.uuid4())

    # Save file
    file_extension = Path(file.filename).suffix
    saved_filename = f"{upload_id}{file_extension}"
    file_path = user_data_dir / saved_filename

    try:
        # Read file content
        content = await file.read()

        # Save to disk
        with open(file_path, "wb") as f:
            f.write(content)

        # Parse file with pandas
        try:
            if filename.endswith(".csv"):
                df = pd.read_csv(file_path)
                file_type = "CSV"
            else:  # Excel
                df = pd.read_excel(file_path)
                file_type = "Excel"

        except Exception as e:
            # Clean up file if parsing fails
            if file_path.exists():
                file_path.unlink()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to parse file: {e!s}",
            )

        # Extract column information
        columns = []
        for col in df.columns:
            # Get sample values (first 5 non-null values)
            sample_values = df[col].dropna().head(5).astype(str).tolist()
            columns.append(
                ColumnInfo(
                    name=str(col),
                    dtype=str(df[col].dtype),
                    sample_values=sample_values,
                )
            )

        # If instrument_id is provided, validate it exists (public or user's)
        if instrument_id:
            async with async_session_maker() as session:
                result = await session.execute(
                    select(Instrument).where(
                        Instrument.id == instrument_id,
                        or_(
                            Instrument.user_id == current_user.id,
                            Instrument.is_public.is_(True),
                        ),
                    )
                )
                instrument = result.scalar_one_or_none()
                if not instrument:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Instrument not found",
                    )

        return UploadResponse(
            upload_id=upload_id,
            filename=file.filename,
            file_type=file_type,
            rows=len(df),
            columns=columns,
            file_path=str(file_path),
        )

    except HTTPException:
        raise
    except Exception as e:
        # Clean up file if upload fails
        if file_path.exists():
            file_path.unlink()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload file: {e!s}",
        )


@router.get("/{upload_id}", status_code=status.HTTP_200_OK)
async def get_upload_info(upload_id: str, current_user: User = Depends(get_current_user)) -> dict:
    """
    Get information about an uploaded file.

    Args:
        upload_id: Upload ID from previous upload
        current_user: Authenticated user

    Returns:
        File metadata and column information
    """
    import pandas as pd

    user_data_dir = UPLOADS_DIR / f"user_{current_user.id}"

    # Find file with upload_id
    upload_files = list(user_data_dir.glob(f"{upload_id}.*"))
    if not upload_files:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Upload not found",
        )

    file_path = upload_files[0]
    filename = file_path.name

    # Parse file
    try:
        if filename.endswith(".csv"):
            df = pd.read_csv(file_path)
            file_type = "CSV"
        else:
            df = pd.read_excel(file_path)
            file_type = "Excel"

        # Extract column information
        columns = []
        for col in df.columns:
            sample_values = df[col].dropna().head(5).astype(str).tolist()
            columns.append(
                ColumnInfo(
                    name=str(col),
                    dtype=str(df[col].dtype),
                    sample_values=sample_values,
                )
            )

        return {
            "upload_id": upload_id,
            "filename": filename,
            "file_type": file_type,
            "rows": len(df),
            "columns": columns,
            "file_path": str(file_path),
        }

    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to read file: {e!s}",
        )
