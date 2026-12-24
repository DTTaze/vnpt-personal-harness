import asyncio
import base64
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

from personal_harness import agent, output_progress, output_reader, shell_output, tools


class PersonalHarnessOutputTests(unittest.TestCase):
    def format_capture(self, stdout, stderr=b""):
        def frame(raw, sample):
            return f"{len(raw)}:{base64.b64encode(sample).decode('ascii')}"

        raw = "\n".join((
            "/tmp/minimal-read.TESTDATA",
            frame(stdout, stdout[:shell_output.STDOUT_PREVIEW_BYTES]),
            frame(stderr, stderr[-shell_output.STDERR_PREVIEW_BYTES:]),
        ))
        return shell_output.format_shell_output(SimpleNamespace(stdout=raw, stderr="", return_code=0))

    def test_binary_output_has_no_text_continuation(self):
        output, stats = self.format_capture(b"%PDF\x00")
        self.assertEqual(stats["stdout_type"], "non_text")
        self.assertEqual(stats["stderr_type"], "empty")
        self.assertIn("stdout type=non_text", output)
        self.assertIn("/tmp/minimal-read.TESTDATA/stdout", output)
        self.assertNotIn("read_output output_id", output)

    def test_preview_cursor_counts_unicode_characters(self):
        stdout = ("đ\n" + "ế" * 400).encode("utf-8")
        output, stats = self.format_capture(stdout, b"\x00")
        self.assertEqual(stats["stdout_type"], "text")
        self.assertEqual(stats["stderr_type"], "non_text")
        self.assertIn("read_output output_id=TESTDATA", output)
        self.assertIn("eof=false next_line=2 next_column=256", output)

    def test_wide_ranges_are_clamped_per_section(self):
        _, capture = self.format_capture(b"X" * 900, b"\x00")
        _, selected = output_reader.read_output_sections(
            {"output_id": "TESTDATA", "sections": [
                {"start_line": 8, "end_line": 100},
                {"stream": "stderr", "end_line": 90},
            ]},
            {"TESTDATA": capture},
        )
        (stdout, _), (stderr, _) = selected
        self.assertEqual((stdout["start_line"], stdout["end_line"]), (8, 47))
        self.assertEqual(stderr["end_line"], 40)
        self.assertEqual(stderr["type"], "non_text")

    def test_shell_preview_seeds_read_cursor(self):
        _, stats = self.format_capture(("đ\n" + "ế" * 400).encode("utf-8"))
        capture = output_reader.capture_progress(stats)
        _, selected = output_reader.read_output_sections(
            {"output_id": "TESTDATA", "sections": [{"resume": "stdout"}]},
            {"TESTDATA": capture},
        )
        spec, reread = selected[0]
        self.assertFalse(reread)
        self.assertEqual((spec["start_line"], spec["start_column"]), (2, 256))

        _, initial = output_reader.read_output_sections(
            {"output_id": "TESTDATA", "sections": [{"end_line": 100}]},
            {"TESTDATA": capture},
        )
        _, spec, _ = output_reader.prepare_read(capture, *initial[0])
        self.assertEqual((spec["start_line"], spec["start_column"]), (2, 256))

    def test_repeat_reports_cursor_and_reread_fetches_page_again(self):
        _, stats = self.format_capture(b"X" * 900)
        captures = {"TESTDATA": output_reader.capture_progress(stats)}
        page = {"type": "text", "text": "1:769 | ABC\n", "position": [1, 772],
                "next_mode": "range", "coverage": [[1, 769], [1, 772]]}
        environment = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            stdout=json.dumps([page]), stderr="", return_code=0,
        )))

        async def read(section):
            call = SimpleNamespace(function=SimpleNamespace(
                name="read_output", arguments=json.dumps({"output_id": "TESTDATA", "sections": [section]}),
            ))
            _, text, _ = await tools.run_tool(
                environment, call, asyncio.get_running_loop().time() + 10, captures,
            )
            return text

        async def check():
            first = await read({"end_line": 200})
            self.assertIn("1:769 | ABC", first)
            match = first.split("resume=")[1].split()[0]
            duplicate = await read({"end_line": 500})
            self.assertIn(f"status=already_read resume={match}", duplicate)
            self.assertNotIn("ABC", duplicate)
            self.assertEqual(environment.exec.await_count, 1)

            blocked = await read({"resume": match})
            self.assertIn("status=search_first", blocked)
            self.assertEqual(environment.exec.await_count, 1)

            await read({"resume": match, "reread": True})
            command = environment.exec.await_args.args[0]
            spec, = json.loads(shlex.split(command)[-2])
            self.assertEqual((spec["start_line"], spec["start_column"]), (1, 772))

            await read({"end_line": 500, "reread": True})
            command = environment.exec.await_args.args[0]
            spec, = json.loads(shlex.split(command)[-2])
            self.assertEqual((spec["start_line"], spec["start_column"]), (1, 1))
            self.assertEqual(environment.exec.await_count, 3)

        asyncio.run(check())

    @unittest.skipUnless(os.name == "posix", "the task reader uses Linux file flags")
    def test_reader_resumes_inside_a_line_and_reports_eof(self):
        with TemporaryDirectory() as directory:
            (Path(directory) / "stdout").write_text("ế" * 1400 + "\nlast line\n", encoding="utf-8")
            capture = {"capture_dir": directory, "stdout_type": "text", "output_id": "capture",
                       "pages": {}, "resumes": {}, "seen_ranges": {"stdout": [], "stderr": []}}

            def read(**section):
                _, selected = output_reader.read_output_sections(
                    {"output_id": "capture", "sections": [section]}, {"capture": capture},
                )
                spec, reread = selected[0]
                reads = [(spec["stream"], *output_reader.prepare_read(capture, spec, reread))]
                command = output_reader.read_output_command(capture, [reads[0][2]], output_reader.READ_OUTPUT_BYTES)
                args = shlex.split(command)
                result = subprocess.run(
                    [sys.executable, *args[1:]], check=True, capture_output=True, encoding="utf-8",
                )
                output, _ = output_reader.format_read_results(capture, reads, json.loads(result.stdout))
                self.assertLessEqual(len(output.encode()), output_reader.READ_OUTPUT_BYTES)
                return output

            first = read(end_line=100)
            self.assertIn("eof=false next_line=1", first)
            column = int(first.split("next_column=")[1].split()[0])
            resume = first.split("resume=")[1].split()[0]
            with self.assertRaisesRegex(ValueError, "search_first"):
                read(resume=resume)
            second = read(resume=resume, reread=True)
            self.assertIn(f"1:{column} | ", second)
            self.assertIn("2 | last line", second)
            self.assertTrue(second.endswith("eof=true\n"))

    @unittest.skipUnless(os.name == "posix", "the task reader uses Linux file flags")
    def test_search_returns_all_requested_targets_in_one_call(self):
        async def run_in_container(command, **kwargs):
            executable, *args = shlex.split(command)
            self.assertEqual(executable, "python3")
            result = subprocess.run(
                [sys.executable, *args], check=True, capture_output=True, encoding="utf-8",
            )
            return SimpleNamespace(stdout=result.stdout, stderr=result.stderr, return_code=result.returncode)

        sample = {
            "html": "<!doctype html>\n<table>" + "<td>placeholder</td>" * 800
                    + '<a href="/records/Đ-107">Đ-107</a><td>zebra+42</td></table>',
            "json": json.dumps({"padding": [0] * 9000, "status": ["Đ-107", "zebra+42", "đ-107"]},
                               ensure_ascii=False, separators=(",", ":")),
            "log": "INFO heartbeat\n" * 3000 + "WARN job Đ-107\nERROR zebra+42 Ö\nINFO retried đ-107",
        }

        async def check(text):
            raw = text.encode("utf-8")
            _, stats = self.format_capture(raw)
            with TemporaryDirectory() as directory:
                path = Path(directory) / "stdout"
                path.write_bytes(raw)
                capture = output_reader.capture_progress({**stats, "capture_dir": directory})
                environment = SimpleNamespace(exec=AsyncMock(side_effect=run_in_container))
                call = SimpleNamespace(function=SimpleNamespace(
                    name="search_output", arguments=json.dumps({
                        "output_id": "TESTDATA", "keywords": ["đ-107", "zebra+42", "missing-999"],
                    }),
                ))
                _, response, telemetry = await tools.run_tool(
                    environment, call, asyncio.get_running_loop().time() + 10, {"TESTDATA": capture},
                )
                self.assertEqual(environment.exec.await_count, 1)
                self.assertEqual(telemetry["hits"], [2, 1, 0])
                self.assertTrue(telemetry["complete"])
                self.assertIn("Đ-107", response)
                self.assertIn("zebra+42", response)
                self.assertIn("[3] hits=0 shown=0", response)
                self.assertLess(len(response.encode("utf-8")), 1000)
                lines = text.splitlines()
                expected = next(f"{line}:{value.index('zebra+42') + 1} | "
                                for line, value in enumerate(lines, 1) if "zebra+42" in value)
                self.assertIn(expected, response)
                self.assertEqual(path.read_bytes(), raw)

        for source, text in sample.items():
            with self.subTest(source=source):
                asyncio.run(check(text))

    def test_search_distinguishes_partial_scan_from_complete_no_match(self):
        _, stats = self.format_capture(b"X" * 900)
        capture = output_reader.capture_progress(stats)
        result = {"type": "text", "complete": False, "matches": [{"hits": 0, "rows": []}]}
        response, telemetry = output_reader.format_search_results(capture, "stdout", result)
        self.assertIn("search_complete=false", response)
        self.assertNotIn("Không tìm thấy", response)
        self.assertEqual(telemetry["hits"], [0])
        result["complete"] = True
        response, _ = output_reader.format_search_results(capture, "stdout", result)
        self.assertIn("Không tìm thấy", response)

    def test_output_progress_keeps_partial_success_and_requires_a_check_after_failure(self):
        states = {"first": "ready", "second": "verified", "third": "ready"}
        raw = b"first written\nfirst verified\nsecond verif"
        receipts = output_progress.parse_output_receipts(base64.b64encode(raw).decode("ascii"))
        actions = {"first": "write", "second": "write", "third": "check"}
        changes = output_progress.update_output_progress(states, actions, receipts)
        self.assertEqual(changes, {"first": "verified", "second": "needs_check", "third": "needs_check"})
        self.assertEqual(states, changes)
        self.assertEqual(output_progress.update_output_progress(states, {"second": "check"}, {"second": "verified"}),
                         {"second": "verified"})
        self.assertEqual(output_progress.output_actions({"outputs": [{"id": "first", "action": "write"}]}, "read_output"),
                         {})

    @unittest.skipUnless(os.name == "posix", "the task shell uses Linux utilities")
    def test_shell_returns_receipts_independently_of_preview_and_exit_status(self):
        async def execute(command, **kwargs):
            result = subprocess.run(shlex.split(command), capture_output=True, encoding="utf-8")
            capture_dir = Path(result.stdout.splitlines()[0])
            self.assertIsNotNone(shell_output.CAPTURE_PATH.fullmatch(str(capture_dir)))
            self.addCleanup(capture_dir.rmdir)
            self.addCleanup((capture_dir / "stdout").unlink)
            self.addCleanup((capture_dir / "stderr").unlink)
            self.addCleanup((capture_dir / "receipts").unlink)
            return SimpleNamespace(stdout=result.stdout, stderr=result.stderr, return_code=result.returncode)

        async def check():
            command = (
                "python3 -c 'print(\"x\" * 4000)'\n"
                "printf '%s\\n' 'report written' 'report verified' >> \"$MINIMAL_OUTPUT_RECEIPTS\"\n"
                "exit 7"
            )
            call = SimpleNamespace(function=SimpleNamespace(name="run_shell", arguments=json.dumps({
                "command": command, "outputs": [{"id": "report", "action": "write"}],
            })))
            _, output, metrics = await tools.run_tool(
                SimpleNamespace(exec=execute), call, asyncio.get_running_loop().time() + 10, {},
            )
            self.assertIn("exit=7\n", output)
            self.assertNotIn("report verified", output)
            self.assertEqual(metrics["receipts"], {"report": "verified"})
            self.assertGreater(metrics["stdout_bytes_before"], metrics["stdout_bytes_after"])

        asyncio.run(check())

    def test_run_uses_current_output_progress_on_the_next_model_call(self):
        model = "vnptai-hackathon-2026/v-swift"
        actions = (
            ("search_output", {"outputs": [{"id": "report", "action": "missing"}]}, {}),
            ("read_output", {"outputs": [{"id": "report", "action": "ready"}]}, {}),
            ("run_shell", {"outputs": [{"id": "report", "action": "write"}]}, {"receipts": {"report": "written"}}),
            ("run_shell", {"outputs": [{"id": "report", "action": "check"}]}, {"receipts": {"report": "verified"}}),
        )

        async def replay(directory):
            instance = SimpleNamespace(
                model_connection=SimpleNamespace(api_key="fixture-key", model_id=model,
                                                 resolved_base_url="https://offline.invalid"),
                logs_dir=Path(directory), session_id="offline", name=agent.PersonalAgent.name, version=lambda: "test",
            )
            context = SimpleNamespace(n_input_tokens=0, n_output_tokens=0, n_cache_tokens=0)
            client = MagicMock()
            client.__aenter__.return_value = client
            expected = ("missing", "ready", "written", "verified")
            turn = 0

            async def create(*, messages, **kwargs):
                nonlocal turn
                progress = [m["content"] for m in messages if m["content"].startswith("Tiến độ đầu ra,")]
                if turn:
                    self.assertEqual(len(progress), 1)
                    self.assertIn(f"còn {agent.MAX_TURNS - turn} lượt", progress[0])
                    self.assertIn(f"\n{expected[min(turn, len(actions)) - 1]} (1) report", progress[0])
                else:
                    self.assertEqual(progress, [])
                if turn < len(actions):
                    name, arguments, _ = actions[turn]
                else:
                    name, arguments = "run_shell", {}
                identifier = f"call-{turn}"
                function = {"name": name, "arguments": json.dumps(arguments)}
                call = SimpleNamespace(type="function", id=identifier, function=SimpleNamespace(**function),
                                       model_dump=lambda **_: {"id": identifier, "type": "function", "function": function})
                turn += 1
                return SimpleNamespace(
                    id=f"offline-{turn}", usage=None,
                    choices=[SimpleNamespace(message=SimpleNamespace(content="", tool_calls=[call]),
                                             finish_reason="tool_calls")],
                )

            async def run_tool(*unused):
                if turn <= len(actions):
                    _, arguments, stats = actions[turn - 1]
                    return arguments, "Offline tool result", stats
                return {}, "Offline tool result", None

            client.chat.completions.create = AsyncMock(side_effect=create)
            with (patch.object(agent, "AsyncOpenAI", return_value=client),
                  patch.object(agent, "run_tool", side_effect=run_tool),
                  patch.dict(os.environ, {"VNPTAI_MODELS": model})):
                await agent.PersonalAgent.run(instance, "Write and verify the report.", None, context)
            self.assertEqual(client.chat.completions.create.await_count, 12)
            self.assertEqual(context.metadata["stop_reason"], "turn_limit")
            trace = json.loads((Path(directory) / "trajectory.json").read_text(encoding="utf-8"))
            changes = [event["states"]["report"] for step in trace["steps"]
                       for event in step.get("extra", {}).get("output_progress", [])]
            self.assertEqual(changes, list(expected))

        with TemporaryDirectory() as directory:
            asyncio.run(replay(directory))
