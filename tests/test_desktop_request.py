import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from personal_harness.agent.run_state import ToolState, TurnState
from personal_harness.agent.tool_calls.dispatch import execute_tool
from personal_harness.desktop.interaction.preparation import prepare_desktop_action
from personal_harness.desktop.runtime_state import (
    CorrespondenceEvidence,
    CreditEvidence,
    DesktopEvidence,
)
from personal_harness.desktop.turn_guidance import add_desktop_guidance
from personal_harness.desktop.workflows.credit.turn_guidance import (
    planned_credit_queue_departure,
)
from personal_harness.documents.review_scope import valid_review_crop


def desktop_run(**task_overrides):
    task = SimpleNamespace(
        **{
            "customer_correspondence": False,
            "credit_review": False,
            "department_approval": False,
            "display": None,
            "document_task": SimpleNamespace(enabled=False),
            "irreversible_menu": False,
            "local_desktop": False,
            "remote_desktop": {"start_url": "https://records.test/queue"},
            "remote_json_workflow": False,
            **task_overrides,
        }
    )
    desktop = DesktopEvidence()
    desktop.x11_decision_panel = None
    return SimpleNamespace(
        task=task,
        desktop=desktop,
        correspondence=CorrespondenceEvidence(),
        credit=CreditEvidence(),
        history=SimpleNamespace(),
        tree=SimpleNamespace(),
        run_tool=AsyncMock(),
        instruction="Đối chiếu trạng thái đã ghi.",
    )


def desktop_turn():
    turn = TurnState(1)
    turn.step = {"extra": {}}
    turn.correspondence_action = None
    turn.close_action = None
    turn.credit_queue_departure = None
    turn.crop_candidates = []
    turn.refine_payers = ()
    turn.refine_reasons = ()
    turn.structured_correspondence_tool = None
    turn.local_build = False
    turn.x11_form_edited = False
    return turn


def tool_call(name, arguments):
    function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
    call = SimpleNamespace(id="tool-1", function=SimpleNamespace(**function))
    tool = ToolState(assistant_call={"id": call.id, "function": function}, call=call)
    tool.shell_call = False
    tool.rejection = ""
    return tool


class DesktopRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_credit_balance_rejects_the_unverified_approval_before_execution(self):
        run = desktop_run(credit_review=True)
        run.desktop.remote_view = {"ok": True, "labels": [{"text": "Đơn bán OR-53", "center": [180, 125]}]}
        run.credit.pending_orders["OR-53"] = {"customer": "CUSTOMER-1"}
        run.credit.calculated_orders["OR-53"] = {"overdue": True, "above_limit": False}
        proposed = {"actions": [{"type": "click_control", "text": "Duyệt"}]}
        tool, turn = tool_call("view_remote_screen", proposed), desktop_turn()

        prepare_desktop_action(run, turn, tool)
        await execute_tool(run, turn, tool)

        run.run_tool.assert_not_awaited()
        self.assertFalse(tool.result["ok"])
        self.assertEqual(tool.result["calculation"], run.credit.calculated_orders["OR-53"])
        self.assertEqual(tool.arguments, proposed)

    def test_undo_is_deferred_until_the_edited_fields_can_be_read_back(self):
        run = desktop_run(remote_json_workflow=True)
        run.desktop.remote_view = {
            "ok": True,
            "controls": [{"kind": "button", "text": "Hoàn tác", "bounds": [280, 210, 345, 250]}],
        }
        fill = {"type": "fill", "x": 160, "y": 197, "values": ["Lý do đã đối chiếu"]}
        undo = {"type": "click", "x": 290, "y": 220}
        tool, turn = tool_call("view_remote_screen", {"actions": [fill, undo]}), desktop_turn()

        prepare_desktop_action(run, turn, tool)

        self.assertTrue(tool.before_undo)
        self.assertTrue(turn.step["extra"]["desktop_undo_deferred"])
        self.assertEqual(json.loads(tool.call.function.arguments), {"actions": [fill]})
        self.assertEqual(tool.assistant_call["function"]["arguments"], tool.call.function.arguments)
        self.assertEqual(tool.call.id, "tool-1")

    def test_x11_fill_defers_save_until_readback(self):
        run = desktop_run(remote_desktop=None, local_desktop=True, display=[":8", ":8"])
        fields = [{"point": [150, 160], "value": "Đã đối chiếu"}]
        tool = tool_call("view_screen", {"fields": fields, "click_label": "Lưu", "whole_label": True})
        turn = desktop_turn()

        prepare_desktop_action(run, turn, tool)

        self.assertEqual(tool.pointer, {"display": ":8", "fields": fields})
        self.assertEqual(tool.pointer, json.loads(tool.call.function.arguments))
        self.assertEqual(tool.assistant_call["function"]["arguments"], tool.call.function.arguments)
        self.assertEqual(turn.step["extra"]["x11_save_deferred"], "Lưu")

    async def test_x11_readback_and_observed_panel_guards_block_execution(self):
        run = desktop_run(remote_desktop=None, local_desktop=True)
        observed_controls = {"approve": [220, 290]}
        run.desktop.x11_decision_panel = {
            "bounds": [180, 260, 300, 340],
            "observed_controls": observed_controls,
            "reason_codes": [],
        }
        turn = desktop_turn()
        for edited, error in ((True, "form_readback_required"), (False, "use_screen_decisions")):
            turn.x11_form_edited = edited
            tool = tool_call("view_screen", {"display": ":8", "click": [220, 290]})

            prepare_desktop_action(run, turn, tool)
            await execute_tool(run, turn, tool)

            self.assertEqual(tool.result["error"], error)
            if not edited:
                self.assertEqual(tool.result["observed_controls"], observed_controls)
        run.run_tool.assert_not_awaited()

    def test_planned_reply_precedes_ticket_close_and_is_consumed_once(self):
        run = desktop_run(customer_correspondence=True)
        run.desktop.remote_view = {"frame_sha256": "observed-screen"}
        run.correspondence.plan = {"REQUEST-42": ["buyer@example.test", "Hồ sơ", "REQUEST-42", "Đã kiểm"]}
        run.correspondence.accepted.add("TICKET-13")
        turn = desktop_turn()
        click = {"type": "click", "x": 170, "y": 250}
        turn.correspondence_action = ("REQUEST-42", click)
        turn.close_action = ("TICKET-13", [{"type": "click_control", "text": "Lưu"}])
        reply = tool_call("view_remote_screen", {"actions": [{"type": "capture"}]})
        close_ticket = tool_call("view_remote_screen", {"actions": [{"type": "capture"}]})

        prepare_desktop_action(run, turn, reply)
        prepare_desktop_action(run, turn, close_ticket)

        self.assertEqual(json.loads(reply.call.function.arguments), {"actions": [click]})
        self.assertEqual(run.correspondence.send_attempts, {"REQUEST-42"})
        self.assertIsNone(turn.correspondence_action)
        self.assertEqual(close_ticket.planned_ticket_row_save, "TICKET-13")
        self.assertEqual(run.correspondence.close_visited, {("observed-screen", "TICKET-13")})
        self.assertIsNone(turn.close_action)

    async def test_invalidated_correspondence_actions_never_reach_the_desktop(self):
        run = desktop_run(customer_correspondence=True)
        turn = desktop_turn()
        turn.correspondence_action = ("ML-42", {"type": "click", "x": 950, "y": 530})
        turn.close_action = ("TK-31", [{"type": "click_control", "text": "Lưu"}])
        run.correspondence.superseded_mail["ML-42"] = {"record": "ML-42"}
        run.correspondence.inbox["KH-52"] = {"record": "ML-43"}
        run.desktop.remote_view = {
            "frame_sha256": "compose", "size": [1280, 720],
            "labels": [{"text": "Soạn thư", "center": [40, 474]},
                       {"text": "Trả lời thư số ML-42", "center": [650, 530]}],
            "compose_controls": [{"kind": "button", "text": "Gửi", "center": [950, 530]}],
        }
        capture = {"actions": [{"type": "capture"}]}
        manual = {"actions": [{"type": "capture"}, {"type": "click_control", "text": "Gửi"}]}
        for arguments, error in ((capture, "superseded_reply_parent"), (capture, "correspondence_ticket_review_required"),
                                 (manual, "superseded_reply_parent")):
            tool = tool_call("view_remote_screen", arguments)
            prepare_desktop_action(run, turn, tool)
            await execute_tool(run, turn, tool)
            self.assertEqual(tool.result["error"], error)
        run.run_tool.assert_not_awaited()
        self.assertFalse(run.correspondence.send_attempts)
        self.assertFalse(run.correspondence.close_visited)

    def test_credit_queue_departure_rewrites_at_most_one_call(self):
        run = desktop_run(credit_review=True, uses_reason_codes=False)
        run.credit.pending_orders = {"O-1": {"customer": "CUSTOMER-1"}}
        run.credit.calculated_orders = {"O-1": {}}
        run.desktop.remote_view = {"ok": True, "customer_reference_read": {"customer": "CUSTOMER-1"}}
        turn = desktop_turn()
        turn.unread_handwritten = []
        turn.reminders = []
        turn.credit_queue_departure = planned_credit_queue_departure(run)
        self.assertEqual(turn.credit_queue_departure, ("profile", "CUSTOMER-1"))
        add_desktop_guidance(run, turn)
        self.assertTrue(any("mở đơn tiếp theo" in item for item in turn.reminders))
        self.assertEqual(turn.credit_queue_departure, ("profile", "CUSTOMER-1"))
        proposed = {"actions": [{"type": "capture"}]}
        first = tool_call("view_remote_screen", proposed)
        second = tool_call("view_remote_screen", proposed)

        prepare_desktop_action(run, turn, first)
        prepare_desktop_action(run, turn, second)

        self.assertEqual(
            json.loads(first.call.function.arguments), {"actions": [{"type": "return_to_start"}]}
        )
        self.assertEqual(json.loads(second.call.function.arguments), proposed)
        self.assertEqual(run.credit.queue_departures, {turn.credit_queue_departure})
        self.assertIsNone(planned_credit_queue_departure(run))

    def test_credit_queue_ignores_incomplete_profile_readback_and_keeps_valid_saved_departure(self):
        run = desktop_run(credit_review=True)
        run.credit.pending_orders = {"O-2": {"customer": "C-3"}}
        run.credit.calculated_orders = {"O-2": {}}
        for evidence in (
            {"ok": True},
            {"customer": ["C-3"]},
            {"customer": "C-3", "returned_to_order": None},
            {"customer": "C-3", "returned_to_order": {"matches": True}},
        ):
            with self.subTest(evidence=evidence):
                run.desktop.remote_view = {"ok": True, "customer_reference_read": evidence}
                self.assertIsNone(planned_credit_queue_departure(run))

        run.desktop.remote_view = {"ok": True, "confirmed_credit_order": "O-1"}
        self.assertEqual(planned_credit_queue_departure(run), ("saved", "O-1"))
        run.credit.order_readbacks["O-2"] = "Đã lưu"
        self.assertIsNone(planned_credit_queue_departure(run))

    def test_review_crop_scope_uses_the_observed_page_and_rejects_enhanced_payer_crops(self):
        turn = desktop_turn()
        pdf = "/app/files/source.pdf"
        photo = "/app/files/source.png"
        turn.crop_candidates = [(pdf, 2, [])]
        turn.refine_payers = {photo}
        region = [10, 30, 60, 25]
        self.assertTrue(
            valid_review_crop(turn, tool_call("view_image", {"path": pdf, "page": 2, "region": region}))
        )
        self.assertFalse(valid_review_crop(turn, tool_call("view_image", {"path": photo, "region": region})))
        self.assertFalse(
            valid_review_crop(turn, tool_call("view_image", {"path": pdf, "page": 1, "region": region}))
        )
        turn.crop_candidates = []
        self.assertTrue(valid_review_crop(turn, tool_call("view_image", {"path": photo, "region": region})))
        self.assertFalse(
            valid_review_crop(
                turn, tool_call("view_image", {"path": photo, "region": region, "enhance": True})
            )
        )
