# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Unit tests for strategy writer service."""

import os
import tempfile
from pathlib import Path

import pytest

from app.services.strategy_writer import (
    delete_strategy_module,
    ensure_strategy_dir,
    get_strategy_module_path,
    write_strategy_module,
    StrategyWriterError,
)


class TestWriteStrategyModule:
    """Tests for write_strategy_module function."""

    def test_write_valid_strategy(self, tmp_path):
        """Test writing a valid strategy module."""
        valid_code = '''
from dataclasses import dataclass
from nautilus_trader.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy


@dataclass(frozen=True)
class MyStrategyConfig(StrategyConfig):
    fast_period: int = 10
    slow_period: int = 20


class MyStrategy(Strategy):
    """A valid strategy."""
    
    def on_start(self):
        pass
    
    def on_bar(self, bar):
        pass
    
    def on_stop(self):
        pass
'''
        file_path, module_import_path = write_strategy_module(
            user_id="test_user_123",
            strategy_name="Test Strategy",
            source_code=valid_code,
            module_name="test_strategy_module",
            class_name="MyStrategy",
            config_class_name="MyStrategyConfig",
        )

        assert Path(file_path).exists()
        assert "test_user_123" in file_path
        assert "test_strategy_module.py" in file_path
        assert module_import_path == "user_test_user_123.test_strategy_module"

        content = Path(file_path).read_text()
        assert content == valid_code

        Path(file_path).unlink()

    def test_write_invalid_strategy_blocked(self, tmp_path):
        """Test that invalid strategy code is blocked."""
        invalid_code = """
import os
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def dangerous(self):
        os.system("rm -rf /")
"""
        with pytest.raises(StrategyWriterError) as exc_info:
            write_strategy_module(
                user_id="test_user",
                strategy_name="Invalid Strategy",
                source_code=invalid_code,
                module_name="invalid_strategy",
                class_name="MyStrategy",
                config_class_name="MyStrategyConfig",
            )

        assert "Strategy validation failed" in str(exc_info.value)
        assert "Forbidden import" in str(exc_info.value)

    def test_write_strategy_with_syntax_error(self, tmp_path):
        """Test that strategy with syntax error is blocked."""
        syntax_error_code = """
from nautilus_trader.trading.strategy import Strategy

class MyStrategy(Strategy)
    pass
"""
        with pytest.raises(StrategyWriterError) as exc_info:
            write_strategy_module(
                user_id="test_user",
                strategy_name="Syntax Error Strategy",
                source_code=syntax_error_code,
                module_name="syntax_error_strategy",
                class_name="MyStrategy",
                config_class_name="MyStrategyConfig",
            )

        assert "Strategy validation failed" in str(exc_info.value)
        assert "Syntax error" in str(exc_info.value)

    def test_write_strategy_missing_strategy_class(self, tmp_path):
        """Test that strategy without Strategy subclass is blocked."""
        no_strategy_code = """
from nautilus_trader.config import StrategyConfig


class MyConfig(StrategyConfig):
    pass


class MyClass:
    pass
"""
        with pytest.raises(StrategyWriterError) as exc_info:
            write_strategy_module(
                user_id="test_user",
                strategy_name="No Strategy Class",
                source_code=no_strategy_code,
                module_name="no_strategy_class",
                class_name="MyClass",
                config_class_name="MyConfig",
            )

        assert "must define a class inheriting from Strategy" in str(exc_info.value)

    def test_write_strategy_creates_directory(self, tmp_path):
        """Test that writing strategy creates user directory if needed."""
        valid_code = """
from nautilus_trader.trading.strategy import Strategy


class TestStrategy(Strategy):
    pass
"""
        unique_user_id = f"new_user_{os.getpid()}"

        file_path, _ = write_strategy_module(
            user_id=unique_user_id,
            strategy_name="Test Strategy",
            source_code=valid_code,
            module_name="test_module",
            class_name="TestStrategy",
            config_class_name="TestStrategyConfig",
        )

        assert Path(file_path).exists()
        parent_dir = Path(file_path).parent
        assert parent_dir.name == f"user_{unique_user_id}"

        Path(file_path).unlink()
        parent_dir.rmdir()


class TestDeleteStrategyModule:
    """Tests for delete_strategy_module function."""

    def test_delete_existing_strategy(self, tmp_path):
        """Test deleting an existing strategy module."""
        valid_code = """
from nautilus_trader.trading.strategy import Strategy


class TempStrategy(Strategy):
    pass
"""
        file_path, _ = write_strategy_module(
            user_id="delete_test_user",
            strategy_name="Temp Strategy",
            source_code=valid_code,
            module_name="temp_strategy",
            class_name="TempStrategy",
            config_class_name="TempStrategyConfig",
        )

        assert Path(file_path).exists()

        delete_strategy_module(user_id="delete_test_user", module_name="temp_strategy")

        assert not Path(file_path).exists()

    def test_delete_nonexistent_strategy_raises_error(self, tmp_path):
        """Test that deleting non-existent strategy raises error."""
        with pytest.raises(StrategyWriterError) as exc_info:
            delete_strategy_module(user_id="nonexistent_user", module_name="nonexistent_module")

        assert "Strategy file not found" in str(exc_info.value)


class TestEnsureStrategyDir:
    """Tests for ensure_strategy_dir function."""

    def test_ensure_existing_directory(self, tmp_path):
        """Test ensuring an existing directory."""
        user_id = "existing_user"

        dir_path1 = ensure_strategy_dir(user_id)
        dir_path2 = ensure_strategy_dir(user_id)

        assert dir_path1 == dir_path2
        assert dir_path1.exists()
        assert dir_path1.name == f"user_{user_id}"

        dir_path1.rmdir()

    def test_ensure_new_directory(self, tmp_path):
        """Test ensuring a new directory."""
        user_id = f"new_user_{os.getpid()}"

        dir_path = ensure_strategy_dir(user_id)

        assert dir_path.exists()
        assert dir_path.is_dir()
        assert dir_path.name == f"user_{user_id}"

        dir_path.rmdir()


class TestGetStrategyModulePath:
    """Tests for get_strategy_module_path function."""

    def test_get_module_path(self):
        """Test getting strategy module path."""
        user_id = "test_user"
        module_name = "my_strategy"

        path = get_strategy_module_path(user_id, module_name)

        assert "strategies" in str(path)
        assert f"user_{user_id}" in str(path)
        assert f"{module_name}.py" in str(path)
        assert path.name == f"{module_name}.py"

    def test_path_format_consistency(self):
        """Test that path format is consistent."""
        user_id = "user123"
        module_name = "strategy_module"

        path = get_strategy_module_path(user_id, module_name)
        expected_str = f"strategies/user_{user_id}/{module_name}.py"

        assert str(path).endswith(expected_str.replace("/", os.sep))
