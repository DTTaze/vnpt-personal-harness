import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from deadline_fixture import ControlledDeadline

from personal_harness.desktop.preparation import prepare_desktop_sources
from personal_harness.desktop.runtime_state import (
    CorrespondenceEvidence,
    CreditEvidence,
    DesktopEvidence,
    QuotationEvidence,
)
from personal_harness.desktop.workflows.quotation_sources import QuotationCapture

FIRST_URL = "https://records.local/queue"
PENDING_URL = "https://records.local/pending"
INITIAL_PATH = "/tmp/initial.png"
QUEUE_PATH = "/tmp/queue.png"


def label(text, x, y):
    return {"text": text, "center": [x, y]}


def remote_preparation_run():
    return SimpleNamespace(
        instruction='Xử lý các đơn có trạng thái "Chờ duyệt".',
        task=SimpleNamespace(
            display=None,
            remote_desktop={"connection": "session"},
            remote_json_workflow=True,
            customer_correspondence=False,
            approval_department=None,
            department_approval=False,
            credit_review=True,
            credit_pending_status="Chờ duyệt",
            quotations=False,
        ),
        desktop=DesktopEvidence(),
        sources=SimpleNamespace(source_images=[]),
        documents=SimpleNamespace(image_observed=False),
        correspondence=CorrespondenceEvidence(),
        quotations=QuotationEvidence(),
        credit=CreditEvidence(),
        history=SimpleNamespace(
            messages=[{"role": "system", "content": "Prompt"}, {"role": "user", "content": "Task"}]
        ),
        agent=SimpleNamespace(options=SimpleNamespace(desktop_trace_frames=False)),
        environment=object(),
        time=ControlledDeadline(160, clock=lambda: 20),
        run_tool=AsyncMock(),
    )


def image_result(path, url, labels, links):
    return {
        "ok": True,
        "path": path,
        "size": [1024, 768],
        "labels": labels,
        "link_labels": links,
        "frame_sha256": path,
        "initial_browser_url": url,
        "media_type": "image/png",
        "image_base64": "FRAME_DATA",
    }


class DesktopPreparationTests(unittest.IsolatedAsyncioTestCase):
    async def test_credit_queue_only_replaces_start_with_an_unfiltered_same_origin_url(self):
        for observed_url, expected in (
            (PENDING_URL, PENDING_URL),
            (PENDING_URL + "?status=Cho", FIRST_URL),
            ("https://different.local/pending", FIRST_URL),
        ):
            with self.subTest(observed_url=observed_url):
                run = remote_preparation_run()
                first = image_result(
                    INITIAL_PATH, FIRST_URL, [], [label("Chờ duyệt", 150, 140), label("OR-53", 100, 300)]
                )
                queue = image_result(
                    QUEUE_PATH,
                    observed_url,
                    [
                        label("Số đơn", 100, 200),
                        label("Chờ duyệt", 400, 246),
                        label("02/09/2026 09:15", 200, 246),
                        label("1.250 đ", 260, 246),
                    ],
                    [label("OR-53", 100, 246)],
                )
                jump = {"actions": [{"type": "click", "x": 150, "y": 140}]}
                run.run_tool.side_effect = [({}, first), (jump, queue)]

                with patch("personal_harness.desktop.preparation.record_system_step") as trace:
                    await prepare_desktop_sources(run)

                self.assertEqual(run.task.remote_desktop["start_url"], expected)
                self.assertTrue(run.sources.initial_picture)
                self.assertIs(run.desktop.remote_view, queue)
                self.assertEqual(run.credit.pending_orders["OR-53"]["amount"], 1250)
                self.assertEqual(json.loads(run.run_tool.await_args_list[1].args[1].arguments), jump)
                evidence = [entry.args[2]["initial_read"] for entry in trace.call_args_list]
                self.assertEqual([entry["result"]["path"] for entry in evidence], [INITIAL_PATH, QUEUE_PATH])
                self.assertTrue(all("image_base64" not in entry["result"] for entry in evidence))
                self.assertTrue(
                    run.history.messages[-1]["content"][-1]["image_url"]["url"].endswith("FRAME_DATA")
                )

    async def test_quotation_capture_logs_metadata_and_reuses_the_remaining_time_boundary(self):
        run = remote_preparation_run()
        run.quotations.current_image = []
        reader = QuotationCapture(run)
        screen = image_result(INITIAL_PATH, FIRST_URL, [], [])
        crop = image_result(QUEUE_PATH, FIRST_URL, [], [])
        run.run_tool.side_effect = [
            ({}, screen),
            ({}, crop),
            ({}, {"lines": ["Mã thư ML-10", "khách@example.test"]}),
        ]

        with patch("personal_harness.desktop.workflows.quotation_sources.record_system_step") as trace:
            self.assertIs(await reader.screen([], "Chụp hộp thư."), screen)
            image = await reader.enlarge(QUEUE_PATH, [10, 20, 80, 24], "Phóng to báo giá.")
            draft = await reader.draft_text({"size": [480, 320], "path": QUEUE_PATH}, 120)

        self.assertTrue(reader.within_budget())
        run.time.deadline -= 1
        self.assertFalse(reader.within_budget())
        self.assertEqual(draft, "Mã thư ML-10\nkhách@example.test")
        self.assertEqual(image[0], {"type": "text", "text": "Phóng to báo giá."})
        self.assertIn(INITIAL_PATH, run.quotations.current_image[0]["text"])
        self.assertEqual(
            [next(iter(entry.args[2])) for entry in trace.call_args_list],
            ["quotation_screen", "quotation_image", "quotation_draft"],
        )
        self.assertNotIn("FRAME_DATA", json.dumps(trace.call_args_list, default=str))
