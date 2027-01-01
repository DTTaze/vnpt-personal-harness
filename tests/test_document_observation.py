import base64
import json
import shlex
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from deadline_fixture import ControlledDeadline

from personal_harness.agent.run_state import OutputProgress, ToolState, TurnState
from personal_harness.desktop.runtime_state import CorrespondenceEvidence
from personal_harness.documents.runtime_state import DocumentEvidence
from personal_harness.documents.transcription import observe_transcription
from personal_harness.documents.visual_observation import (
    capture_web_ocr_preview,
    observe_images,
)
from personal_harness.operations.runtime_state import TreeEvidence
from personal_harness.web.evidence.delivery import DeliveryEvidence
from personal_harness.web.evidence.write_observation import observe_service_writes
from personal_harness.web.runtime_state import WebEvidence

IMAGE = "/app/input/receipt.png"
OTHER_IMAGE = "/app/input/second.png"
TEXT = "/tmp/transcription.json"
OUTPUT = "/app/output/receipts.csv"
NUMBER = "00431"
PNG_BYTES = b"\x89PNG\r\n\x1a\nfixture"
PNG = base64.b64encode(PNG_BYTES).decode("ascii")


def _run():
    outputs = OutputProgress(output_review_used=True)
    outputs.expected_outputs = [OUTPUT]
    outputs.json_outputs = ()
    outputs.json_requirements = {}
    outputs.output_requirements = {OUTPUT: {"standard_csv": True}}
    return SimpleNamespace(
        agent=SimpleNamespace(options=SimpleNamespace(desktop_trace_frames=False)),
        correspondence=CorrespondenceEvidence(),
        context=SimpleNamespace(metadata={}),
        documents=DocumentEvidence(),
        tree=TreeEvidence(),
        delivery=DeliveryEvidence(),
        web=WebEvidence(),
        task=SimpleNamespace(
            customer_correspondence=False,
            web_task=SimpleNamespace(enabled=False, service_write=False, delivery_receipts=False),
            document_task=SimpleNamespace(
                handwritten=False,
                handwritten_names=False,
                retail_receipts=None,
                review_receipt_names=False,
                review_receipt_reasons=False,
            ),
        ),
        history=SimpleNamespace(batch_write_confirmed=False),
        gateway=SimpleNamespace(pending_reminder=""),
        outputs=outputs,
        instruction="Đọc chứng từ từ nguồn trong đề với phiên `/app/fixture.session`.",
        environment=object(),
        time=ControlledDeadline(200, clock=lambda: 20),
        run_tool=AsyncMock(),
        sources=SimpleNamespace(prepared=[]),
    )


def _turn():
    turn = TurnState(index=2)
    turn.images = []
    turn.step = {"tool_calls": []}
    turn.document_visual_review = False
    turn.resolve_payers = False
    turn.refine_payers = ()
    turn.pending_payers = ()
    turn.read_reasons = False
    turn.refine_reasons = ()
    turn.pending_reasons = ()
    turn.crop_candidates = []
    turn.transcribe_now = False
    turn.verified_outputs = False
    return turn


def _tool(name, result, arguments=None, *, remote=False):
    tool = ToolState(
        call=SimpleNamespace(id="call-1", function=SimpleNamespace(name=name)),
        assistant_call={},
    )
    tool.result = result
    tool.arguments = arguments if arguments is not None else {}
    tool.remote_call = remote
    return tool


def _frame(path=IMAGE, **metadata):
    return {"ok": True, "path": path, "image_base64": PNG, "media_type": "image/png", **metadata}


def _transcription(text, path=IMAGE):
    return _tool("record_image_text", {"ok": True, "path": TEXT}, {"sources": [{"path": path, "text": text}]})


class ImageObservationTests(IsolatedAsyncioTestCase):
    async def test_crop_observation_retires_only_the_receipt_that_returned_a_frame(self):
        run = _run()
        turn = _turn()
        turn.refine_payers = (IMAGE, OTHER_IMAGE)

        observe_images(run, turn, _tool("view_image", {"ok": False}, {"path": OTHER_IMAGE}))
        observe_images(run, turn, _tool("view_image", _frame(region=[10, 20, 45, 14])))

        self.assertEqual(run.documents.receipt_refinement_attempted, {IMAGE})
        self.assertEqual(set(run.documents.receipt_refined_crops), {IMAGE})

    async def test_transcription_marks_only_sources_confirmed_in_the_saved_result(self):
        run = _run()
        turn = _turn()
        turn.transcribe_now = True
        turn.resolve_payers = True
        turn.pending_payers = (IMAGE, OTHER_IMAGE)
        copied = _transcription("Họ và tên người nộp tiền: Lê Minh")

        await observe_transcription(run, turn, _tool("record_image_text", {"ok": False}, copied.arguments))
        self.assertFalse(run.documents.transcription_saved_for_batch)
        self.assertFalse(run.documents.receipt_review_attempted)

        await observe_transcription(run, turn, copied)

        self.assertTrue(run.documents.transcription_saved_for_batch)
        self.assertEqual(run.documents.receipt_review_attempted, {IMAGE})

    async def test_invalid_checkpoint_is_discarded_while_valid_frame_becomes_evidence(self):
        run = _run()
        turn = _turn()
        run.task.document_task.handwritten = True
        bad_frame = _frame(OTHER_IMAGE, region=[10, 20])
        valid_frame = _frame(media_type="image/jpeg", page=[], size=[100], checkpoints=[None, bad_frame])

        observe_images(run, turn, _tool("view_image", valid_frame))

        self.assertNotIn("image_base64", bad_frame)
        self.assertNotIn("image_base64", valid_frame)
        self.assertEqual(run.documents.opened_handwritten_images, {IMAGE})
        self.assertEqual(set(run.documents.document_review_frames), {(IMAGE, None, ())})
        self.assertEqual(len(turn.images), 2)
        self.assertEqual(turn.images[1]["image_url"]["url"], f"data:image/jpeg;base64,{PNG}")

    async def test_web_ocr_preview_is_captured_once_and_pixels_are_sent_outside_the_tool_result(self):
        run = _run()
        turn = _turn()
        run.task.web_task.enabled = True
        tool = _tool("ocr_image", {"ok": True}, {"path": IMAGE})
        captured = _frame()
        run.run_tool.return_value = {}, captured

        await capture_web_ocr_preview(run, turn, tool)
        observe_images(run, turn, tool)
        await capture_web_ocr_preview(run, turn, tool)

        run.run_tool.assert_awaited_once()
        call = run.run_tool.await_args.args[1]
        self.assertEqual(call.name, "view_image")
        self.assertEqual(json.loads(call.arguments), {"path": IMAGE})
        self.assertEqual(run.web.image_paths, {(IMAGE, None)})
        self.assertNotIn("image_base64", tool.result["visual"])
        self.assertTrue(run.documents.image_observed)
        self.assertEqual(run.documents.last_image_turn, turn.index)
        self.assertEqual(turn.images[1]["image_url"]["url"], f"data:image/png;base64,{PNG}")

    async def test_remote_certificate_preview_is_forwarded_after_parent_frame_and_kept_for_report(self):
        run = _run()
        turn = _turn()
        run.task.customer_correspondence = True
        run.agent.options.desktop_trace_frames = True
        certificate = _frame("/tmp/certificate.png", target_label="Giấy chứng nhận")
        checkpoint = _frame("/tmp/mail.png", certificate_preview=certificate, after_action=2)
        result = _frame(
            "/tmp/screen.png",
            checkpoints=[checkpoint],
            link_labels=[{"text": "Hộp thư", "center": [88, 150]}],
            controls=[{"kind": "field", "text": "", "center": [200, 450]}],
            coordinates=True,
        )
        with TemporaryDirectory() as directory:
            run.agent.logs_dir = Path(directory)
            observe_images(run, turn, _tool("view_remote_screen", result, remote=True))
            files = sorted(run.agent.logs_dir.glob("*.png"))
            self.assertEqual(
                [file.name for file in files], [f"desktop-002-01-0{index}.png" for index in (1, 2, 3)]
            )
            self.assertTrue(all(file.read_bytes() == PNG_BYTES for file in files))
        self.assertTrue(all("image_base64" not in frame for frame in (checkpoint, result, certificate)))
        self.assertIn("Chụp sau 2 thao tác", turn.images[0]["text"])
        self.assertIn("Hộp thư tại [88, 150]", turn.images[2]["text"])
        self.assertIn("Ô nhập tại [200, 450]", turn.images[2]["text"])
        self.assertIs(run.correspondence.previews[certificate["path"]], turn.images[5])

    async def test_full_image_adds_tree_sources_and_crop_keeps_the_document_review_identity(self):
        run = _run()
        turn = _turn()
        run.task.document_task.handwritten = True
        run.task.document_task.handwritten_names = True
        run.task.web_task.enabled = True
        run.documents.transcription_saved_for_batch = True
        run.tree.plan_writer = "summarize_logs"
        run.tree.contact_sheets[IMAGE] = [("/tmp/part-a.png", 1), ("/tmp/part-b.png", 2)]
        full = _frame(page=2, size=[720, 1080], panels=[{"path": "/tmp/part-a.png"}])
        observe_images(run, turn, _tool("view_image", full))
        self.assertEqual(run.tree.observed_tree_sources, {IMAGE, "/tmp/part-a.png", "/tmp/part-b.png"})
        self.assertIn(IMAGE, run.documents.opened_handwritten_images)
        self.assertFalse(run.documents.transcription_saved_for_batch)
        self.assertEqual(run.web.image_paths, set())

        region = [10, 20, 30, 40]
        turn.crop_candidates = [(IMAGE, 2, ())]
        turn.refine_payers = (IMAGE,)
        turn.refine_reasons = (IMAGE,)
        observe_images(run, turn, _tool("view_image", _frame(page=2, region=region)))
        crop_key = IMAGE, 2, tuple(region)
        self.assertEqual(run.documents.document_name_crops[(IMAGE, 2)], crop_key)
        self.assertIs(
            run.documents.receipt_refined_crops[IMAGE], run.documents.document_review_frames[crop_key]
        )
        self.assertIs(
            run.documents.receipt_reason_crops[IMAGE], run.documents.document_review_frames[crop_key]
        )

    async def test_service_write_observations_count_success_without_counting_a_preview_or_replay(self):
        run = _run()
        run.task.web_task.service_write = True
        run.context.metadata["source_document_batch_size"] = 2
        for detail in ({"captured_page": "/tmp/form.json"}, {"http_write_replays": {"total": 1}}):
            observe_service_writes(run, _tool("submit_web_form", {"ok": True, **detail}))
        self.assertNotIn("service_write_responses", run.context.metadata)

        observe_service_writes(run, _tool("submit_web_json", {"ok": True}))
        observe_service_writes(run, _tool("build_json", {"ok": True, "http_write_responses": {"total": 2}}))
        self.assertEqual(run.context.metadata["service_write_responses"], 3)
        self.assertTrue(run.history.batch_write_confirmed)
        observe_service_writes(run, _tool("run_shell", {"ok": False, "http_write_responses": {"total": 1}}))
        self.assertEqual(run.context.metadata["service_write_responses"], 4)
        self.assertIn("Đọc lại trạng thái", run.gateway.pending_reminder)

    async def test_malformed_service_write_receipts_do_not_count_as_acknowledgements(self):
        for responses in ({}, [], {"sample": []}, {"total": True}, {"total": -1}, {"total": "3"}):
            with self.subTest(responses=responses):
                run = _run()
                run.task.web_task.service_write = True
                run.context.metadata["source_document_batch_size"] = 2
                tool = _tool("submit_web_form", {"ok": True, "http_write_responses": responses})

                observe_service_writes(run, tool)

                self.assertNotIn("service_write_responses", run.context.metadata)
                self.assertFalse(run.history.batch_write_confirmed)


class TranscriptionObservationTests(IsolatedAsyncioTestCase):
    async def test_records_only_successful_transcriptions_for_tree_sources_that_were_observed(self):
        run = _run()
        turn = _turn()
        run.tree.config_source = "/app/config"
        run.tree.config_note = "Đối chiếu giá trị."
        run.tree.inventory["text_files"] = ["/app/config/app.env"]
        run.tree.remember_image_source(IMAGE)
        copied = _transcription("Một dòng đã đọc.")
        copied.result["ok"] = False

        await observe_transcription(run, turn, copied)
        self.assertEqual(run.documents.image_text_paths, [])
        copied.result["ok"] = True
        copied.arguments["sources"].append({"path": OTHER_IMAGE, "text": "Chưa xem"})
        await observe_transcription(run, turn, copied)

        self.assertEqual(run.documents.image_text_paths, [TEXT])
        self.assertTrue(run.context.metadata["image_transcription_saved"])
        self.assertEqual(run.tree.tree_transcriptions, {IMAGE: "Một dòng đã đọc."})

    async def test_payer_review_rejects_conflicting_numbers_but_accepts_a_scoped_crop_without_a_number(self):
        run = _run()
        turn = _turn()
        run.task.document_task.review_receipt_names = True
        run.task.document_task.review_receipt_reasons = True
        await observe_transcription(run, turn, _transcription(f"Số phiếu: {NUMBER}\nnguoi_nop: Lê Minh"))
        self.assertEqual(run.documents.receipt_payer_sources[IMAGE]["name"], "Lê Minh")
        self.assertEqual(run.documents.receipt_source_numbers[IMAGE], NUMBER)

        turn.document_visual_review = True
        await observe_transcription(run, turn, _transcription("nguoi_nop: Lê Hưng"))
        self.assertEqual(run.documents.disputed_payers[IMAGE]["crop_read"], "Lê Hưng")
        self.assertIn(TEXT, run.gateway.pending_reminder)
        self.assertFalse(run.outputs.output_review_used)

        turn.document_visual_review = False
        turn.resolve_payers = True
        turn.pending_payers = (IMAGE,)
        for text in (f"Số phiếu: {NUMBER}\nSố phiếu: 00881", "Số phiếu: 00881"):
            with self.subTest(numbers=text):
                tool = _transcription(f"{text}\nnguoi_nop: Lê Hưng")
                await observe_transcription(run, turn, tool)
                self.assertNotIn("receipt_payer_readback", tool.result)
        run.run_tool.assert_not_awaited()

        run.run_tool.return_value = {}, {"ok": True, "output_checks": [{"path": OUTPUT, "status": "ok"}]}
        tool = _transcription("nguoi_nop: Lê Hưng")
        await observe_transcription(run, turn, tool)
        run.run_tool.assert_awaited_once()
        arguments = json.loads(run.run_tool.await_args.args[1].arguments)
        self.assertEqual(arguments["timeout_sec"], 12)
        self.assertEqual(json.loads(shlex.split(arguments["command"])[-1]), {NUMBER: "Lê Hưng"})
        self.assertEqual(tool.result["receipt_payer_readback"]["numbers"], [NUMBER])
        self.assertTrue(run.outputs.output_check_current)
        self.assertNotIn("stop_reason", run.context.metadata)

    async def test_receipt_reason_uses_known_number_only_for_consistent_scoped_sources(self):
        run = _run()
        turn = _turn()
        turn.read_reasons = True
        turn.pending_reasons = (IMAGE,)
        run.documents.receipt_source_numbers = {IMAGE: NUMBER, OTHER_IMAGE: "00881"}
        for path, text in (
            (IMAGE, f"Lý do: Đóng phí\nSố phiếu: {NUMBER}\nSố phiếu: 00881"),
            (IMAGE, "Lý do: Chưa rõ"),
            (OTHER_IMAGE, "Lý do: Đóng phí"),
        ):
            await observe_transcription(run, turn, _transcription(text, path))
        self.assertEqual(run.documents.receipt_reasons, {})

        await observe_transcription(run, turn, _transcription(f"Lý do: Đóng phí\nSố phiếu: {NUMBER}"))
        await observe_transcription(run, turn, _transcription("Lý do: Đóng phí"))
        self.assertEqual(run.documents.receipt_reasons, {IMAGE: {"Đóng phí"}})

    async def test_retail_workbook_waits_for_every_viewed_image_and_records_saved_totals(self):
        run = _run()
        turn = _turn()
        run.task.document_task.retail_receipts = {
            "sheet": "Tổng hợp",
            "headers": ["Cửa hàng", "Số tiền"],
            "unreadable": "Chưa rõ",
            "store_count": 1,
            "image_count": 2,
        }
        run.outputs.expected_outputs = ["/app/output/retail.xlsx"]
        run.documents.retail_images = {IMAGE, OTHER_IMAGE}
        run.documents.transcription_saved_for_batch = True
        observe_images(run, turn, _tool("view_image", _frame()))
        first = _transcription("Cửa hàng: Tiệm A\nTổng tiền: 5000")
        second = _transcription("Cửa hàng: Tiệm A\nTổng tiền: 10000", OTHER_IMAGE)

        await observe_transcription(run, turn, first)
        await observe_transcription(run, turn, second)
        self.assertFalse(run.documents.transcription_saved_for_batch)
        self.assertNotIn(OTHER_IMAGE, run.documents.retail_transcriptions)
        run.run_tool.assert_not_awaited()

        observe_images(run, turn, _tool("view_image", _frame(OTHER_IMAGE)))
        run.time.deadline = 65
        await observe_transcription(run, turn, second)
        run.run_tool.assert_not_awaited()
        run.time.deadline = 66
        run.run_tool.return_value = {}, {"ok": True, "output_checks": [{"path": OUTPUT, "status": "ok"}]}
        await observe_transcription(run, turn, second)
        self.assertNotIn("stop_reason", run.context.metadata)
        self.assertFalse(run.outputs.output_check_current)
        self.assertFalse(second.result["retail_receipt_workbook"]["ok"])

        run.run_tool.return_value = {}, {"ok": True, "output_checks": [
            {"path": run.outputs.expected_outputs[0], "status": "ok"},
        ]}
        await observe_transcription(run, turn, second)
        args = json.loads(run.run_tool.await_args.args[1].arguments)
        self.assertEqual(
            json.loads(shlex.split(args["command"])[-1]), [["Cửa hàng", "Số tiền"], ["Tiệm A", 15000]]
        )
        self.assertEqual(run.context.metadata["stop_reason"], "workbook_values_verified")
        self.assertTrue(second.result["retail_receipt_workbook"]["ok"])

    async def test_delivery_lookup_uses_recent_saved_transcriptions_before_applying_receipt_batch(self):
        run = _run()
        turn = _turn()
        run.task.web_task.delivery_receipts = True
        run.documents.image_text_paths.extend(f"/tmp/older-{n}.json" for n in range(10))
        seen = {"url": "http://fixture.test/order/21"}
        run.sources.prepared = [{"tool": "read_web", "result": {"pages": [seen]}}]
        loaded = {
            "ok": True,
            "pages": [seen],
            "receipt_plans": [{
                "order": "OR-21", "delivery": "DL-31", "image": IMAGE, "page_url": seen["url"],
                "lines": {"SKU-1": {"to_receive": 2}}, "total_value": 10,
            }],
        }
        tool = _transcription("Phiếu giao đã đọc")
        lookup = {"observed": "order-list"}
        expected_paths = [*run.documents.image_text_paths[-7:], TEXT]
        with (
            patch(
                "personal_harness.web.workflows.delivery.observed_receipt_lookup", return_value=lookup
            ) as select,
            patch("personal_harness.web.workflows.delivery.collect_web_pages", return_value=loaded) as load,
            patch("personal_harness.web.workflows.delivery.apply_api_receipt_batch") as apply,
        ):

            async def verify_decisions(state, supplied):
                self.assertIs(supplied.result["receipt_order_read"], loaded)
                self.assertIn(("OR-21", "DL-31"), state.delivery.plans)

            apply.side_effect = verify_decisions
            await observe_transcription(run, turn, tool)

        select.assert_called_once_with([seen], run.web.sources)
        self.assertEqual(load.await_args.args[1]["receipt_transcriptions"], expected_paths)
        self.assertEqual(load.await_args.args[1]["receipt_lookup"], lookup)
        apply.assert_awaited_once_with(run, tool)
