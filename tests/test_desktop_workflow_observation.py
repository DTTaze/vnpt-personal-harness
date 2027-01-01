import json
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from deadline_fixture import ControlledDeadline

from personal_harness.agent.run_state import OutputProgress, ToolState, TurnState
from personal_harness.desktop.runtime_state import (
    CorrespondenceEvidence,
    CreditEvidence,
    DesktopEvidence,
    QuotationEvidence,
)
from personal_harness.desktop.workflows.correspondence.observation import (
    observe_correspondence,
)
from personal_harness.desktop.workflows.correspondence.reports import (
    CorrespondenceReplyPlan,
)
from personal_harness.desktop.workflows.credit.observation import (
    observe_credit_workflow,
)
from personal_harness.desktop.workflows.quotation_observation import (
    observe_quotation_report,
)

REPORT = "/app/output/report.json"
CUSTOMER = "KH-52"
TICKET = "TK-31"
MESSAGE = "ML-42"
ORDER = "OR-21"
RECIPIENT = "buyer@example.test"
PENDING = "Chờ xét hạn mức"


def _label(text, x, y):
    return {"text": text, "center": [x, y]}


def _frame(name, *labels, **details):
    return {
        "ok": True,
        "size": [1280, 720],
        "labels": list(labels),
        "path": f"/tmp/{name}.png",
        "frame_sha256": name,
        **details,
    }


def _run(*, correspondence=False, credit=False, remaining=100):
    outputs = OutputProgress(rules_recorded=True)
    outputs.json_outputs = (REPORT,)
    return SimpleNamespace(
        environment=object(),
        instruction="",
        task=SimpleNamespace(
            customer_correspondence=correspondence,
            credit_review=credit,
            credit_pending_status=PENDING if credit else None,
            remote_desktop={"connection": "desktop-session"},
        ),
        desktop=DesktopEvidence(),
        correspondence=CorrespondenceEvidence(),
        credit=CreditEvidence(),
        quotations=QuotationEvidence(),
        outputs=outputs,
        time=ControlledDeadline(120, clock=lambda: 120 - remaining),
        run_tool=AsyncMock(),
    )


def _tool(result, *actions, name="view_remote_screen"):
    tool = ToolState(call=SimpleNamespace(function=SimpleNamespace(name=name)), assistant_call={})
    tool.remote_call = name == "view_remote_screen"
    tool.arguments = {"actions": list(actions)}
    tool.result = result
    tool.requested = None
    tool.screen_connection = {"connection": "current-screen"}
    return tool


def _inbox(record, hour):
    return _frame(
        f"inbox-{record}",
        _label("Hộp thư đến", 94, 150),
        _label(record, 55, 250),
        _label(RECIPIENT, 150, 250),
        _label(f"Cập nhật địa chỉ {CUSTOMER}", 340, 250),
        _label(f"15.08.2026 {hour}:12", 540, 250),
    )


def _tickets():
    return _frame(
        "tickets",
        _label("Phiếu yêu cầu", 96, 190),
        _label("Chú thích TT: DO Đã đóng MP Mở", 150, 474),
        _label(TICKET, 55, 348),
        _label(f"Hồ sơ hiện có của {CUSTOMER}", 420, 348),
        _label("MP", 1150, 348),
        taskbar_top=685,
    )


class CorrespondenceObservationTests(IsolatedAsyncioTestCase):
    async def test_newer_mail_invalidates_the_affected_reply_and_preserves_attempted_readback(self):
        newer = "ML-44"
        other_customer, other_ticket, other_mail = "KH-53", "TK-32", "ML-45"
        for sending_started in (False, True):
            with self.subTest(sending_started=sending_started):
                run = _run(correspondence=True)
                evidence = run.correspondence
                evidence.tickets = {TICKET: {"customer": CUSTOMER}, other_ticket: {"customer": other_customer}}
                evidence.inbox = {
                    CUSTOMER: {"record": MESSAGE, "received": "2026-08-15T09:12", "sender": RECIPIENT},
                    other_customer: {"record": other_mail, "received": "2026-08-15T10:00"},
                }
                plan = CorrespondenceReplyPlan(
                    replies={MESSAGE: [RECIPIENT, "Hồ sơ", MESSAGE, "Đã kiểm"],
                             other_mail: ["other@example.test", "Hồ sơ", other_mail, "Đã kiểm"]},
                    accepted_tickets=frozenset({TICKET, other_ticket}),
                    source_messages={CUSTOMER: MESSAGE, other_customer: other_mail},
                )
                self.assertTrue(evidence.remember_published_plan(plan))
                evidence.draft = MESSAGE
                if sending_started:
                    evidence.send_attempts.add(MESSAGE)
                run.outputs.output_check_current = True
                tool = _tool(_inbox(newer, "14"), {"type": "type", "text": "Đã đọc"})

                await observe_correspondence(run, tool)

                self.assertEqual(evidence.inbox[CUSTOMER]["record"], newer)
                self.assertIn(MESSAGE, evidence.superseded_mail)
                self.assertEqual(tool.result["correspondence_superseded_replies"], [MESSAGE])
                self.assertFalse(run.outputs.output_check_current)
                self.assertIsNone(evidence.draft)
                self.assertFalse(evidence.remember_published_plan(plan))
                if sending_started:
                    self.assertEqual(evidence.accepted, {other_ticket})
                    self.assertEqual(evidence.plan, {other_mail: plan.replies[other_mail]})
                    sent_frame = _frame("old-sent", _label("Thư đã gửi", 65, 373), _label(RECIPIENT, 145, 445),
                                        _label(MESSAGE, 410, 444), _label("Gửi thư", 60, 493))
                    await observe_correspondence(run, _tool(sent_frame))
                    self.assertEqual(evidence.sent[MESSAGE]["to"], RECIPIENT)
                    self.assertNotIn(newer, evidence.sent)
                else:
                    self.assertIsNone(evidence.plan)
                    self.assertFalse(evidence.accepted)

    async def test_ticket_list_loads_scoped_inbox_and_reads_unregistered_ticket_once(self):
        run = _run(correspondence=True)
        run.correspondence.initial_inbox = _inbox(MESSAGE, "09")
        tickets = _tickets()
        references = _frame("references")
        visit_arguments = {"checked": True}
        run.run_tool.return_value = visit_arguments, references
        tool = _tool(tickets)

        await observe_correspondence(run, tool)

        self.assertEqual(run.correspondence.tickets[TICKET]["customer"], CUSTOMER)
        self.assertEqual(run.correspondence.inbox[CUSTOMER]["record"], MESSAGE)
        self.assertEqual(run.correspondence.status_codes, {"open": "MP", "closed": "DO"})
        self.assertEqual(run.correspondence.reference_visit_attempts, {TICKET})
        call = run.run_tool.await_args
        visit = json.loads(call.args[1].arguments)["actions"][0]
        self.assertEqual(visit["values"], [TICKET])
        self.assertEqual(visit["text"], "Phiếu yêu cầu")
        self.assertEqual(
            call.kwargs["remote_desktop"],
            {"connection": "desktop-session", "viewport": [1280, 720], "taskbar_top": 685},
        )
        self.assertIs(tool.result, references)
        self.assertEqual(references["correspondence_reference_read"]["source"], tickets["path"])

        await observe_correspondence(run, _tool(tickets))
        run.run_tool.assert_awaited_once()

    async def test_editing_preserves_newest_inbox_without_opening_references(self):
        run = _run(correspondence=True)
        run.correspondence.tickets[TICKET] = {"customer": CUSTOMER}
        run.correspondence.inbox[CUSTOMER] = {"record": MESSAGE, "received": "2026-08-15T12:00"}
        edit = {"type": "fill_label", "text": "Nội dung", "values": ["Nháp"]}

        await observe_correspondence(run, _tool(_inbox("ML-43", "09"), edit))
        self.assertEqual(run.correspondence.inbox[CUSTOMER]["record"], MESSAGE)
        await observe_correspondence(run, _tool(_inbox("ML-44", "14"), edit))
        self.assertEqual(run.correspondence.inbox[CUSTOMER]["record"], "ML-44")
        run.run_tool.assert_not_awaited()

    async def test_missing_reference_frame_preserves_visible_list(self):
        run = _run(correspondence=True)
        run.run_tool.return_value = {"visit": TICKET}, {"ok": False, "error": "timeout"}
        tickets = _tickets()
        tool = _tool(tickets)

        await observe_correspondence(run, tool)

        self.assertIs(tool.result, tickets)
        self.assertEqual(tool.requested, {"visit": TICKET})
        self.assertEqual(run.correspondence.reference_visit_attempts, {TICKET})

    async def test_send_attempt_and_sent_readback_are_independently_recorded(self):
        run = _run(correspondence=True)
        run.correspondence.inbox[CUSTOMER] = {"record": MESSAGE, "sender": RECIPIENT}
        draft = _tool(_frame("draft", actions_applied=1))
        draft.draft_pending = True
        draft.planned_reply = MESSAGE
        await observe_correspondence(run, draft)
        self.assertEqual(run.correspondence.draft, MESSAGE)
        self.assertIn("correspondence_draft_preview", draft.result)

        submit = _tool({"ok": False, "actions_applied": 1})
        submit.manual_reply_submit = MESSAGE
        await observe_correspondence(run, submit)
        self.assertEqual(run.correspondence.send_attempts, {MESSAGE})
        self.assertIsNone(run.correspondence.draft)
        self.assertEqual(run.correspondence.sent, {})

        sent = _frame("sent", _label("Thư đã gửi", 65, 373), _label(f"{RECIPIENT} {MESSAGE}", 360, 444))
        await observe_correspondence(run, _tool(sent))
        self.assertEqual(sent["correspondence_sent_readback"][MESSAGE]["to"], RECIPIENT)

    async def test_visible_closed_status_and_save_receipt_update_only_the_target_record(self):
        run = _run(correspondence=True)
        run.correspondence.accepted.add(TICKET)
        detail = _frame(
            "closed", _label(f"Yêu cầu {TICKET}", 140, 149), _label("Trạng thái: Đã đóng", 110, 237)
        )
        await observe_correspondence(run, _tool(detail))
        self.assertEqual(detail["correspondence_closed_readback"], [TICKET])

        run.correspondence.status_codes = {"open": "MP", "closed": "DO"}
        table = _frame(
            "table-save",
            _label("Phiếu yêu cầu", 96, 190),
            _label("BA lưu 1 thay di", 105, 228),
            _label("TK-32", 58, 393),
            _label("no", 1196, 393),
            _label("TK-33", 58, 424),
            _label("MP v", 1211, 425),
        )
        tool = _tool(table)
        tool.planned_ticket_row_save = "TK-32"
        await observe_correspondence(run, tool)
        self.assertEqual(run.correspondence.closed, {TICKET, "TK-32"})
        self.assertEqual(table["correspondence_closed_readback"], ["TK-32"])

    async def test_verified_report_updates_reply_plan_until_sending_begins(self):
        run = _run(correspondence=True)
        run.correspondence.inbox[CUSTOMER] = {"record": MESSAGE}
        tool = _tool({"ok": True}, name="build_json")
        tool.published_correspondence_plan = CorrespondenceReplyPlan(
            {MESSAGE: [RECIPIENT, "Hồ sơ", MESSAGE, "Đã kiểm"]}, frozenset({TICKET}), {CUSTOMER: MESSAGE}
        )

        await observe_correspondence(run, tool)

        self.assertEqual(run.correspondence.accepted, {TICKET})
        self.assertEqual(tool.result["correspondence_planned_replies"], [MESSAGE])
        self.assertEqual(tool.result["correspondence_accepted_tickets"], [TICKET])
        run.correspondence.send_attempts.add(MESSAGE)
        tool.result = {"ok": True}
        tool.published_correspondence_plan = CorrespondenceReplyPlan({}, frozenset(), {})
        await observe_correspondence(run, tool)
        self.assertEqual(run.correspondence.accepted, {TICKET})


class CreditObservationTests(IsolatedAsyncioTestCase):
    async def test_credit_navigation_keeps_order_origin_through_profile_and_reference_read(self):
        run = _run(credit=True, remaining=90)
        run.instruction = f'Xử lý đơn "{PENDING}".'
        run.credit.pending_orders[ORDER] = {"id": ORDER, "ordered_at": "2026-08-15T09:12"}
        first = _frame("home", link_labels=[_label(PENDING, 130, 150), _label(ORDER, 125, 300)])
        queue = _frame(
            "queue",
            _label("Số đơn", 125, 268),
            _label("15/08/2026 09:12", 450, 300),
            _label("3.140.000 đ", 650, 300),
            _label(PENDING, 900, 300),
            link_labels=[_label(ORDER, 125, 300)],
        )
        customer = _label(f"Khách hàng: Công ty A ({CUSTOMER})", 360, 200)
        order = _frame(
            "order",
            _label(f"Đơn bán chịu {ORDER}", 275, 143),
            customer,
            _label(f"Tình trạng: {PENDING}", 320, 245),
            link_labels=[customer],
        )
        profile = _frame(
            "profile",
            _label(f"Khách hàng {CUSTOMER}", 330, 160),
            _label("Hạn mức công nợ: 10.000.000 đ", 400, 220),
            link_labels=[_label("Hóa đơn của khách · Khoản thu của khách", 440, 260)],
            taskbar_top=685,
        )
        references = _frame(
            "references",
            _label(f"Khách hàng {CUSTOMER}", 330, 160),
            _label("Hạn mức công nợ: 12.000.000 đ", 400, 220),
            checkpoints=[{"target_label": "Hóa đơn"}, {"target_label": "Khoản thu"}],
        )
        returned = {**order, "path": "/tmp/returned.png", "frame_sha256": "returned"}
        run.run_tool.side_effect = [({}, view) for view in (queue, order, profile, references, returned)]
        tool = _tool(first)

        await observe_credit_workflow(run, tool)

        self.assertIs(tool.result, returned)
        self.assertEqual(run.run_tool.await_count, 5)
        self.assertEqual(run.credit.sources_read, {CUSTOMER})
        self.assertEqual(run.credit.profile_limits, {CUSTOMER: 12_000_000})
        evidence = returned["customer_reference_read"]
        self.assertEqual(evidence["profile_open"]["order_path"], order["path"])
        self.assertEqual(evidence["pending_order_open"]["queue_path"], queue["path"])
        self.assertEqual(evidence["returned_to_order"], {"arguments": {}, "record": ORDER, "matches": True})
        self.assertEqual(evidence["initial_base_limit"], 10_000_000)
        self.assertEqual(returned["checkpoints"][0]["target_label"], f"{CUSTOMER} · Hóa đơn")
        read, back = run.run_tool.await_args_list[-2:]
        self.assertEqual(json.loads(back.args[1].arguments), {"actions": [{"type": "back"}]})
        self.assertEqual(read.kwargs, back.kwargs)
        self.assertTrue(back.kwargs["remote_desktop"]["reference_tables"])

    async def test_policy_continuation_keeps_initial_page_and_uses_current_connection(self):
        run = _run(credit=True)
        initial = _frame("policy", document_label="Quy chế", document_text="Trang đầu")
        continuation = _frame("later", document_label="Quy chế", document_text="Trang sau")
        tool = _tool(initial)
        run.run_tool.return_value = {"checked": True}, continuation

        await observe_credit_workflow(run, tool)
        await observe_credit_workflow(run, tool)

        run.run_tool.assert_awaited_once()
        self.assertIs(tool.result, continuation)
        self.assertEqual(continuation["checkpoints"], [initial])
        self.assertEqual(continuation["document_continuation"]["source"], initial["path"])
        self.assertEqual(run.run_tool.await_args.kwargs["remote_desktop"], tool.screen_connection)


class QuotationObservationTests(IsolatedAsyncioTestCase):
    async def test_saved_report_sends_once_then_checks_the_visible_receipt(self):
        run = _run(remaining=40)
        quotations = run.quotations
        quotations.evidence = {
            "request": {"record": MESSAGE, "sender": RECIPIENT, "policy": "Mã EXPIRED_QUOTE."},
            "quotes": [{"supplier": "VENDOR-X"}],
        }
        quotations.capture = AsyncMock()
        quotations.draft_text = AsyncMock()
        quotations.current_image = [{"type": "text", "text": "Ảnh sau khi bấm Gửi"}]
        report = {"de_xuat": "VENDOR-X", "tong_gia_tri": 25_000, "bi_loai": {}}
        build = _tool({"ok": True, "stdout": f"Đã ghi {REPORT}: {json.dumps(report)}"}, name="build_json")
        turn = TurnState(index=0)
        turn.images = []
        frame = _frame("after-send")
        with patch(
            "personal_harness.desktop.workflows.quotation_observation.send_quotation_reply",
            return_value=(frame, True, False),
        ) as send:
            await observe_quotation_report(run, turn, build)
            await observe_quotation_report(run, turn, build)
        send.assert_awaited_once()
        self.assertIs(run.desktop.remote_view, frame)
        self.assertTrue(build.result["quotation_reply"]["attempted"])
        self.assertFalse(build.result["quotation_reply"]["verified"])
        self.assertEqual(turn.images, quotations.current_image)

        sent = _frame(
            "sent",
            _label("Thư đã gửi", 65, 373),
            _label(f"{RECIPIENT} {MESSAGE} {quotations.expected_reply[1]}", 360, 444),
        )
        await observe_quotation_report(run, turn, _tool(sent))
        self.assertTrue(quotations.reply_verified)
        self.assertEqual(sent["quotation_reply_readback"]["path"], sent["path"])

    async def test_invalid_report_and_expired_budget_do_not_start_a_reply(self):
        run = _run(remaining=40)
        run.quotations.evidence = {"quotes": [{"supplier": "VENDOR-X"}]}
        bad_report = _tool({"ok": True, "stdout": "unexpected"}, name="build_json")
        turn = TurnState(index=0)

        await observe_quotation_report(run, turn, bad_report)
        self.assertIn("quotation_report_issue", bad_report.result)

        run.time.clock = lambda: 81
        bad_report.result = {"ok": True, "stdout": "unexpected"}
        await observe_quotation_report(run, turn, bad_report)
        self.assertNotIn("quotation_report_issue", bad_report.result)
        self.assertIsNone(run.quotations.expected_reply)
