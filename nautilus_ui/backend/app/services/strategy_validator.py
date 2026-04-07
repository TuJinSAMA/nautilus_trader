# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""AST whitelist-based strategy code validator."""

import ast
from dataclasses import dataclass
from typing import List


ALLOWED_MODULES = frozenset(
    {
        "nautilus_trader",
        "decimal",
        "pandas",
        "numpy",
        "dataclasses",
        "typing",
        "enum",
        "math",
    }
)

REQUIRED_BASE_CLASSES = {"Strategy"}


@dataclass
class ValidationResult:
    """Result of strategy code validation."""

    valid: bool
    error: str = ""
    warnings: List[str] | None = None


class StrategySecurityVisitor(ast.NodeVisitor):
    """AST visitor that validates strategy code against a whitelist of allowed imports."""

    def __init__(self) -> None:
        self.errors: List[str] = []
        self.has_strategy_class = False

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root_module = alias.name.split(".")[0]
            if root_module not in ALLOWED_MODULES:
                self.errors.append(
                    f"Forbidden import: '{alias.name}' (only {', '.join(sorted(ALLOWED_MODULES))} allowed)"
                )
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.module:
            root_module = node.module.split(".")[0]
            if root_module not in ALLOWED_MODULES:
                self.errors.append(
                    f"Forbidden import: 'from {node.module}' (only {', '.join(sorted(ALLOWED_MODULES))} allowed)"
                )
        self.generic_visit(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        for base in node.bases:
            base_name = None
            if isinstance(base, ast.Name):
                base_name = base.id
            elif isinstance(base, ast.Attribute):
                base_name = base.attr
            if base_name in REQUIRED_BASE_CLASSES:
                self.has_strategy_class = True
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if isinstance(node.func, ast.Name) and node.func.id in {
            "eval",
            "exec",
            "compile",
            "__import__",
            "open",
        }:
            self.errors.append(f"Forbidden builtin call: '{node.func.id}()'")
        if isinstance(node.func, ast.Attribute) and node.func.attr in {
            "system",
            "popen",
            "exec",
        }:
            self.errors.append(f"Forbidden method call: '.{node.func.attr}()'")
        self.generic_visit(node)


def validate_strategy(code: str) -> ValidationResult:
    """Validate strategy code using AST whitelist analysis.

    Args:
        code: Python source code to validate

    Returns:
        ValidationResult with valid status and any errors/warnings
    """
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return ValidationResult(valid=False, error=f"Syntax error: {e}")

    visitor = StrategySecurityVisitor()
    visitor.visit(tree)

    if visitor.errors:
        return ValidationResult(valid=False, error="; ".join(visitor.errors))

    if not visitor.has_strategy_class:
        return ValidationResult(
            valid=False, error="Code must define a class inheriting from Strategy"
        )

    return ValidationResult(valid=True, warnings=None)
