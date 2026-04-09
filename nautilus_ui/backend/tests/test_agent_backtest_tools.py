# -------------------------------------------------------------------------------------------------
#  Copyright (C) 2025 Nautilus
# -------------------------------------------------------------------------------------------------

"""Unit tests for run_backtest and get_backtest_results agent tools.

These tests verify:
- run_backtest tool creates DB record and spawns subprocess
- get_backtest_results tool retrieves status and metrics
- Integration with backtest_runner service
"""

import uuid
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models import BacktestRun, Instrument, Strategy


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def mock_session():
    """Create a mock async database session."""
    session = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    session.add = MagicMock()
    session.refresh = AsyncMock()
    session.delete = MagicMock()
    return session


@pytest.fixture
def mock_strategy():
    """Create a mock strategy."""
    strategy = MagicMock(spec=Strategy)
    strategy.id = str(uuid.uuid4())
    strategy.user_id = str(uuid.uuid4())
    strategy.name = "EMA Crossover Strategy"
    strategy.module_name = "ema_cross"
    strategy.class_name = "EMACrossStrategy"
    strategy.config_class_name = "EMACrossStrategyConfig"
    strategy.config_json = {"fast_ema": 10, "slow_ema": 20}
    strategy.file_path = "/strategies/user_test/ema_cross.py"
    return strategy


@pytest.fixture
def mock_instrument():
    """Create a mock instrument."""
    instrument = MagicMock(spec=Instrument)
    instrument.id = str(uuid.uuid4())
    instrument.user_id = str(uuid.uuid4())
    instrument.instrument_id = "BTC/USDT.BINANCE"
    instrument.symbol = "BTC/USDT"
    instrument.venue = "BINANCE"
    instrument.is_public = False
    return instrument


@pytest.fixture
def mock_backtest_run():
    """Create a mock backtest run."""
    run = MagicMock(spec=BacktestRun)
    run.id = str(uuid.uuid4())
    run.user_id = str(uuid.uuid4())
    run.strategy_id = str(uuid.uuid4())
    run.status = "pending"
    run.progress = 0.0
    run.error_message = None
    run.result_file_path = None
    run.total_return = None
    run.sharpe_ratio = None
    run.max_drawdown = None
    run.win_rate = None
    run.total_trades = None
    run.started_at = datetime.utcnow()
    run.completed_at = None
    return run


def _make_config(user_id: str) -> dict:
    """Build a RunnableConfig with the given user_id."""
    return {"configurable": {"user_id": user_id}}


# ---------------------------------------------------------------------------
# run_backtest tool tests
# ---------------------------------------------------------------------------


class TestRunBacktestTool:
    """Tests for run_backtest agent tool."""

    @pytest.mark.asyncio
    async def test_run_backtest_creates_db_record(
        self,
        mock_session,
        mock_strategy,
        mock_instrument,
        mock_backtest_run,
    ):
        """Test that run_backtest creates a BacktestRun DB record."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())

        # Mock database session
        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            # Mock strategy query
            mock_strategy_result = MagicMock()
            mock_strategy_result.scalar_one_or_none = MagicMock(return_value=mock_strategy)

            # Mock instrument query (private found on first attempt)
            mock_instrument_result = MagicMock()
            mock_instrument_result.scalar_one_or_none = MagicMock(return_value=mock_instrument)

            # Mock backtest query (for status update)
            mock_run_result = MagicMock()
            mock_backtest_run.id = str(uuid.uuid4())
            mock_run_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)

            # Configure session.execute responses (strategy, instrument private, run update)
            execute_responses = [
                mock_strategy_result,  # Strategy query
                mock_instrument_result,  # Instrument query (private)
                mock_run_result,  # BacktestRun query (for status update)
            ]
            mock_session.execute.side_effect = execute_responses

            # Patch generate_runner_script and launch_backtest at their source modules
            # (run_backtest uses deferred imports, so patch at source)
            with patch(
                "app.services.backtest_runner.generate_runner_script"
            ) as mock_gen, patch(
                "app.services.backtest_runner.launch_backtest"
            ) as mock_launch, patch(
                "app.config.settings"
            ) as mock_settings, patch(
                "pathlib.Path.exists", return_value=True
            ):
                mock_gen.return_value = "/tmp/runners/test_runner.py"
                mock_launch.return_value = MagicMock()
                mock_settings.data_base_dir = "data"
                mock_settings.strategy_base_dir = "strategies"

                result = await run_backtest.ainvoke(
                    {
                        "strategy_id": mock_strategy.id,
                        "instrument_id": "BTC/USDT.BINANCE",
                        "data_type": "bar",
                        "bar_type": "BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL",
                        "starting_balance": "1_000_000 USD",
                    },
                    config=_make_config(user_id),
                )

        # Verify result contains task_id
        assert "✅" in result
        assert "Backtest started successfully" in result
        assert "Task ID:" in result

    @pytest.mark.asyncio
    async def test_run_backtest_validates_data_type(self):
        """Test that run_backtest validates data_type parameter."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())

        result = await run_backtest.ainvoke(
            {
                "strategy_id": str(uuid.uuid4()),
                "instrument_id": "BTC/USDT.BINANCE",
                "data_type": "invalid_type",
                "starting_balance": "1_000_000 USD",
            },
            config=_make_config(user_id),
        )

        assert "❌" in result
        assert "Invalid data_type" in result

    @pytest.mark.asyncio
    async def test_run_backtest_validates_strategy_ownership(
        self,
        mock_session,
        mock_instrument,
    ):
        """Test that run_backtest validates strategy belongs to user."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())
        strategy_id = str(uuid.uuid4())

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            # Mock strategy query (returns None - strategy not found)
            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=None)
            mock_session.execute.return_value = mock_result

            result = await run_backtest.ainvoke(
                {
                    "strategy_id": strategy_id,
                    "instrument_id": "BTC/USDT.BINANCE",
                    "data_type": "bar",
                    "starting_balance": "1_000_000 USD",
                },
                config=_make_config(user_id),
            )

            assert "❌" in result
            assert "Strategy" in result and "not found" in result

    @pytest.mark.asyncio
    async def test_run_backtest_validates_instrument_ownership(
        self,
        mock_session,
        mock_strategy,
    ):
        """Test that run_backtest validates instrument belongs to user."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker, patch(
            "pathlib.Path.exists", return_value=True
        ):
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            # Mock strategy query (returns strategy)
            mock_strategy_result = MagicMock()
            mock_strategy_result.scalar_one_or_none = MagicMock(return_value=mock_strategy)

            # Mock instrument queries (both private and public return None)
            mock_instrument_none = MagicMock()
            mock_instrument_none.scalar_one_or_none = MagicMock(return_value=None)

            mock_session.execute.side_effect = [
                mock_strategy_result,  # Strategy query
                mock_instrument_none,  # Instrument private query
                mock_instrument_none,  # Instrument public fallback
            ]

            result = await run_backtest.ainvoke(
                {
                    "strategy_id": mock_strategy.id,
                    "instrument_id": "BTC/USDT.BINANCE",
                    "data_type": "bar",
                    "starting_balance": "1_000_000 USD",
                },
                config=_make_config(user_id),
            )

            assert "❌" in result
            assert "Instrument" in result and "not found" in result

    @pytest.mark.asyncio
    async def test_run_backtest_strategy_file_missing(
        self,
        mock_session,
        mock_strategy,
    ):
        """Test that run_backtest fails fast when strategy file is missing on disk."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker, patch(
            "pathlib.Path.exists", return_value=False  # Strategy file missing
        ):
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            mock_strategy_result = MagicMock()
            mock_strategy_result.scalar_one_or_none = MagicMock(return_value=mock_strategy)
            mock_session.execute.return_value = mock_strategy_result

            result = await run_backtest.ainvoke(
                {
                    "strategy_id": mock_strategy.id,
                    "instrument_id": "BTC/USDT.BINANCE",
                    "data_type": "bar",
                    "starting_balance": "1_000_000 USD",
                },
                config=_make_config(user_id),
            )

            assert "❌" in result
            assert "not found on disk" in result

    @pytest.mark.asyncio
    async def test_run_backtest_bar_type_autoprefixed(
        self,
        mock_session,
        mock_strategy,
        mock_instrument,
        mock_backtest_run,
    ):
        """Test that bar_type without instrument prefix is auto-corrected."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())
        captured_bar_type = {}

        def capture_generate_runner_script(**kwargs):
            captured_bar_type["value"] = kwargs.get("bar_type")
            return "/tmp/runners/test_runner.py"

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker, patch(
            "pathlib.Path.exists", return_value=True
        ), patch(
            "app.services.backtest_runner.generate_runner_script",
            side_effect=capture_generate_runner_script,
        ), patch(
            "app.services.backtest_runner.launch_backtest"
        ), patch(
            "app.config.settings"
        ) as mock_settings:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)
            mock_settings.data_base_dir = "data"
            mock_settings.strategy_base_dir = "strategies"

            strat_result = MagicMock()
            strat_result.scalar_one_or_none = MagicMock(return_value=mock_strategy)
            inst_result = MagicMock()
            inst_result.scalar_one_or_none = MagicMock(return_value=mock_instrument)
            run_result = MagicMock()
            mock_backtest_run.id = str(uuid.uuid4())
            run_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            mock_session.execute.side_effect = [strat_result, inst_result, run_result]

            await run_backtest.ainvoke(
                {
                    "strategy_id": mock_strategy.id,
                    "instrument_id": "BTC/USDT.BINANCE",
                    "data_type": "bar",
                    "bar_type": "1-HOUR-LAST-EXTERNAL",  # Short form (no instrument prefix)
                    "starting_balance": "1_000_000 USD",
                },
                config=_make_config(user_id),
            )

        # Should have been auto-prefixed to the full form
        assert captured_bar_type.get("value") == "BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL"

    @pytest.mark.asyncio
    async def test_run_backtest_bar_type_full_not_double_prefixed(
        self,
        mock_session,
        mock_strategy,
        mock_instrument,
        mock_backtest_run,
    ):
        """Test that a full bar_type string is not double-prefixed."""
        from app.services.agent.tools import run_backtest

        user_id = str(uuid.uuid4())
        captured_bar_type = {}

        def capture_generate_runner_script(**kwargs):
            captured_bar_type["value"] = kwargs.get("bar_type")
            return "/tmp/runners/test_runner.py"

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker, patch(
            "pathlib.Path.exists", return_value=True
        ), patch(
            "app.services.backtest_runner.generate_runner_script",
            side_effect=capture_generate_runner_script,
        ), patch(
            "app.services.backtest_runner.launch_backtest"
        ), patch(
            "app.config.settings"
        ) as mock_settings:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)
            mock_settings.data_base_dir = "data"
            mock_settings.strategy_base_dir = "strategies"

            strat_result = MagicMock()
            strat_result.scalar_one_or_none = MagicMock(return_value=mock_strategy)
            inst_result = MagicMock()
            inst_result.scalar_one_or_none = MagicMock(return_value=mock_instrument)
            run_result = MagicMock()
            mock_backtest_run.id = str(uuid.uuid4())
            run_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            mock_session.execute.side_effect = [strat_result, inst_result, run_result]

            full_bar_type = "BTC/USDT.BINANCE-1-HOUR-LAST-EXTERNAL"
            await run_backtest.ainvoke(
                {
                    "strategy_id": mock_strategy.id,
                    "instrument_id": "BTC/USDT.BINANCE",
                    "data_type": "bar",
                    "bar_type": full_bar_type,  # Already full form
                    "starting_balance": "1_000_000 USD",
                },
                config=_make_config(user_id),
            )

        # Should remain unchanged
        assert captured_bar_type.get("value") == full_bar_type


# ---------------------------------------------------------------------------
# get_backtest_results tool tests
# ---------------------------------------------------------------------------


class TestGetBacktestResultsTool:
    """Tests for get_backtest_results agent tool."""

    @pytest.mark.asyncio
    async def test_get_backtest_results_completed(
        self,
        mock_session,
        mock_backtest_run,
    ):
        """Test retrieving results for a completed backtest."""
        from app.services.agent.tools import get_backtest_results

        user_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())

        # Setup mock backtest run (completed)
        mock_backtest_run.status = "done"
        mock_backtest_run.progress = 1.0
        mock_backtest_run.total_return = 15.5
        mock_backtest_run.sharpe_ratio = 2.3
        mock_backtest_run.max_drawdown = -8.2
        mock_backtest_run.win_rate = 65.0
        mock_backtest_run.total_trades = 150

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            mock_session.execute.return_value = mock_result

            result = await get_backtest_results.ainvoke(
                {"task_id": task_id},
                config=_make_config(user_id),
            )

        assert "✅" in result
        assert "Backtest Complete" in result
        assert "15.5" in result
        assert "2.3" in result
        assert "-8.2" in result

    @pytest.mark.asyncio
    async def test_get_backtest_results_running(
        self,
        mock_session,
        mock_backtest_run,
    ):
        """Test retrieving status for a running backtest."""
        from app.services.agent.tools import get_backtest_results

        user_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())

        # Setup mock backtest run (running)
        mock_backtest_run.status = "running"
        mock_backtest_run.progress = 0.5

        # Mock progress file
        mock_progress = {
            "task_id": task_id,
            "progress": 0.5,
            "message": "Running backtest...",
            "status": "running",
        }

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            mock_session.execute.return_value = mock_result

            # Patch at the source module since get_backtest_results uses deferred import
            with patch("app.services.backtest_runner.read_progress") as mock_read_progress:
                mock_read_progress.return_value = mock_progress

                result = await get_backtest_results.ainvoke(
                    {"task_id": task_id},
                    config=_make_config(user_id),
                )

        assert "⏳" in result
        assert "in progress" in result
        assert "50%" in result

    @pytest.mark.asyncio
    async def test_get_backtest_results_not_found(self, mock_session):
        """Test retrieving results for a non-existent backtest."""
        from app.services.agent.tools import get_backtest_results

        user_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            # Mock backtest query (returns None)
            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=None)
            mock_session.execute.return_value = mock_result

            result = await get_backtest_results.ainvoke(
                {"task_id": task_id},
                config=_make_config(user_id),
            )

        assert "❌" in result
        assert "not found" in result.lower()

    @pytest.mark.asyncio
    async def test_get_backtest_results_error_status(
        self,
        mock_session,
        mock_backtest_run,
    ):
        """Test retrieving results for a failed backtest."""
        from app.services.agent.tools import get_backtest_results

        user_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())

        # Setup mock backtest run (error)
        mock_backtest_run.status = "error"
        mock_backtest_run.error_message = "Strategy execution failed"

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            mock_session.execute.return_value = mock_result

            result = await get_backtest_results.ainvoke(
                {"task_id": task_id},
                config=_make_config(user_id),
            )

        assert "❌" in result
        assert "failed" in result.lower()
        assert "Strategy execution failed" in result

    @pytest.mark.asyncio
    async def test_get_backtest_results_sets_result_file_path(
        self,
        mock_session,
        mock_backtest_run,
    ):
        """Test that get_backtest_results writes result_file_path to DB when finalizing."""
        from app.services.agent.tools import get_backtest_results
        from app.services.backtest_runner import RESULTS_DIR

        user_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())

        # Run is still "running" in DB but file says done
        mock_backtest_run.status = "running"
        mock_backtest_run.progress = 0.5

        mock_progress = {"task_id": task_id, "progress": 1.0, "status": "done"}
        mock_result_data = {
            "stats_returns": {"PnL%": 10.0, "Sharpe Ratio (252 days)": 1.5},
            "stats_pnls": {},
            "total_positions": 42,
        }

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker, patch(
            "app.services.backtest_runner.read_progress", return_value=mock_progress
        ), patch(
            "app.services.backtest_runner.read_result", return_value=mock_result_data
        ):
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            first_result = MagicMock()
            first_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            second_result = MagicMock()
            second_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            mock_session.execute.side_effect = [first_result, second_result]

            await get_backtest_results.ainvoke(
                {"task_id": task_id},
                config=_make_config(user_id),
            )

        # Verify result_file_path was set on the run object
        expected_path = str(RESULTS_DIR / f"{task_id}.result.json")
        assert mock_backtest_run.result_file_path == expected_path


# ---------------------------------------------------------------------------
# Integration tests (with mocked backtest_runner)
# ---------------------------------------------------------------------------


class TestBacktestToolsIntegration:
    """Integration tests for backtest tools with mocked backtest_runner."""

    @pytest.mark.asyncio
    async def test_run_backtest_then_get_results_flow(
        self,
        mock_session,
        mock_strategy,
        mock_instrument,
        mock_backtest_run,
    ):
        """Test the full flow: run_backtest → get_backtest_results."""
        from app.services.agent.tools import get_backtest_results, run_backtest

        user_id = str(uuid.uuid4())
        task_id = str(uuid.uuid4())

        # Setup for run_backtest
        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker, patch(
            "pathlib.Path.exists", return_value=True
        ), patch("app.services.backtest_runner.generate_runner_script") as mock_gen, patch(
            "app.services.backtest_runner.launch_backtest"
        ) as mock_launch, patch(
            "app.config.settings"
        ) as mock_settings:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)
            mock_gen.return_value = "/tmp/runners/test_runner.py"
            mock_launch.return_value = MagicMock()
            mock_settings.data_base_dir = "data"
            mock_settings.strategy_base_dir = "strategies"

            strategy_result = MagicMock()
            strategy_result.scalar_one_or_none = MagicMock(return_value=mock_strategy)

            instrument_result = MagicMock()
            instrument_result.scalar_one_or_none = MagicMock(return_value=mock_instrument)

            run_result = MagicMock()
            mock_backtest_run.id = task_id
            run_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)

            mock_session.execute.side_effect = [
                strategy_result,  # Strategy query
                instrument_result,  # Instrument query (private)
                run_result,  # BacktestRun query (status update)
            ]

            run_result_msg = await run_backtest.ainvoke(
                {
                    "strategy_id": mock_strategy.id,
                    "instrument_id": "BTC/USDT.BINANCE",
                    "data_type": "bar",
                    "starting_balance": "1_000_000 USD",
                },
                config=_make_config(user_id),
            )

            assert "✅" in run_result_msg
            assert "Task ID:" in run_result_msg

        # Setup for get_backtest_results
        mock_backtest_run.status = "done"
        mock_backtest_run.progress = 1.0
        mock_backtest_run.total_return = 23.5

        with patch("app.services.agent.tools.async_session_maker") as mock_session_maker:
            mock_session_maker.return_value.__aenter__ = AsyncMock(return_value=mock_session)
            mock_session_maker.return_value.__aexit__ = AsyncMock(return_value=None)

            mock_result = MagicMock()
            mock_result.scalar_one_or_none = MagicMock(return_value=mock_backtest_run)
            # Reset side_effect from previous invocation so return_value takes effect
            mock_session.execute.side_effect = None
            mock_session.execute.return_value = mock_result

            get_result_msg = await get_backtest_results.ainvoke(
                {"task_id": task_id},
                config=_make_config(user_id),
            )

            assert "✅" in get_result_msg
            assert "23.5" in get_result_msg
