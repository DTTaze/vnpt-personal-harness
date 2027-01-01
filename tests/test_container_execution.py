import asyncio
import errno
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from personal_harness.tools.container import exec_in_container

OK = SimpleNamespace(return_code=0, stdout="ok", stderr="")
FAILED = SimpleNamespace(return_code=3, stdout="", stderr="failed to stage command")
COMMAND = "echo '" + "data " * 7_000 + "'"


def argument_limit():
    return OSError(errno.E2BIG, "Argument list too long")


class ContainerExecutionTests(IsolatedAsyncioTestCase):
    async def test_cancelled_chunk_upload_cleans_staged_files(self):
        uploading = asyncio.Event()
        operations = []

        async def exec_command(command, timeout_sec):
            if command == COMMAND:
                raise argument_limit()
            if "printf" in command:
                operations.append("upload")
                uploading.set()
                await asyncio.Future()
            operations.append("cleanup")
            self.assertIn("rm -f", command)
            return OK

        task = asyncio.create_task(exec_in_container(SimpleNamespace(exec=exec_command), COMMAND, 20))
        async with asyncio.timeout(2):
            await uploading.wait()
        task.cancel("run ended")
        with self.assertRaisesRegex(asyncio.CancelledError, "run ended"):
            await task

        self.assertEqual(operations, ["upload", "cleanup"])

    async def test_upload_and_command_share_the_original_timeout(self):
        elapsed = 100
        stage_timeouts = []
        cleanup_timeouts = []

        async def exec_command(command, timeout_sec):
            nonlocal elapsed
            if command == COMMAND:
                raise argument_limit()
            if "printf" in command:
                stage_timeouts.append(timeout_sec)
                elapsed += 4 if len(stage_timeouts) == 1 else 6
            elif "base64 -d" in command:
                self.fail("The staged command ran after its deadline.")
            else:
                cleanup_timeouts.append(timeout_sec)
            return OK

        with (
            patch("personal_harness.tools.container.monotonic", lambda: elapsed),
            self.assertRaises(TimeoutError),
        ):
            await exec_in_container(SimpleNamespace(exec=exec_command), COMMAND, 10)

        self.assertEqual(stage_timeouts, [10, 6])
        self.assertEqual(len(cleanup_timeouts), 1)
        self.assertLessEqual(cleanup_timeouts[0], 5)

    async def test_failed_upload_result_survives_cleanup_error(self):
        execute = AsyncMock(side_effect=[argument_limit(), FAILED, OSError("cleanup unavailable")])

        result = await exec_in_container(SimpleNamespace(exec=execute), COMMAND, 20)

        self.assertIs(result, FAILED)
        self.assertIn("rm -f", execute.await_args.args[0])

    async def test_failed_runner_attempt_also_cleans_staged_files(self):
        command = "echo 'short payload'"
        execute = AsyncMock(side_effect=[argument_limit(), OK, FAILED, OK])

        result = await exec_in_container(SimpleNamespace(exec=execute), command, 20)

        self.assertIs(result, FAILED)
        self.assertEqual(execute.await_count, 4)
        self.assertIn("rm -f", execute.await_args.args[0])

    async def test_backend_timeout_survives_a_stalled_cleanup(self):
        command = "echo 'short payload'"
        timeout = RuntimeError("Command timed out after 6 seconds")
        calls = []

        async def exec_command(script, timeout_sec):
            calls.append(script)
            if script == command:
                raise argument_limit()
            if script.startswith("printf"):
                return OK
            if "base64 -d" in script:
                raise timeout
            await asyncio.Future()

        with (
            patch("personal_harness.tools.container._STAGING_CLEANUP_TIMEOUT_SECONDS", 0),
            self.assertRaisesRegex(TimeoutError, "Command timed out after 6 seconds") as raised,
        ):
            await exec_in_container(SimpleNamespace(exec=exec_command), command, 6)

        self.assertIs(raised.exception.__cause__, timeout)
        self.assertEqual(len(calls), 4)
        self.assertTrue(calls[-1].startswith("rm -f"))
