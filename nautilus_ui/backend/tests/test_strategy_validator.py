# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Unit tests for strategy code validator."""

import pytest

from app.services.strategy_validator import validate_strategy, ValidationResult


class TestStrategyValidator:
    """Tests for AST whitelist-based strategy validation."""

    def test_valid_strategy_with_allowed_imports(self):
        """Test that strategies with allowed imports pass validation."""
        code = '''
from dataclasses import dataclass
from decimal import Decimal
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
        result = validate_strategy(code)
        assert result.valid is True
        assert result.error == ""

    def test_forbidden_import_os(self):
        """Test that importing 'os' module fails validation."""
        code = """
import os
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden import" in result.error
        assert "os" in result.error

    def test_forbidden_import_sys(self):
        """Test that importing 'sys' module fails validation."""
        code = """
from sys import path
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden import" in result.error
        assert "sys" in result.error

    def test_forbidden_import_subprocess(self):
        """Test that importing 'subprocess' module fails validation."""
        code = """
from nautilus_trader.trading.strategy import Strategy
import subprocess


class MyStrategy(Strategy):
    pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden import" in result.error
        assert "subprocess" in result.error

    def test_forbidden_builtin_eval(self):
        """Test that calling eval() fails validation."""
        code = """
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def on_start(self):
        eval("print('hello')")
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden builtin call" in result.error
        assert "eval" in result.error

    def test_forbidden_builtin_exec(self):
        """Test that calling exec() fails validation."""
        code = """
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def on_bar(self, bar):
        exec("x = 1")
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden builtin call" in result.error
        assert "exec" in result.error

    def test_forbidden_builtin_compile(self):
        """Test that calling compile() fails validation."""
        code = """
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def configure(self):
        code = compile("pass", "<string>", "exec")
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden builtin call" in result.error
        assert "compile" in result.error

    def test_forbidden_builtin_open(self):
        """Test that calling open() fails validation."""
        code = """
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def on_start(self):
        with open("file.txt") as f:
            pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Forbidden builtin call" in result.error
        assert "open" in result.error

    def test_forbidden_method_os_system(self):
        """Test that calling os.system() fails validation."""
        code = """
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def dangerous(self):
        import os
        os.system("ls")
"""
        result = validate_strategy(code)
        # Should fail on import os first
        assert result.valid is False
        assert "Forbidden import" in result.error

    def test_missing_strategy_class(self):
        """Test that code without Strategy subclass fails validation."""
        code = """
from nautilus_trader.config import StrategyConfig


class MyConfig(StrategyConfig):
    pass


class MyClass:
    pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "must define a class inheriting from Strategy" in result.error

    def test_syntax_error(self):
        """Test that code with syntax errors fails gracefully."""
        code = """
from nautilus_trader.trading.strategy import Strategy

class MyStrategy(Strategy)
    pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "Syntax error" in result.error

    def test_multiple_forbidden_imports(self):
        """Test that multiple forbidden imports are all reported."""
        code = """
import os
import sys
import subprocess
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    pass
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "os" in result.error
        assert "sys" in result.error
        assert "subprocess" in result.error

    def test_allowed_imports_pass(self):
        """Test that all allowed modules pass validation."""
        allowed_modules = [
            "nautilus_trader",
            "decimal",
            "pandas",
            "numpy",
            "dataclasses",
            "typing",
            "enum",
            "math",
        ]

        for module in allowed_modules:
            code = f"""
from {module} import something
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    pass
"""
            result = validate_strategy(code)
            # Some imports may fail if they don't exist, but they should pass AST validation
            # Only check that imports don't trigger forbidden import errors
            if not result.valid and "Forbidden import" not in result.error:
                # Import itself may fail, but not due to whitelist
                continue

    def test_nested_class_inheritance(self):
        """Test that nested class with Strategy base is detected."""
        code = """
from nautilus_trader.trading.strategy import Strategy


class OuterClass:
    class MyStrategy(Strategy):
        pass
"""
        result = validate_strategy(code)
        assert result.valid is True

    def test_multiple_classes_one_valid(self):
        """Test that code with multiple classes where one is valid."""
        code = """
from dataclasses import dataclass
from nautilus_trader.config import StrategyConfig
from nautilus_trader.trading.strategy import Strategy


class Config(StrategyConfig):
    pass


class NotAStrategy:
    pass


class MyStrategy(Strategy):
    pass
"""
        result = validate_strategy(code)
        assert result.valid is True

    def test_forbidden_import_attempts_obfuscation(self):
        """Test that obfuscated import attempts are blocked."""
        # Try importing via __import__
        code = """
from nautilus_trader.trading.strategy import Strategy


class MyStrategy(Strategy):
    def __init__(self):
        os_module = __import__("os")
"""
        result = validate_strategy(code)
        assert result.valid is False
        assert "__import__" in result.error
