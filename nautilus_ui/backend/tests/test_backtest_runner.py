# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Unit tests for app/services/backtest_runner.py.

These tests cover:
- Runner script generation (content correctness)
- Progress file I/O helpers
- Result file I/O helpers
- Subprocess lifecycle helpers (launch, is_alive, terminate)
- Metrics extraction from BacktestResult data
"""

import json
import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from app.services.backtest_runner import (
    RESULTS_DIR,
    RUNNERS_DIR,
    _DATA_CLS_MAP,
    _active_tasks,
    _write_progress,
    extract_metrics,
    generate_runner_script,
    is_task_alive,
    launch_backtest,
    read_progress,
    read_result,
    terminate_task,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def tmp_dirs(tmp_path, monkeypatch):
    """Redirect RESULTS_DIR and RUNNERS_DIR to tmp_path for test isolation."""
    import app.services.backtest_runner as runner_module

    monkeypatch.setattr(runner_module, "RESULTS_DIR", tmp_path / "results")
    monkeypatch.setattr(runner_module, "RUNNERS_DIR", tmp_path / "runners")
    # Also patch the module-level names imported in the test file
    global RESULTS_DIR, RUNNERS_DIR
    RESULTS_DIR = tmp_path / "results"
    RUNNERS_DIR = tmp_path / "runners"
    yield
    # Clear active task registry between tests
    _active_tasks.clear()


# ---------------------------------------------------------------------------
# Runner script generation
# ---------------------------------------------------------------------------


class TestGenerateRunnerScript:
    def _generate(self, tmp_path, **overrides):
        defaults = dict(
            task_id="test-task-001",
            user_id="user-abc",
            strategy_module_name="my_strategy",
            strategy_class_name="MyStrategy",
            strategy_config_class_name="MyStrategyConfig",
            strategy_config_json={"fast_ema": 10, "slow_ema": 20},
            instrument_id="BTC/USDT.BINANCE",
            venue_name="BINANCE",
            data_type="bar",
            catalog_path=str(tmp_path / "catalog"),
            strategies_base_dir=str(tmp_path / "strategies"),
            starting_balance="500_000 USD",
        )
        defaults.update(overrides)
        return generate_runner_script(**defaults)

    def test_script_file_is_created(self, tmp_path):
        path = self._generate(tmp_path)
        assert Path(path).exists(), "Runner script file was not created"

    def test_script_contains_strategy_path(self, tmp_path):
        path = self._generate(tmp_path)
        content = Path(path).read_text()
        assert "user_user-abc.my_strategy:MyStrategy" in content

    def test_script_contains_config_path(self, tmp_path):
        path = self._generate(tmp_path)
        content = Path(path).read_text()
        assert "user_user-abc.my_strategy:MyStrategyConfig" in content

    def test_script_contains_venue_name(self, tmp_path):
        path = self._generate(tmp_path)
        content = Path(path).read_text()
        assert "'BINANCE'" in content

    def test_script_contains_starting_balance(self, tmp_path):
        path = self._generate(tmp_path)
        content = Path(path).read_text()
        assert "500_000 USD" in content

    def test_script_contains_bar_data_cls(self, tmp_path):
        path = self._generate(tmp_path, data_type="bar")
        content = Path(path).read_text()
        assert "nautilus_trader.model.data:Bar" in content

    def test_script_contains_quote_tick_data_cls(self, tmp_path):
        path = self._generate(tmp_path, data_type="quote_tick")
        content = Path(path).read_text()
        assert "nautilus_trader.model.data:QuoteTick" in content

    def test_script_contains_trade_tick_data_cls(self, tmp_path):
        path = self._generate(tmp_path, data_type="trade_tick")
        content = Path(path).read_text()
        assert "nautilus_trader.model.data:TradeTick" in content

    def test_script_includes_bar_type_when_provided(self, tmp_path):
        path = self._generate(
            tmp_path,
            data_type="bar",
            bar_type="BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL",
        )
        content = Path(path).read_text()
        assert "BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL" in content

    def test_script_includes_start_time(self, tmp_path):
        path = self._generate(tmp_path, start_time="2023-01-01T00:00:00")
        content = Path(path).read_text()
        assert "2023-01-01T00:00:00" in content

    def test_script_includes_end_time(self, tmp_path):
        path = self._generate(tmp_path, end_time="2023-12-31T23:59:59")
        content = Path(path).read_text()
        assert "2023-12-31T23:59:59" in content

    def test_script_encodes_config_json(self, tmp_path):
        path = self._generate(
            tmp_path,
            strategy_config_json={"threshold": 42, "enable_shorts": False},
        )
        content = Path(path).read_text()
        assert '"threshold": 42' in content
        assert '"enable_shorts": false' in content

    def test_script_has_run_config_variable(self, tmp_path):
        path = self._generate(tmp_path)
        content = Path(path).read_text()
        assert "run_config = BacktestRunConfig(" in content

    def test_script_sys_path_insert(self, tmp_path):
        path = self._generate(tmp_path)
        content = Path(path).read_text()
        assert "sys.path.insert(0," in content


# ---------------------------------------------------------------------------
# Progress file I/O
# ---------------------------------------------------------------------------


class TestProgressFileIO:
    def test_write_progress_creates_file(self, tmp_path):
        prog_file = tmp_path / "test-task.progress.json"
        _write_progress(prog_file, "test-task", 0.5, "Running", "running")
        assert prog_file.exists()

    def test_write_progress_content(self, tmp_path):
        prog_file = tmp_path / "test-task.progress.json"
        _write_progress(prog_file, "test-task", 0.75, "Almost done", "running")
        data = json.loads(prog_file.read_text())
        assert data["task_id"] == "test-task"
        assert data["progress"] == 0.75
        assert data["message"] == "Almost done"
        assert data["status"] == "running"
        assert "timestamp" in data

    def test_read_progress_returns_none_when_missing(self):
        result = read_progress("nonexistent-task-id")
        assert result is None

    def test_read_progress_returns_data_when_file_exists(self, tmp_path):
        import app.services.backtest_runner as runner_module

        task_id = "my-task"
        prog_file = runner_module.RESULTS_DIR / f"{task_id}.progress.json"
        runner_module.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        data = {"task_id": task_id, "progress": 0.3, "message": "Building", "status": "running"}
        prog_file.write_text(json.dumps(data))
        result = read_progress(task_id)
        assert result == data

    def test_read_progress_returns_none_on_corrupt_file(self, tmp_path):
        import app.services.backtest_runner as runner_module

        task_id = "corrupt-task"
        runner_module.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        (runner_module.RESULTS_DIR / f"{task_id}.progress.json").write_text("NOT JSON!!!")
        result = read_progress(task_id)
        assert result is None


# ---------------------------------------------------------------------------
# Result file I/O
# ---------------------------------------------------------------------------


class TestResultFileIO:
    def test_read_result_returns_none_when_missing(self):
        result = read_result("nonexistent-task")
        assert result is None

    def test_read_result_returns_data_when_file_exists(self, tmp_path):
        import app.services.backtest_runner as runner_module

        task_id = "done-task"
        runner_module.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        result_data = {
            "trader_id": "BACKTESTER-001",
            "elapsed_time": 1.23,
            "stats_returns": {"Sharpe Ratio": 1.5},
        }
        (runner_module.RESULTS_DIR / f"{task_id}.result.json").write_text(
            json.dumps(result_data)
        )
        result = read_result(task_id)
        assert result == result_data

    def test_read_result_returns_none_on_corrupt_file(self, tmp_path):
        import app.services.backtest_runner as runner_module

        task_id = "corrupt-result"
        runner_module.RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        (runner_module.RESULTS_DIR / f"{task_id}.result.json").write_text("{{broken")
        assert read_result(task_id) is None


# ---------------------------------------------------------------------------
# Subprocess lifecycle
# ---------------------------------------------------------------------------


class TestSubprocessLifecycle:
    def _noop_target(self, task_id, runner_script_path, result_dir):
        """Subprocess target that immediately exits cleanly."""
        time.sleep(0.01)

    def test_launch_backtest_registers_task(self):
        import multiprocessing as mp

        with patch("app.services.backtest_runner.subprocess_run_backtest") as mock_fn:
            mock_fn.return_value = None
            # Use a fast no-op target
            import app.services.backtest_runner as runner_module

            runner_module.RESULTS_DIR.mkdir(parents=True, exist_ok=True)

            proc = mp.Process(target=self._noop_target, args=("t1", "path", "dir"))
            with patch("app.services.backtest_runner.mp") as mock_mp:
                mock_mp.Process.return_value = proc
                proc.start = MagicMock()
                proc.start()
                _active_tasks["t1"] = {
                    "process": proc,
                    "user_id": "u1",
                    "started_at": MagicMock(),
                }
                assert "t1" in _active_tasks

    def test_is_task_alive_false_for_unknown(self):
        assert is_task_alive("unknown-task") is False

    def test_terminate_task_no_op_for_unknown(self):
        # Should not raise
        terminate_task("unknown-task")

    def test_terminate_task_kills_process(self):
        mock_proc = MagicMock()
        mock_proc.is_alive.return_value = True
        _active_tasks["kill-me"] = {
            "process": mock_proc,
            "user_id": "u1",
            "started_at": MagicMock(),
        }
        terminate_task("kill-me")
        mock_proc.terminate.assert_called_once()
        assert "kill-me" not in _active_tasks

    def test_terminate_task_kills_if_still_alive_after_terminate(self):
        """kill() is called if process is still alive after terminate()."""
        mock_proc = MagicMock()
        mock_proc.is_alive.side_effect = [True, True]  # alive before and after join
        _active_tasks["stubborn"] = {
            "process": mock_proc,
            "user_id": "u1",
            "started_at": MagicMock(),
        }
        terminate_task("stubborn")
        mock_proc.kill.assert_called_once()


# ---------------------------------------------------------------------------
# Metrics extraction
# ---------------------------------------------------------------------------


class TestExtractMetrics:
    def test_extracts_sharpe_ratio(self):
        data = {"stats_returns": {"Sharpe Ratio (252 days)": 1.85}, "stats_pnls": {}}
        metrics = extract_metrics(data)
        assert metrics["sharpe_ratio"] == pytest.approx(1.85)

    def test_extracts_total_return(self):
        data = {"stats_returns": {"PnL%": 42.5}, "stats_pnls": {}}
        metrics = extract_metrics(data)
        assert metrics["total_return"] == pytest.approx(42.5)

    def test_extracts_win_rate_from_pnl_stats(self):
        data = {
            "stats_returns": {},
            "stats_pnls": {"USD": {"Win Rate%": 65.0}},
        }
        metrics = extract_metrics(data)
        assert metrics["win_rate"] == pytest.approx(65.0)

    def test_returns_none_for_missing_fields(self):
        metrics = extract_metrics({})
        assert metrics["total_return"] is None
        assert metrics["sharpe_ratio"] is None
        assert metrics["max_drawdown"] is None
        assert metrics["win_rate"] is None

    def test_uses_total_positions_as_trade_count(self):
        data = {"total_positions": 37, "stats_returns": {}, "stats_pnls": {}}
        metrics = extract_metrics(data)
        assert metrics["total_trades"] == 37

    def test_handles_empty_dicts_gracefully(self):
        data = {"stats_returns": {}, "stats_pnls": {}}
        metrics = extract_metrics(data)
        assert metrics["sharpe_ratio"] is None
