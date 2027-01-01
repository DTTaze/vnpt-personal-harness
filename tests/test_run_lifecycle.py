import asyncio
import json
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from harbor.models.agent.context import AgentContext

from personal_harness.agent.deadline import RunDeadline
from personal_harness.agent.run_loop import run_agent
from personal_harness.agent.run_state import RunState
from personal_harness.agent.trajectory import write_trajectory
from personal_harness.minimal_harness import MinimalAgentOptions

MODEL = "vnptai-hackathon-2026/v-flash"


def configured_run(directory, timing):
    agent = SimpleNamespace(
        logs_dir=Path(directory),
        max_turns=1,
        options=MinimalAgentOptions(),
        model_connection=SimpleNamespace(
            model_id=MODEL, api_key="test-key", resolved_base_url="https://example.invalid"
        ),
        name=lambda: "fixture",
        version=lambda: "1",
        session_id="lifecycle",
    )
    return RunState(agent, "Đọc dữ liệu.", object(), AgentContext(), AsyncMock(), timing)


def stored_metadata(run):
    trajectory = json.loads(run.history.path.read_text(encoding="utf-8"))
    return trajectory["extra"]["run_metadata"]


class RunLifecycleTests(IsolatedAsyncioTestCase):
    async def test_wall_monitor_updates_the_deadline_used_by_planning(self):
        timing = RunDeadline.start(60)
        original = timing.deadline
        async with timing.timeout:
            timing.wall_deadline -= 10
            watcher = asyncio.create_task(timing.monitor())
            try:
                await asyncio.sleep(0)
                self.assertLess(timing.timeout.when(), original)
                self.assertEqual(timing.deadline, timing.timeout.when())
            finally:
                watcher.cancel()
                with suppress(asyncio.CancelledError):
                    await watcher

    async def test_wall_timeout_applies_while_entering_the_gateway_client(self):
        async def pending_entry():
            await asyncio.Future()

        with TemporaryDirectory() as directory, patch.dict("os.environ", {"VNPTAI_MODELS": MODEL}):
            timing = RunDeadline.start(60)
            timing.wall_deadline -= 120
            run = configured_run(directory, timing)
            client = AsyncMock()
            client.__aenter__.side_effect = pending_entry

            async with asyncio.timeout(1):
                await run_agent(run, Mock(return_value=client))

            metadata = stored_metadata(run)
            self.assertEqual(metadata["stop_reason"], "time_budget")
            self.assertIn("elapsed_wall_seconds", metadata)
            client.__aenter__.assert_awaited_once()
            client.chat.completions.create.assert_not_called()

    async def test_operation_timeout_is_propagated_and_trajectory_is_saved(self):
        failure = TimeoutError("fixture operation timed out")
        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"VNPTAI_MODELS": MODEL}),
            patch("personal_harness.agent.run_loop.prepare_tree_sources", side_effect=failure),
        ):
            run = configured_run(directory, RunDeadline.start(60))
            client = AsyncMock()
            with self.assertRaises(TimeoutError) as raised:
                await run_agent(run, Mock(return_value=client))

            self.assertIs(raised.exception, failure)
            self.assertFalse(run.time.timeout.expired())
            self.assertIn("elapsed_wall_seconds", stored_metadata(run))
            client.__aexit__.assert_awaited_once()

    async def test_final_trajectory_failure_preserves_an_in_flight_operation_exception(self):
        operation_error = TimeoutError("fixture operation timed out")
        trajectory_error = PermissionError("fixture trajectory blocked")
        def save_until_cleanup(path, trajectory, context, api_key):
            if "elapsed_wall_seconds" in context.metadata:
                raise trajectory_error
            write_trajectory(path, trajectory, context, api_key)

        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"VNPTAI_MODELS": MODEL}),
            patch("personal_harness.agent.run_loop.prepare_tree_sources", side_effect=operation_error),
            patch("personal_harness.agent.trajectory.write_trajectory", side_effect=save_until_cleanup),
        ):
            run = configured_run(directory, RunDeadline.start(60))
            with self.assertRaises(TimeoutError) as raised:
                await run_agent(run, Mock(return_value=AsyncMock()))

            self.assertIs(raised.exception, operation_error)
            self.assertEqual(raised.exception.__notes__, ["Không lưu được trajectory (PermissionError)."])
            self.assertTrue(run.history.path.is_file())

    async def test_invalid_final_trajectory_metadata_preserves_the_operation_exception_and_snapshot(self):
        operation_error = TimeoutError("fixture operation timed out")

        async def fail_with_invalid_metadata(run):
            run.context.metadata["diagnostic"] = object()
            raise operation_error

        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"VNPTAI_MODELS": MODEL}),
            patch("personal_harness.agent.run_loop.prepare_tree_sources", side_effect=fail_with_invalid_metadata),
        ):
            run = configured_run(directory, RunDeadline.start(60))
            with self.assertRaises(TimeoutError) as raised:
                await run_agent(run, Mock(return_value=AsyncMock()))

            self.assertIs(raised.exception, operation_error)
            self.assertEqual(raised.exception.__notes__, ["Không lưu được trajectory (TypeError)."])
            self.assertNotIn("diagnostic", stored_metadata(run))

    async def test_second_cancellation_during_shutdown_still_persists_trajectory(self):
        working = asyncio.Event()
        watcher_started = asyncio.Event()
        watcher_closing = asyncio.Event()
        watcher_finished = asyncio.Event()

        async def pending_work(run):
            working.set()
            await asyncio.Future()

        async def monitor(timing):
            watcher_started.set()
            try:
                await asyncio.Future()
            finally:
                watcher_closing.set()
                try:
                    await asyncio.Future()
                finally:
                    watcher_finished.set()

        with (
            TemporaryDirectory() as directory,
            patch.dict("os.environ", {"VNPTAI_MODELS": MODEL}),
            patch("personal_harness.agent.run_loop.prepare_tree_sources", pending_work),
            patch.object(RunDeadline, "monitor", monitor),
        ):
            run = configured_run(directory, RunDeadline.start(60))
            client = AsyncMock()
            task = asyncio.create_task(run_agent(run, Mock(return_value=client)))
            async with asyncio.timeout(2):
                await working.wait()
                await watcher_started.wait()
                task.cancel()
                await watcher_closing.wait()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

            metadata = stored_metadata(run)
            self.assertEqual(metadata["stop_reason"], "cancelled")
            self.assertIn("elapsed_wall_seconds", metadata)
            client.__aexit__.assert_awaited_once()
            self.assertTrue(watcher_finished.is_set())
