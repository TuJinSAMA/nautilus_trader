# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Strategy module writer service."""

import sys
from pathlib import Path
from typing import Tuple

from app.services.strategy_validator import validate_strategy


STRATEGIES_BASE_DIR = Path("strategies")


class StrategyWriterError(Exception):
    """Error writing strategy module."""



def write_strategy_module(
    user_id: str,
    strategy_name: str,
    source_code: str,
    module_name: str,
    class_name: str,
    config_class_name: str,
) -> Tuple[str, str]:
    """
    Write a strategy module to disk after validation.

    Args:
        user_id: User ID creating the strategy
        strategy_name: Human-readable strategy name
        source_code: Python source code for the strategy
        module_name: Python module name (without .py extension)
        class_name: Strategy class name
        config_class_name: Strategy config class name

    Returns:
        Tuple of (file_path, module_import_path)

    Raises:
        StrategyWriterError: If validation fails or write fails
    """
    validation_result = validate_strategy(source_code)
    if not validation_result.valid:
        raise StrategyWriterError(f"Strategy validation failed: {validation_result.error}")

    user_strategy_dir = STRATEGIES_BASE_DIR / f"user_{user_id}"
    user_strategy_dir.mkdir(parents=True, exist_ok=True)

    file_path = user_strategy_dir / f"{module_name}.py"

    try:
        file_path.write_text(source_code, encoding="utf-8")
    except OSError as e:
        raise StrategyWriterError(f"Failed to write strategy file: {e}")

    module_import_path = f"user_{user_id}.{module_name}"

    if str(user_strategy_dir) not in sys.path:
        sys.path.insert(0, str(user_strategy_dir.parent))

    return str(file_path.absolute()), module_import_path


def ensure_strategy_dir(user_id: str) -> Path:
    """
    Ensure the user's strategy directory exists.

    Args:
        user_id: User ID

    Returns:
        Path to the user's strategy directory
    """
    user_strategy_dir = STRATEGIES_BASE_DIR / f"user_{user_id}"
    user_strategy_dir.mkdir(parents=True, exist_ok=True)
    return user_strategy_dir


def delete_strategy_module(user_id: str, module_name: str) -> None:
    """
    Delete a strategy module file.

    Args:
        user_id: User ID
        module_name: Python module name (without .py extension)

    Raises:
        StrategyWriterError: If deletion fails
    """
    file_path = STRATEGIES_BASE_DIR / f"user_{user_id}" / f"{module_name}.py"

    if not file_path.exists():
        raise StrategyWriterError(f"Strategy file not found: {file_path}")

    try:
        file_path.unlink()
    except OSError as e:
        raise StrategyWriterError(f"Failed to delete strategy file: {e}")


def get_strategy_module_path(user_id: str, module_name: str) -> Path:
    """
    Get the filesystem path for a strategy module.

    Args:
        user_id: User ID
        module_name: Python module name (without .py extension)

    Returns:
        Path to the strategy module file
    """
    return STRATEGIES_BASE_DIR / f"user_{user_id}" / f"{module_name}.py"
