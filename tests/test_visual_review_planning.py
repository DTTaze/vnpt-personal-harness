import unittest
from types import SimpleNamespace

from personal_harness.agent.model_request import ModelPrompt
from personal_harness.agent.run_state import TurnState
from personal_harness.agent.turns.guidance import install_turn_system_prompt
from personal_harness.agent.turns.planning import select_turn_phase
from personal_harness.documents.runtime_state import DocumentEvidence
from personal_harness.documents.visual_guidance import (
    add_document_reminders,
    apply_visual_review_prompt,
)
from personal_harness.documents.visual_review import plan_visual_review

FIRST = "/app/files/receipt-1.png"
SECOND = "/app/files/receipt-2.png"
OUTPUT = "/app/output/receipts.csv"


def frame_parts(label, image):
    return [
        {"type": "text", "text": label},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
    ]


def visual_run(**document_options):
    document_task = SimpleNamespace(
        **{
            "handwritten": True,
            "handwritten_names": True,
            "review_receipt_names": True,
            "review_receipt_reasons": True,
            "review_signer": False,
            **document_options,
        }
    )
    return SimpleNamespace(
        task=SimpleNamespace(
            document_task=document_task,
            image_transcription=True,
            planned_keys=("receipt",),
            web_task=SimpleNamespace(delivery_receipts=False, record_batch=False),
        ),
        documents=DocumentEvidence(),
        outputs=SimpleNamespace(expected_outputs=[OUTPUT], json_outputs=()),
        sources=SimpleNamespace(single_pdf=False),
        gateway=SimpleNamespace(consecutive_gateway_errors=0, truncation_streak=0),
        history=SimpleNamespace(system_prompt="Hướng dẫn chung."),
        agent=SimpleNamespace(max_turns=16),
        instruction="Đọc đúng họ tên và lý do trên các phiếu.",
    )


def visual_turn(seconds, *, verified=True):
    turn = TurnState(1)
    turn.seconds_left = seconds
    turn.verified_outputs = verified
    turn.remaining = 4
    turn.write_due = False
    turn.plan_now = False
    turn.build_now = False
    turn.web_record_build_due = turn.planned_web_build = turn.web_state_update = False
    turn.review_now = False
    turn.app_state_pending = False
    turn.reminders = []
    return turn


def prepare_visual_request(run, turn):
    prompt = ModelPrompt(
        [{"role": "system", "content": "Hướng dẫn trước đó."}], [{"function": {"name": "view_image"}}], 0
    )
    plan_visual_review(run, turn)
    turn.phase = select_turn_phase(turn)
    add_document_reminders(run, turn)
    install_turn_system_prompt(run, turn, prompt)
    apply_visual_review_prompt(run, turn, prompt)
    return prompt


class VisualReviewPlanningTests(unittest.TestCase):
    def test_web_output_ready_to_write_takes_priority_over_optional_transcription(self):
        for uses_receipts in (False, True):
            with self.subTest(uses_receipts=uses_receipts):
                run = visual_run(enabled=False, handwritten=False)
                run.task.web_task.delivery_receipts = uses_receipts
                run.documents.image_observed = True
                turn = visual_turn(200, verified=False)
                turn.web_record_build_due = True

                plan_visual_review(run, turn)

                self.assertEqual(turn.transcribe_now, uses_receipts)

    def test_crop_selection_uses_unreviewed_pages_and_final_review_uses_named_crop(self):
        run = visual_run()
        documents = run.documents
        name_crop = (FIRST, 1, (6, 18, 165, 28))
        documents.document_review_frames = {
            (FIRST, 1, ()): frame_parts("Toàn phiếu 1", "F1"),
            (SECOND, 1, ()): frame_parts("Toàn phiếu 2", "F2"),
            name_crop: frame_parts("Tên trên phiếu 1", "C1"),
        }
        documents.document_name_crops = {(FIRST, 1): name_crop}

        crop_turn = visual_turn(161)
        crop_turn_prompt = prepare_visual_request(run, crop_turn)
        self.assertEqual(crop_turn.crop_candidates, [(SECOND, 1, ())])
        self.assertIn("enhance=true", crop_turn_prompt.messages[0]["content"])
        self.assertEqual(
            crop_turn_prompt.messages[1]["content"][1:], documents.document_review_frames[(SECOND, 1, ())]
        )
        self.assertEqual(crop_turn_prompt.image_limit, 1)

        review_turn = visual_turn(160)
        review_turn_prompt = prepare_visual_request(run, review_turn)
        self.assertEqual(review_turn.crop_candidates, [])
        labels = [
            part["text"] for part in review_turn_prompt.messages[1]["content"] if part["type"] == "text"
        ]
        self.assertEqual(labels, ["Tên trên phiếu 1", "Toàn phiếu 2"])
        self.assertEqual(review_turn.review_image_paths, (FIRST, SECOND))
        self.assertEqual(review_turn.phase, "review")

    def test_payer_resolution_precedes_reason_review_and_uses_unenhanced_crop(self):
        run = visual_run()
        documents = run.documents
        documents.document_review_used = True
        documents.disputed_payers = {FIRST: {"source": "Nguyễn An", "output": "Nguyễn Ân"}}
        documents.receipt_source_numbers = {SECOND: "RECEIPT-02"}
        documents.document_review_frames = {(FIRST, None, ()): frame_parts("Toàn phiếu", "F1")}
        documents.receipt_refined_crops = {FIRST: frame_parts("Nét mực gốc", "R1")}

        refinement = visual_turn(81)
        refinement_prompt = prepare_visual_request(run, refinement)
        self.assertEqual(refinement.refine_payers, (FIRST,))
        self.assertFalse(refinement.refine_reasons)
        self.assertIn("enhance=false và adaptive=false", refinement_prompt.messages[0]["content"])

        resolution = visual_turn(80)
        resolution_prompt = prepare_visual_request(run, resolution)
        self.assertTrue(resolution.resolve_payers)
        self.assertFalse(resolution.read_reasons)
        self.assertEqual(resolution.review_image_paths, (FIRST,))
        self.assertEqual(resolution_prompt.image_limit, 2)
        self.assertEqual(
            resolution_prompt.messages[1]["content"][-2:], documents.receipt_refined_crops[FIRST]
        )

    def test_reason_readback_uses_the_crop_only_after_document_review(self):
        run = visual_run()
        documents = run.documents
        documents.receipt_source_numbers = {FIRST: "RECEIPT-01"}
        documents.document_review_frames = {(FIRST, None, ()): frame_parts("Toàn phiếu", "F1")}
        documents.receipt_reason_crops = {FIRST: frame_parts("Dòng lý do", "R1")}
        pending = visual_turn(80)
        prepare_visual_request(run, pending)
        self.assertFalse(pending.read_reasons)

        documents.document_review_used = True
        documents.receipt_reason_crop_attempted.add(FIRST)
        reviewed = visual_turn(80)
        reviewed_prompt = prepare_visual_request(run, reviewed)
        self.assertTrue(reviewed.read_reasons)
        self.assertEqual(reviewed_prompt.messages[1]["content"], documents.receipt_reason_crops[FIRST])
        self.assertEqual(reviewed.review_image_paths, (FIRST,))
