from types import SimpleNamespace
from unittest import TestCase

from harbor.models.agent.context import AgentContext

from personal_harness.agent.gateway.routing import (
    FLASH_MODEL,
    PRO_MODEL,
    SWIFT_MODEL,
    VNPT_MODELS,
    select_models,
)
from personal_harness.agent.model_request import ModelPrompt
from personal_harness.agent.run_state import RunState, TurnState
from personal_harness.agent.turns.context import prepare_model_context
from personal_harness.agent.turns.guidance import add_workflow_evidence


def model_options(*, initial=None, specialist=None, fallback=True):
    return SimpleNamespace(
        initial_model=initial, specialist_model=specialist, allow_model_fallback=fallback, enable_thinking=True
    )


def desktop_turn(index):
    turn = TurnState(index)
    turn.phase = "work"
    for flag in (
        "local_build", "mail_plan_due", "repair_mail_plan", "planned_web_build", "web_state_update",
        "reconciliation_repair", "reconciliation_rules_due", "stock_draft_due", "transcribe_now",
        "document_visual_review", "write_due", "build_now",
    ):
        setattr(turn, flag, False)
    return turn


class ModelContextTests(TestCase):
    def test_workflow_evidence_keeps_conversation_and_tool_order(self):
        run = RunState(SimpleNamespace(), "Đọc nguồn", None, AgentContext(metadata={}), None, None)
        run.task.credit_review = False
        run.task.remote_json_workflow = False
        run.task.local_desktop = True
        run.task.image_transcription = run.documents.image_observed = True
        run.quotations.evidence = {"supplier": "BÁO_GIÁ"}
        run.correspondence.frames = {code: {"code": code} for code in range(9)}
        run.correspondence.tickets = {"T-1": {"record": "T-1"}}
        run.credit.pending_orders = {"O-2": {"record": "O-2"}}
        run.credit.order_readbacks = {"O-2": "Đã lưu"}
        run.desktop.progress = {"P-3": {"observed": "Đã đọc"}}
        run.history.available_tools = [{"function": {"name": "shell"}}]
        history = [{"role": role, "content": role} for role in ("system", "user", "assistant")]
        prompt = ModelPrompt(history.copy(), [], 0)
        turn = desktop_turn(4)
        turn.web_state_update = True
        turn.stock_adjustments_without_ack = []
        turn.reminders = []

        add_workflow_evidence(run, turn, prompt)

        self.assertEqual(prompt.messages[:2] + prompt.messages[-1:], history)
        evidence = [message["content"] for message in prompt.messages[2:-1]]
        self.assertEqual(len(evidence), 5)
        for content, marker in zip(evidence, ('P-3', '"saved_status": "Đã lưu"', 'T-1', '"code": 8', 'BÁO_GIÁ')):
            self.assertIn(marker, content)
        self.assertNotIn('"code": 0', evidence[3])
        self.assertEqual([tool["function"]["name"] for tool in prompt.tools],
                         ["shell", "update_web_state", "record_image_text"])
        self.assertEqual([tool["function"]["name"] for tool in run.history.available_tools], ["shell"])

    def test_recovery_uses_remaining_gateway_models_and_preserves_order_if_all_were_tried(self):
        choices = select_models(
            FLASH_MODEL, VNPT_MODELS, model_options(), desktop=False, local_desktop=False, app_write=True
        )
        work = choices.route(phase="work", recent_image=False)
        self.assertEqual((work.model, work.reason, work.order), (
            SWIFT_MODEL, "web_service_workflow", (SWIFT_MODEL, FLASH_MODEL, PRO_MODEL),
        ))

        first_retry = choices.route(phase="work", recent_image=False, timed_out_models={SWIFT_MODEL})
        self.assertEqual((first_retry.model, first_retry.reason, first_retry.order), (
            PRO_MODEL, "gateway_timeout_fallback", (PRO_MODEL, FLASH_MODEL),
        ))

        all_tried = choices.route(phase="work", recent_image=False, timed_out_models=VNPT_MODELS)
        self.assertEqual((all_tried.model, all_tried.reason, all_tried.order), (
            SWIFT_MODEL, "web_service_workflow", (SWIFT_MODEL, PRO_MODEL, FLASH_MODEL),
        ))

    def test_specialist_is_selected_for_visual_work_with_fallback_disabled(self):
        choices = select_models(
            SWIFT_MODEL, {FLASH_MODEL, SWIFT_MODEL}, model_options(initial=SWIFT_MODEL, specialist=FLASH_MODEL, fallback=False),
            desktop=True, local_desktop=True, app_write=False,
        )
        route = choices.route(phase="write", recent_image=True, timed_out_models={FLASH_MODEL})

        self.assertEqual((route.model, route.reason, route.order), (
            FLASH_MODEL, "specialist_for_observed_image", (FLASH_MODEL,),
        ))

    def test_model_configuration_rejects_initial_and_specialist_models_outside_the_allowlist(self):
        for options, field in (
            (model_options(initial=SWIFT_MODEL), "initial_model"),
            (model_options(specialist=PRO_MODEL), "specialist_model"),
        ):
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, field):
                select_models(
                    FLASH_MODEL, {FLASH_MODEL}, options, desktop=False, local_desktop=False, app_write=False
                )

    def test_remote_timeout_shrinks_history_images_while_preserving_checkpoint_text(self):
        options = model_options(specialist=PRO_MODEL)
        run = RunState(SimpleNamespace(options=options), "Đọc chính sách", None, AgentContext(metadata={}), None, None)
        run.task.remote_desktop = {"origin": "https://desktop.example.invalid/"}
        run.task.remote_json_workflow = True
        run.task.customer_correspondence = False
        run.task.document_task = SimpleNamespace(enabled=False, handwritten=False)
        run.task.workbook = SimpleNamespace(reads=[])
        run.task.web_task = SimpleNamespace(enabled=False)
        run.sources.initial_picture = True
        run.documents.last_image_turn = 2
        run.history.messages = [
            {"role": "system", "content": "Hướng dẫn"},
            {"role": "user", "content": "Đọc chính sách"},
            {"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"fixture-{index}"}} for index in range(4)
            ]},
        ]
        run.desktop.checkpoints["policy"] = {"path": "/tmp/policy.png", "text": "Quy chế đã đọc"}
        run.gateway.model_configuration = select_models(
            SWIFT_MODEL, VNPT_MODELS, options, desktop=True, local_desktop=False, app_write=False
        )
        run.gateway.recovering_timeout = True
        run.gateway.timed_out_models = {PRO_MODEL}

        for failures, images in ((1, 2), (2, 0)):
            with self.subTest(failures=failures):
                run.gateway.consecutive_gateway_errors = failures
                turn = desktop_turn(3)

                context = prepare_model_context(run, turn)

                self.assertEqual(context.route.model, SWIFT_MODEL)
                self.assertEqual(context.route.reason, "gateway_timeout_fallback")
                self.assertFalse(context.thinking_allowed)
                self.assertEqual(context.prompt.image_limit, images)
                self.assertIn("/tmp/policy.png", context.prompt.messages[2]["content"])
                sent = [part for message in context.prompt.messages if isinstance(message["content"], list)
                        for part in message["content"] if part["type"] == "image_url"]
                self.assertEqual(len(sent), images)
        self.assertEqual(len(run.history.messages[2]["content"]), 4)
