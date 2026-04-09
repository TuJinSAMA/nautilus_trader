# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""AST-based strategy source code parser utilities."""

import ast


class StrategyParseError(Exception):
    """Error parsing strategy source code."""


def extract_class_names(source_code: str) -> tuple[str, str]:
    """
    Extract Strategy and Config class names from strategy source code.

    Parses the source code using AST to find the first class inheriting from
    ``Strategy`` and the first class inheriting from ``StrategyConfig``.

    Args:
        source_code: Python source code for the strategy module.

    Returns:
        Tuple of (strategy_class_name, config_class_name).
        If no config class is found, defaults to ``{strategy_class_name}Config``.

    Raises:
        StrategyParseError: If source has syntax errors or no Strategy subclass.
    """
    try:
        tree = ast.parse(source_code)
    except SyntaxError as e:
        raise StrategyParseError(f"Syntax error in source code: {e}") from e

    strategy_class_names: list[str] = []
    config_class_names: list[str] = []

    for node in ast.walk(tree):
        if not isinstance(node, ast.ClassDef):
            continue
        for base in node.bases:
            base_name = None
            if isinstance(base, ast.Name):
                base_name = base.id
            elif isinstance(base, ast.Attribute):
                base_name = base.attr

            if base_name == "Strategy":
                strategy_class_names.append(node.name)
            elif base_name == "StrategyConfig":
                config_class_names.append(node.name)

    if not strategy_class_names:
        raise StrategyParseError(
            "No Strategy class found in source code. "
            "Code must define a class inheriting from Strategy."
        )

    strategy_class_name = strategy_class_names[0]
    config_class_name = (
        config_class_names[0]
        if config_class_names
        else f"{strategy_class_name}Config"
    )

    return strategy_class_name, config_class_name
