import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from deadline_fixture import ControlledDeadline

from personal_harness.agent.run_state import ToolState, TurnState
from personal_harness.agent.settings import REMOTE_NO_CHANGE
from personal_harness.desktop.interaction.observation import observe_desktop_controls
from personal_harness.desktop.runtime_state import CreditEvidence, DesktopEvidence
from personal_harness.desktop.workflows.approval_reports import (
    APPROVAL_REPORT_EXISTS_MARKER,
)

RECORD = "PC-100"
CLICK_APPROVE = {"type": "click_control", "text": "Duyệt phiếu"}
CLICK_CONFIRM = {"type": "click", "x": 500, "y": 420}
APPROVAL_REPORT = {"da_duyet": [RECORD], "tu_choi": {}, "tong_tien_duyet": 125_000}


def _label(text, x, y):
    return {"text": text, "center": [x, y]}


def _frame(name, **details):
    return {"ok": True, "path": f"/tmp/{name}.png", "frame_sha256": name, "size": [1024, 768], **details}


def _preview():
    return _frame(
        "preview",
        taskbar_top=740,
        image_base64="PREVIEW_PIXELS",
        resolved_clicks=[{"text": "Duyệt phiếu"}],
        labels=[
            _label(f"records.test/vouchers/{RECORD}", 320, 60),
            _label("Xác nhận thao tác", 300, 300),
            _label("Bạn sắp duyệt phiếu", 300, 350),
            _label(RECORD, 300, 370),
        ],
        controls=[{"kind": "button", "text": "Xác nhận", "bounds": [460, 400, 540, 440]}],
    )


def _approval_readback(status):
    return _frame(
        "readback",
        labels=[
            _label(f"records.test/vouchers/{RECORD}", 320, 60),
            _label(f"Phiếu chi {RECORD}", 300, 170),
            _label(f"Trạng thái: {status}", 300, 230),
        ],
    )


def _run(approval=False):
    return SimpleNamespace(
        desktop=DesktopEvidence(approval_details={RECORD: 125_000} if approval else {}),
        credit=CreditEvidence(),
        task=SimpleNamespace(
            credit_pending_status=None,
            approval_department="phong mua hang" if approval else None,
            remote_desktop={"connection": "desktop-session"},
            remote_json_workflow=approval,
            credit_review=False,
            customer_correspondence=False,
            verified_credit_report=False,
        ),
        gateway=SimpleNamespace(connection=object()),
        environment=object(),
        instruction="",
        time=ControlledDeadline(120, clock=lambda: 20),
        outputs=SimpleNamespace(json_outputs=("/app/output/approvals.json",), output_requirements={}),
        run_tool=AsyncMock(),
    )


def _turn(remaining=1):
    turn = TurnState(index=0)
    turn.remaining = remaining
    turn.x11_form_edited = False
    return turn


def _remote_tool(result, *actions):
    tool = _tool("view_remote_screen", result)
    tool.remote_call = True
    tool.arguments = {"actions": list(actions)}
    return tool


def _x11_tool(result, action=None):
    tool = _tool("view_screen", result)
    tool.x11_call = True
    tool.x11_action = action
    return tool


def _tool(name, result):
    tool = ToolState(call=SimpleNamespace(function=SimpleNamespace(name=name)), assistant_call={})
    tool.result = result
    return tool


class DesktopObservationTests(IsolatedAsyncioTestCase):
    async def test_final_approval_reads_confirmation_and_writes_report_with_desktop_connection(self):
        run = _run(approval=True)
        gateway_connection = run.gateway.connection
        preview = _preview()
        after = _approval_readback("Đã duyệt")
        run.run_tool.side_effect = [(None, after), (None, {"ok": True})]
        tool = _remote_tool(preview, CLICK_APPROVE)

        await observe_desktop_controls(run, _turn(), tool)

        confirm, writer = run.run_tool.await_args_list
        self.assertEqual(confirm.args[1].name, "view_remote_screen")
        self.assertEqual(json.loads(confirm.args[1].arguments), {"actions": [CLICK_CONFIRM]})
        self.assertEqual(
            confirm.kwargs["remote_desktop"],
            {"connection": "desktop-session", "viewport": [1024, 768], "taskbar_top": 740},
        )
        self.assertIs(run.gateway.connection, gateway_connection)
        self.assertIs(tool.result, after)
        self.assertIs(run.desktop.remote_view, after)
        self.assertEqual(
            after["last_turn_confirmation"], {"action": CLICK_CONFIRM, "before": preview["path"], "ok": True}
        )
        self.assertNotIn("image_base64", preview)
        self.assertEqual(after["confirmed_desktop_record"], RECORD)
        self.assertEqual(run.desktop.checkpoints[RECORD]["confirmation_path"], preview["path"])
        self.assertEqual(run.desktop.approval_attempted, {RECORD})
        self.assertEqual(writer.args[1].name, "build_json")
        self.assertEqual(json.loads(writer.args[1].arguments)["timeout_sec"], 5)
        self.assertEqual(writer.kwargs["json_outputs"], run.outputs.json_outputs)
        self.assertEqual(after["approval_report_readback"], APPROVAL_REPORT)
        self.assertEqual(run.desktop.saved_approval_report, APPROVAL_REPORT)

    async def test_missing_confirmation_frame_keeps_preview_and_cannot_write_report(self):
        run = _run(approval=True)
        preview = _preview()
        run.run_tool.return_value = None, {"ok": False, "error": "timeout"}
        tool = _remote_tool(preview, CLICK_APPROVE)

        await observe_desktop_controls(run, _turn(), tool)

        run.run_tool.assert_awaited_once()
        self.assertIs(tool.result, preview)
        self.assertFalse(preview["last_turn_confirmation"]["ok"])
        self.assertIn("image_base64", preview)
        self.assertNotIn("confirmed_desktop_record", preview)
        self.assertIsNone(run.desktop.saved_approval_report)

    async def test_final_approval_requires_last_turn_and_more_than_forty_seconds(self):
        for turns, deadline in ((2, 120), (1, 60)):
            with self.subTest(turns=turns, deadline=deadline):
                run = _run(approval=True)
                run.time.deadline = deadline
                tool = _remote_tool(_preview(), CLICK_APPROVE)

                await observe_desktop_controls(run, _turn(turns), tool)

                run.run_tool.assert_not_awaited()
                self.assertEqual(tool.result["decision_preview"]["record"], RECORD)
                self.assertNotIn("last_turn_confirmation", tool.result)

    async def test_unverified_status_keeps_evidence_without_checkpointing_a_report(self):
        run = _run(approval=True)
        after = _approval_readback("Chờ duyệt")
        run.run_tool.return_value = None, after

        await observe_desktop_controls(run, _turn(), _remote_tool(_preview(), CLICK_APPROVE))

        self.assertEqual(run.desktop.checkpoints[RECORD]["read_back_ocr"], "Trạng thái: Chờ duyệt")
        self.assertNotIn("confirmed_desktop_record", after)
        self.assertEqual(run.desktop.approval_readbacks, {})
        run.run_tool.assert_awaited_once()

    async def test_report_checkpoint_defers_at_reserve_and_retries_failed_write(self):
        run = _run(approval=True)
        run.desktop.approval_readbacks[RECORD] = ("approved", 125_000)
        run.time.deadline = 28
        turn = _turn()
        await observe_desktop_controls(run, turn, _remote_tool(_frame("first")))
        run.run_tool.assert_not_awaited()

        run.time.deadline = 29
        run.run_tool.side_effect = [
            (None, {"ok": False}),
            (None, {"ok": True, "stdout": APPROVAL_REPORT_EXISTS_MARKER}),
        ]
        await observe_desktop_controls(run, turn, _remote_tool(_frame("second")))
        self.assertIsNone(run.desktop.saved_approval_report)

        result = _frame("third")
        await observe_desktop_controls(run, turn, _remote_tool(result))
        self.assertEqual(run.desktop.saved_approval_report, APPROVAL_REPORT)
        self.assertNotIn("approval_report_readback", result)
        await observe_desktop_controls(run, turn, _remote_tool(_frame("fourth")))
        self.assertEqual(run.run_tool.await_count, 2)

    async def test_missing_remote_frame_invalidates_attempts_only_when_mutation_is_uncertain(self):
        run = _run(approval=True)
        run.desktop.approval_attempted.add(RECORD)
        turn = _turn()
        await observe_desktop_controls(run, turn, _remote_tool({"error": "outside_viewport"}))
        self.assertEqual(run.desktop.approval_attempted, {RECORD})

        await observe_desktop_controls(run, turn, _remote_tool({"error": "timeout"}))
        self.assertIsNone(run.desktop.approval_attempted)

        run.desktop.approval_attempted = {RECORD}
        await observe_desktop_controls(run, turn, _tool("run_shell", {"ok": True}))
        self.assertIsNone(run.desktop.approval_attempted)

    async def test_remote_replay_requires_a_non_wait_action_and_clears_when_screen_changes(self):
        run = _run()
        run.desktop.remote_view = _frame("same", taskbar_top=740)
        turn = _turn()
        for actions in ([], [{"type": "wait", "seconds": 1}]):
            with self.subTest(actions=actions):
                result = _frame("same", steps_applied=1, region=[0, 80, 200, 200])
                await observe_desktop_controls(run, turn, _remote_tool(result, *actions))
                self.assertIsNone(run.desktop.unchanged_remote_actions)
                self.assertEqual(result["taskbar_top"], 740)

        result = _frame("same", actions_applied=1)
        await observe_desktop_controls(run, turn, _remote_tool(result, CLICK_CONFIRM))
        self.assertEqual(run.desktop.unchanged_remote_actions, [CLICK_CONFIRM])
        self.assertEqual(run.desktop.unchanged_clicks, 1)
        self.assertEqual(result["screen_notice"], REMOTE_NO_CHANGE)

        await observe_desktop_controls(run, turn, _remote_tool(_frame("changed"), CLICK_CONFIRM))
        self.assertIsNone(run.desktop.unchanged_remote_actions)
        self.assertEqual(run.desktop.unchanged_clicks, 0)

    async def test_x11_form_edits_are_remembered_without_a_frame_and_replay_after_readback(self):
        run = _run()
        run.desktop.x11_view = _frame("same")
        turn = _turn()
        await observe_desktop_controls(run, turn, _x11_tool({"form_readback": True}))
        self.assertTrue(turn.x11_form_edited)
        self.assertEqual(run.desktop.x11_view["frame_sha256"], "same")

        action = {"type": "fill", "values": ["value"]}
        result = _frame("same", region=[0, 0, 100, 100], form_readback=True)
        await observe_desktop_controls(run, turn, _x11_tool(result, action))
        self.assertEqual(run.desktop.x11_unchanged_action, action)
        self.assertIn("Các ô chưa đổi", result["screen_notice"])

        await observe_desktop_controls(run, turn, _x11_tool(_frame("changed"), action))
        self.assertIsNone(run.desktop.x11_unchanged_action)

    async def test_credit_order_uses_queue_identity_and_only_saves_the_visible_final_status(self):
        run = _run()
        run.task.credit_pending_status = "Chờ xét hạn mức"
        run.task.credit_review = True
        run.task.verified_credit_report = True
        run.task.remote_json_workflow = True
        run.credit.sources_read.add("KH-52")
        turn = _turn()
        queue = _frame(
            "queue",
            labels=[
                _label("Số đơn", 125, 268),
                _label("13/09/2025 07:31", 450, 300),
                _label("3.140.000 đ", 650, 300),
                _label("Chờ xét hạn mức", 900, 300),
            ],
            link_labels=[_label("OR-31", 125, 300)],
        )
        await observe_desktop_controls(run, turn, _remote_tool(queue))
        self.assertEqual(run.credit.pending_orders["OR-31"]["amount"], 3_140_000)
        self.assertEqual(run.credit.saved_decisions, {})

        order_labels = [
            _label("Đơn bán chịu OR-31", 275, 143),
            _label("Khách hàng: Công ty A (KH-52)", 360, 200),
        ]
        detail = _frame("order", labels=order_labels)
        await observe_desktop_controls(run, turn, _remote_tool(detail))
        self.assertEqual(run.credit.pending_orders["OR-31"]["customer"], "KH-52")
        self.assertEqual(run.credit.calculation_for, "KH-52")

        readback = _frame("approved-order", labels=[*order_labels, _label("Tình trạng: Đã duyệt", 300, 245)])
        await observe_desktop_controls(run, turn, _remote_tool(readback))
        self.assertEqual(readback["confirmed_credit_order"], "OR-31")
        self.assertEqual(run.credit.order_readbacks, {"OR-31": "Đã duyệt"})
        self.assertEqual(run.credit.saved_decisions, {"OR-31": ("approved", None)})

    async def test_x11_retains_only_the_three_latest_distinct_visible_tables(self):
        run = _run()
        run.instruction = "Tìm dòng có số dư cao nhất"
        turn = _turn()
        for index, amount in enumerate((200, 300, 400, 500, 400)):
            result = _frame(
                f"table-{index}",
                labels=[
                    _label("Số dư", 400, 180),
                    _label("Tên A", 130, 215),
                    _label("100", 400, 215),
                    _label("Tên B", 130, 250),
                    _label(str(amount), 400, 250),
                ],
            )
            await observe_desktop_controls(run, turn, _x11_tool(result))
            self.assertEqual(result["visible_table_maximum"]["candidate_y"], 250)

        self.assertEqual(
            [table["rows"][-1]["amount_ocr"] for table in run.desktop.x11_table_maxima],
            ["300", "400", "500"],
        )
