from types import SimpleNamespace
from unittest import TestCase

from personal_harness.agent.run_state import RunState, TurnState
from personal_harness.agent.turns.tool_selection import select_turn_tools
from personal_harness.documents.visual_guidance import apply_visual_review_prompt
from personal_harness.spreadsheets.review import (
    EXPANSION_NOTE_FIELDS,
    NumericExpansionReview,
)
from personal_harness.spreadsheets.tool_schemas import output_writer_tool_for
from personal_harness.web.transport.tool_schemas import STOCK_REPORT_TOOL


def named_tool(name, description=""):
    return {"type": "function", "function": {"name": name, "description": description}}


def selection_run():
    run = RunState(None, "Ghi báo cáo", None, None, None, None)
    run.desktop.x11_decision_panel = None
    run.outputs.expected_outputs = ["/app/output/report.json"]
    run.sources.initial_picture = False
    run.task.remote_desktop = None
    run.task.remote_json_workflow = False
    run.task.screen_decisions = False
    run.task.tree_workflow = False
    run.task.x11_reason_codes = set()
    run.task.x11_ui_report = False
    run.task.document_task = SimpleNamespace(enabled=False, review_receipt_names=False)
    run.task.web_task = SimpleNamespace(enabled=False, stock_count=False)
    run.task.workbook = SimpleNamespace(monthly_maxima=False, plan=None, reads=[])
    return run


def selection_turn(*tool_names, index=1, **plan):
    turn = TurnState(index)
    turn.request_tools = [named_tool(name) for name in tool_names]
    turn.request_messages = [{"role": "system", "content": "Hướng dẫn"}]
    turn.credit_queue_departure = None
    turn.crop_candidates = []
    turn.phase = "work"
    turn.remaining = 5
    turn.seconds_left = 180
    turn.report_images = []
    turn.structured_correspondence_tool = None
    flags = (
        "build_now",
        "correspondence_report_due",
        "document_visual_review",
        "execution_request",
        "mail_plan_due",
        "plan_now",
        "planned_web_build",
        "quotation_report_due",
        "read_reasons",
        "reconciliation_repair",
        "reconciliation_rules_due",
        "recovering_response",
        "refine_payers",
        "refine_reasons",
        "repair_mail_plan",
        "resolve_payers",
        "review_now",
        "reviewing_expansion",
        "service_report_due",
        "stock_draft_due",
        "structured_stock_due",
        "thinking_allowed",
        "transcribe_now",
        "unread_handwritten",
        "verified_outputs",
        "web_json_due",
        "web_record_build_due",
        "web_state_update",
        "web_write_review",
        "write_due",
    )
    for flag in flags:
        setattr(turn, flag, False)
    for field, value in plan.items():
        setattr(turn, field, value)
    return turn


class ToolSelectionTests(TestCase):
    def test_expansion_review_precedes_tree_review_and_web_output(self):
        run = selection_run()
        run.tree.protected_plan = {"ready": True}
        run.outputs.expansion_review = NumericExpansionReview({}, ("Ghi chú gốc",))
        turn = selection_turn("build_json", reviewing_expansion=True, build_now=True)

        select_turn_tools(run, turn)

        self.assertEqual(turn.required_tool, "write_outputs")
        parameters = turn.request_tools[0]["function"]["parameters"]
        review = parameters["properties"]["numeric_expansion"]
        self.assertEqual(review["required"], list(EXPANSION_NOTE_FIELDS))
        self.assertIn("Ghi chú gốc", turn.request_messages[1]["content"])
        self.assertEqual(turn.request_timeout, 30)
        self.assertEqual(turn.completion_options["timeout"], 30)

    def test_protected_tree_review_keeps_the_initial_tool_scope(self):
        run = selection_run()
        run.tree.protected_plan = {"ready": True}
        turn = selection_turn("run_shell", write_due=True, crop_candidates=[{"path": "/tmp/crop.png"}])

        select_turn_tools(run, turn)

        self.assertEqual(turn.request_tools, [named_tool("run_shell")])
        self.assertNotIn("tool_choice", turn.completion_options)
        self.assertEqual(run.documents.document_crop_rounds, 0)

    def test_credit_queue_navigation_precedes_the_two_calculation_attempts(self):
        run = selection_run()
        run.credit.calculation_for = "C-5"
        departing = selection_turn("view_remote_screen", credit_queue_departure=("saved", "C-4"))

        select_turn_tools(run, departing)

        self.assertEqual(departing.required_tool, "view_remote_screen")
        self.assertEqual(run.credit.calculation_attempts, 0)
        for remaining, next_record in ((4, "C-5"), (3, None)):
            with self.subTest(remaining=remaining):
                turn = selection_turn("view_remote_screen", remaining=remaining)
                select_turn_tools(run, turn)
                self.assertEqual(turn.credit_request_for, "C-5")
                self.assertEqual(turn.completion_options["tool_choice"], "required")
                self.assertEqual(run.credit.calculation_for, next_record)
        self.assertEqual(run.credit.calculation_attempts, 0)

    def test_visual_crop_precedes_stock_report_and_stock_uses_its_own_schema(self):
        run = selection_run()
        run.quotations.structured_quotation_tool = named_tool("build_json", "quotation")
        turn = selection_turn(
            "run_shell",
            "build_json",
            "view_image",
            crop_candidates=[{"path": "/tmp/crop.png"}],
            structured_correspondence_tool=named_tool("build_json", "correspondence"),
            structured_stock_due=True,
        )

        select_turn_tools(run, turn)

        self.assertEqual(turn.request_tools, [named_tool("view_image")])
        self.assertEqual(turn.required_tool, "view_image")
        self.assertEqual(run.stock.report_attempts, 0)
        self.assertEqual(run.documents.document_crop_rounds, 1)

        turn = selection_turn(
            "run_shell",
            "build_json",
            structured_correspondence_tool=named_tool("build_json", "correspondence"),
            structured_stock_due=True,
        )
        select_turn_tools(run, turn)

        self.assertEqual(turn.request_tools, [named_tool("run_shell"), STOCK_REPORT_TOOL])
        self.assertEqual(turn.required_tool, "build_json")
        self.assertEqual(run.stock.report_attempts, 1)

    def test_missing_required_tool_falls_back_to_available_tools(self):
        run = selection_run()
        for names, options in (
            ((), {"timeout": 60}),
            (("run_shell",), {"timeout": 60, "tool_choice": "required"}),
        ):
            with self.subTest(tools=names):
                turn = selection_turn(*names, plan_now=True)

                select_turn_tools(run, turn)

                self.assertIsNone(turn.required_tool)
                self.assertEqual(turn.completion_options, options)

    def test_required_choice_is_omitted_when_no_tools_can_be_sent(self):
        run = selection_run()
        turn = selection_turn(web_write_review=True)

        select_turn_tools(run, turn)

        self.assertIsNone(turn.required_tool)
        self.assertNotIn("tool_choice", turn.completion_options)

    def test_service_report_keeps_the_existing_scoped_output_writer(self):
        run = selection_run()
        run.task.web_task = SimpleNamespace(enabled=True, stock_count=False)
        writer = output_writer_tool_for(run.outputs.expected_outputs, workbook_edits=True)
        turn = selection_turn("build_json", service_report_due=True)
        tools = [*turn.request_tools, writer]
        turn.request_tools = tools

        select_turn_tools(run, turn)

        self.assertEqual(turn.request_tools, tools)
        self.assertIs(turn.request_tools[-1], writer)
        self.assertEqual(turn.completion_options["tool_choice"], "required")

    def test_missing_visual_crop_tool_preserves_other_available_tools_and_review_attempts(self):
        run = selection_run()
        turn = selection_turn("build_json", crop_candidates=[{"path": "/tmp/frame.png"}], build_now=True)
        messages = turn.request_messages[:]

        apply_visual_review_prompt(run, turn)
        select_turn_tools(run, turn)

        self.assertEqual(turn.request_tools, [named_tool("build_json")])
        self.assertEqual(turn.required_tool, "build_json")
        self.assertEqual(run.documents.document_crop_rounds, 0)
        self.assertEqual(turn.request_messages, messages)

    def test_stock_write_precedes_service_report_which_precedes_generic_state_update(self):
        for stock_count in (True, False):
            with self.subTest(stock_count=stock_count):
                run = selection_run()
                run.task.web_task = SimpleNamespace(enabled=True, stock_count=stock_count)
                turn = selection_turn("update_web_state", service_report_due=True, web_state_update=True)

                select_turn_tools(run, turn)

                if stock_count:
                    self.assertEqual(turn.required_tool, "update_web_state")
                else:
                    self.assertEqual(turn.completion_options["tool_choice"], "required")
                    self.assertEqual(turn.request_tools[-1]["function"]["name"], "write_outputs")

    def test_late_service_report_respects_the_request_reserve(self):
        run = selection_run()
        run.gateway.recovering_timeout = True
        for seconds_left, timeout in ((76, 40), (75, 22), (16, 1), (15, 1)):
            with self.subTest(seconds_left=seconds_left):
                turn = selection_turn(service_report_due=True, seconds_left=seconds_left)

                select_turn_tools(run, turn)

                self.assertEqual(turn.completion_options["timeout"], timeout)

    def test_x11_batch_requires_two_pending_observations_and_one_known_reason(self):
        run = selection_run()
        run.task.x11_reason_codes = {"OUT_OF_POLICY"}
        run.desktop.x11_decision_panel = True
        run.desktop.progress = {
            "P-1": {"observed": True, "to_do": "OUT_OF_POLICY"},
            "P-2": {"observed": True, "to_do": "approve"},
        }
        for read_back, expected in ((False, "apply_screen_decisions"), (True, "build_json")):
            with self.subTest(read_back=read_back):
                if read_back:
                    run.desktop.progress["P-2"]["read_back"] = True
                turn = selection_turn("apply_screen_decisions", "build_json", build_now=True)

                select_turn_tools(run, turn)

                self.assertEqual(turn.required_tool, expected)

    def test_desktop_followups_skip_actions_already_attempted_on_the_same_frame(self):
        run = selection_run()
        frame_hash = "compose-frame-1"
        run.desktop.remote_view = {
            "frame_sha256": frame_hash,
            "size": [800, 600],
            "labels": [{"center": [200, 350], "text": "Soạn thư"}],
        }
        record = "P-1"
        run.correspondence.plan = {record: ["mail@example.test", "Hồ sơ", record, "Nội dung"]}
        run.correspondence.accepted = {record}
        run.correspondence.support_label = "Hỗ trợ"

        turn = selection_turn("view_remote_screen")
        select_turn_tools(run, turn)
        self.assertEqual(turn.correspondence_action, (None, {"type": "key", "keys": ["end"]}))
        self.assertEqual(turn.required_tool, "view_remote_screen")

        run.correspondence.compose_reveal.add(frame_hash)
        turn = selection_turn("view_remote_screen")
        select_turn_tools(run, turn)
        self.assertIsNone(turn.correspondence_action)
        self.assertIsNone(turn.required_tool)

        run.correspondence.send_attempts.add(record)
        turn = selection_turn("view_remote_screen")
        select_turn_tools(run, turn)
        self.assertEqual(turn.close_action[1][0]["text"], "Hỗ trợ")
        self.assertEqual(turn.required_tool, "view_remote_screen")

        run.correspondence.close_visited.add((frame_hash, None))
        turn = selection_turn("view_remote_screen")
        select_turn_tools(run, turn)
        self.assertIsNone(turn.close_action)
        self.assertIsNone(turn.required_tool)
