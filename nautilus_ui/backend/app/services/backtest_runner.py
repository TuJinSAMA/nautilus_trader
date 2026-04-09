# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""
Backtest subprocess runner service.

Architecture:
- Each backtest runs in an isolated multiprocessing.Process (BacktestNode is unsendable).
- The subprocess writes progress to results/{task_id}.progress.json as it runs.
- On completion the subprocess writes results to results/{task_id}.result.json.
- The FastAPI process reads these files for SSE streaming and final DB updates.
- A background asyncio task polls for completed subprocesses and persists results to DB.
"""

import importlib.util
import json
import multiprocessing as mp
from datetime import datetime
from pathlib import Path
from typing import Any


# ---------------------------------------------------------------------------
# Directory constants (relative to CWD, i.e. nautilus_ui/backend)
# ---------------------------------------------------------------------------

RESULTS_DIR = Path("results")
RUNNERS_DIR = Path("runners")

# Map user-facing data type names to fully-qualified Nautilus class paths
_DATA_CLS_MAP: dict[str, str] = {
    "bar": "nautilus_trader.model.data:Bar",
    "quote_tick": "nautilus_trader.model.data:QuoteTick",
    "trade_tick": "nautilus_trader.model.data:TradeTick",
}

# In-memory registry of running tasks: task_id → {process, user_id, started_at}
_active_tasks: dict[str, dict[str, Any]] = {}


# ---------------------------------------------------------------------------
# Subprocess helpers (run inside child process – no asyncio)
# ---------------------------------------------------------------------------


def _write_progress(
    progress_file: Path,
    task_id: str,
    progress: float,
    message: str,
    status: str = "running",
) -> None:
    """Atomically write a progress snapshot to disk."""
    data = {
        "task_id": task_id,
        "progress": progress,
        "message": message,
        "status": status,
        "timestamp": datetime.utcnow().isoformat(),
    }
    # Write to a tmp file then rename for atomicity
    tmp = progress_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(progress_file)


def subprocess_run_backtest(
    task_id: str,
    runner_script_path: str,
    result_dir: str,
) -> None:
    """
    Target function for multiprocessing.Process.

    Imports BacktestNode fresh in the child process (required because
    BacktestNode is Rust-native and unsendable across threads/processes).
    Writes progress and result JSON files to *result_dir*.
    """
    progress_file = Path(result_dir) / f"{task_id}.progress.json"
    result_file = Path(result_dir) / f"{task_id}.result.json"

    node = None
    try:
        _write_progress(progress_file, task_id, 0.1, "Loading configuration")

        # Dynamically import the generated runner script
        spec = importlib.util.spec_from_file_location("runner", runner_script_path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"Cannot load runner script: {runner_script_path}")
        runner_module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(runner_module)  # type: ignore[union-attr]

        _write_progress(progress_file, task_id, 0.3, "Building backtest engine")

        from nautilus_trader.backtest.node import BacktestNode

        node = BacktestNode(configs=[runner_module.run_config])
        node.build()

        _write_progress(progress_file, task_id, 0.5, "Running backtest…")

        results = node.run()

        _write_progress(progress_file, task_id, 0.9, "Serialising results")

        result_data: dict[str, Any] = {}
        if results:
            r = results[0]
            result_data = {
                "trader_id": r.trader_id,
                "run_id": r.run_id,
                "elapsed_time": r.elapsed_time,
                "iterations": r.iterations,
                "total_events": r.total_events,
                "total_orders": r.total_orders,
                "total_positions": r.total_positions,
                "stats_pnls": r.stats_pnls,
                "stats_returns": r.stats_returns,
            }

        result_file.write_text(json.dumps(result_data))
        _write_progress(progress_file, task_id, 1.0, "Backtest complete", status="done")

    except Exception as e:
        _write_progress(progress_file, task_id, -1.0, str(e), status="error")
        result_file.write_text(json.dumps({"error": str(e)}))

    finally:
        if node is not None:
            try:
                node.dispose()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# Runner script generation
# ---------------------------------------------------------------------------


def generate_runner_script(
    task_id: str,
    user_id: str,
    strategy_module_name: str,
    strategy_class_name: str,
    strategy_config_class_name: str,
    strategy_config_json: dict,
    instrument_id: str,
    venue_name: str,
    data_type: str,
    catalog_path: str,
    strategies_base_dir: str,
    starting_balance: str = "1_000_000 USD",
    bar_type: str | None = None,
    start_time: str | None = None,
    end_time: str | None = None,
) -> str:
    """
    Generate a self-contained Python runner script for the backtest subprocess.

    The script exposes a ``run_config`` (``BacktestRunConfig``) that the
    subprocess imports and executes via ``BacktestNode``.

    Returns the absolute path to the generated script.
    """
    RUNNERS_DIR.mkdir(parents=True, exist_ok=True)

    data_cls_str = _DATA_CLS_MAP.get(data_type.lower(), "nautilus_trader.model.data:Bar")
    config_json_repr = json.dumps(strategy_config_json)

    # Extract base currency from starting_balance (e.g. "1_000_000 CNY" → "CNY")
    balance_parts = starting_balance.strip().split()
    base_currency = balance_parts[-1] if len(balance_parts) >= 2 else "USD"

    # Build optional data config lines
    data_config_extras: list[str] = []
    if data_type.lower() == "bar" and bar_type:
        # Use bar_types list to avoid the -EXTERNAL suffix duplication in BacktestDataConfig
        data_config_extras.append(f"    bar_types=[{bar_type!r}],")
    if start_time:
        data_config_extras.append(f"    start_time={start_time!r},")
    if end_time:
        data_config_extras.append(f"    end_time={end_time!r},")

    data_config_block = "\n".join(data_config_extras)

    strategy_path_str = f"user_{user_id}.{strategy_module_name}:{strategy_class_name}"
    config_path_str = f"user_{user_id}.{strategy_module_name}:{strategy_config_class_name}"

    script = f"""\
# Auto-generated backtest runner — task_id={task_id}
# Generated at {datetime.utcnow().isoformat()}
import json
import sys
sys.path.insert(0, {strategies_base_dir!r})

from nautilus_trader.backtest.config import (
    BacktestRunConfig,
    BacktestEngineConfig,
    BacktestVenueConfig,
    BacktestDataConfig,
)
from nautilus_trader.common.config import LoggingConfig
from nautilus_trader.trading.config import ImportableStrategyConfig

venue_config = BacktestVenueConfig(
    name={venue_name!r},
    oms_type="NETTING",
    account_type="MARGIN",
    base_currency={base_currency!r},
    starting_balances=[{starting_balance!r}],
)

data_config = BacktestDataConfig(
    catalog_path={catalog_path!r},
    data_cls={data_cls_str!r},
    instrument_id={instrument_id!r},
{data_config_block}
)

strategy_config = ImportableStrategyConfig(
    strategy_path={strategy_path_str!r},
    config_path={config_path_str!r},
    config=json.loads({config_json_repr!r}),
)

engine_config = BacktestEngineConfig(
    strategies=[strategy_config],
    logging=LoggingConfig(log_level="ERROR"),
)

run_config = BacktestRunConfig(
    venues=[venue_config],
    data=[data_config],
    engine=engine_config,
)
"""

    script_path = RUNNERS_DIR / f"{task_id}_runner.py"
    script_path.write_text(script)
    return str(script_path.absolute())


# ---------------------------------------------------------------------------
# Progress / result file readers
# ---------------------------------------------------------------------------


def read_progress(task_id: str) -> dict | None:
    """Return the latest progress snapshot for *task_id*, or None."""
    path = RESULTS_DIR / f"{task_id}.progress.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


def read_result(task_id: str) -> dict | None:
    """Return the result data for a completed *task_id*, or None."""
    path = RESULTS_DIR / f"{task_id}.result.json"
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text())
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Task lifecycle
# ---------------------------------------------------------------------------


def launch_backtest(
    task_id: str,
    user_id: str,
    runner_script_path: str,
) -> mp.Process:
    """
    Spawn the backtest subprocess and register it in *_active_tasks*.

    Returns the spawned ``Process`` object.
    """
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)

    process = mp.Process(
        target=subprocess_run_backtest,
        args=(task_id, runner_script_path, str(RESULTS_DIR.absolute())),
        daemon=True,
        name=f"backtest-{task_id[:8]}",
    )
    process.start()

    _active_tasks[task_id] = {
        "process": process,
        "user_id": user_id,
        "started_at": datetime.utcnow(),
    }
    return process


def is_task_alive(task_id: str) -> bool:
    """Return True if the subprocess for *task_id* is still running."""
    entry = _active_tasks.get(task_id)
    if entry is None:
        return False
    return entry["process"].is_alive()


def terminate_task(task_id: str) -> None:
    """Forcefully terminate a running subprocess and remove it from the registry."""
    entry = _active_tasks.pop(task_id, None)
    if entry is None:
        return
    process: mp.Process = entry["process"]
    if process.is_alive():
        process.terminate()
        process.join(timeout=5)
        if process.is_alive():
            process.kill()


def get_active_task_ids() -> list[str]:
    """Return IDs of all tasks currently registered (may include just-finished ones)."""
    return list(_active_tasks.keys())


# ---------------------------------------------------------------------------
# Metrics extraction helpers
# ---------------------------------------------------------------------------


def extract_metrics(result_data: dict) -> dict[str, float | None]:
    """
    Extract key performance metrics from a BacktestResult dict.

    NautilusTrader stores P&L stats in ``stats_pnls`` (keyed by currency) and
    return stats in ``stats_returns``.  We extract best-effort values.
    """
    stats_returns: dict = result_data.get("stats_returns", {})
    stats_pnls: dict = result_data.get("stats_pnls", {})

    # Pick the first currency's pnl stats if available
    pnl_stats: dict = {}
    if stats_pnls:
        pnl_stats = next(iter(stats_pnls.values()), {})

    def _get(d: dict, *keys: str) -> float | None:
        for k in keys:
            v = d.get(k)
            if v is not None:
                try:
                    return float(v)
                except (TypeError, ValueError):
                    continue
        return None

    return {
        "total_return": _get(pnl_stats, "PnL% (total)", "PnL%", "Total PnL%"),
        "sharpe_ratio": _get(stats_returns, "Sharpe Ratio (252 days)", "Sharpe Ratio"),
        "max_drawdown": _get(stats_returns, "Max Drawdown", "Max Drawdown%"),
        "win_rate": _get(pnl_stats, "Win Rate", "Win Rate%"),
        "total_trades": result_data.get("total_positions"),
    }
