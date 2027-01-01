import asyncio
import json
import shlex
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

from personal_harness.web.evidence.attachments import link_web_pdf_index

FIRST = "/tmp/batch/first.png"
SECOND = "/tmp/batch/second.png"
BATCH = {
    "count": 2,
    "images": [FIRST, SECOND],
    "helper_dir": "/tmp/batch",
    "batch_index": {"path": "/tmp/batch/pages-index.json"},
    "possible_mail_listing": "/tmp/inbox.json",
}
PDF_INDEX = {"index_path": "/tmp/pdf-index.json"}
ATTACHMENT_INDEX = {"path": "/tmp/batch/pages-with-pdfs.json"}
READABLE = {
    "ok": True,
    "lines": ["Đã đối chiếu"],
    "marked_rows": [{"mark": "selected", "text": "Đồng ý"}],
}
RECORD = {"source": "ocr", "text": "Đã đối chiếu", "marked_rows": READABLE["marked_rows"]}


def supplied_records(arguments):
    return json.loads(shlex.split(arguments["command"])[-2])


class WebAttachmentOcrTests(IsolatedAsyncioTestCase):
    async def test_batch_timeout_keeps_completed_ocr_for_the_attachment_index(self):
        slow_cancelled = asyncio.Event()
        timeout = asyncio.timeout

        async def execute(environment, call):
            arguments = json.loads(call.arguments)
            if call.name == "run_shell":
                self.assertTrue(slow_cancelled.is_set())
                self.assertEqual(supplied_records(arguments), {FIRST: RECORD})
                return arguments, {"ok": True, "stdout": json.dumps(ATTACHMENT_INDEX)}
            if arguments["path"] == FIRST:
                return arguments, READABLE
            try:
                await asyncio.Future()
            finally:
                slow_cancelled.set()

        with (
            patch(
                "personal_harness.web.evidence.attachments.asyncio.timeout",
                side_effect=lambda _: timeout(0.05),
            ),
            patch("personal_harness.web.evidence.attachments.run_tool", side_effect=execute),
        ):
            saved = await link_web_pdf_index(object(), BATCH, PDF_INDEX, recognize_images=True)

        self.assertEqual(saved, ATTACHMENT_INDEX)

    async def test_attachment_io_failure_keeps_other_ocr_and_pdf_evidence(self):
        async def execute(environment, call):
            arguments = json.loads(call.arguments)
            if call.name == "run_shell":
                command = shlex.split(arguments["command"])
                self.assertEqual(command[-3], PDF_INDEX["index_path"])
                self.assertEqual(supplied_records(arguments), {SECOND: RECORD})
                return arguments, {"ok": True, "stdout": json.dumps(ATTACHMENT_INDEX)}
            if arguments["path"] == FIRST:
                raise OSError("fixture cannot read this attachment")
            return arguments, READABLE

        with patch("personal_harness.web.evidence.attachments.run_tool", side_effect=execute):
            saved = await link_web_pdf_index(object(), BATCH, PDF_INDEX, recognize_images=True)

        self.assertEqual(saved, ATTACHMENT_INDEX)

    async def test_malformed_ocr_rows_do_not_discard_valid_image_text_or_marks(self):
        result = {**READABLE, "marked_rows": [{}, *READABLE["marked_rows"], {"mark": True, "text": "bad"}]}

        async def execute(environment, call):
            arguments = json.loads(call.arguments)
            if call.name == "run_shell":
                self.assertEqual(supplied_records(arguments), {FIRST: RECORD})
                return arguments, {"ok": True, "stdout": json.dumps(ATTACHMENT_INDEX)}
            if arguments["path"] == FIRST:
                return arguments, result
            return arguments, {"ok": True, "lines": [None]}

        with patch("personal_harness.web.evidence.attachments.run_tool", side_effect=execute):
            saved = await link_web_pdf_index(object(), BATCH, PDF_INDEX, recognize_images=True)

        self.assertEqual(saved, ATTACHMENT_INDEX)

    async def test_cancelling_the_link_stops_image_reads_without_writing_an_index(self):
        both_started = asyncio.Event()
        active = set()

        async def execute(environment, call):
            self.assertEqual(call.name, "ocr_image")
            path = json.loads(call.arguments)["path"]
            active.add(path)
            if len(active) == 2:
                both_started.set()
            try:
                await asyncio.Future()
            finally:
                active.remove(path)

        with patch("personal_harness.web.evidence.attachments.run_tool", side_effect=execute):
            async with asyncio.timeout(2):
                task = asyncio.create_task(
                    link_web_pdf_index(object(), BATCH, PDF_INDEX, recognize_images=True)
                )
                await both_started.wait()
                task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task

        self.assertFalse(active)

    async def test_unexpected_child_error_stops_its_sibling_before_propagating(self):
        started = asyncio.Event()
        stopped = asyncio.Event()
        error = ValueError("fixture unexpected execution error")

        async def execute(environment, call):
            self.assertEqual(call.name, "ocr_image")
            if json.loads(call.arguments)["path"] == SECOND:
                await started.wait()
                raise error
            started.set()
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        with (
            patch("personal_harness.web.evidence.attachments.run_tool", side_effect=execute),
            self.assertRaises(ExceptionGroup) as raised,
        ):
            await link_web_pdf_index(object(), BATCH, PDF_INDEX, recognize_images=True)

        self.assertEqual(raised.exception.exceptions, (error,))
        self.assertTrue(stopped.is_set())
