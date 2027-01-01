import json
from unittest import TestCase

from personal_harness.agent.turns.history import bounded_messages, solving_messages


def tool_turn(name, content, *, call_id="call"):
    return [
        {"role": "assistant", "tool_calls": [{"id": call_id, "function": {"name": name}}]},
        {"role": "tool", "tool_call_id": call_id, "content": content},
    ]


class TurnHistoryTests(TestCase):
    def test_a_single_image_stays_multimodal_and_an_exhausted_image_message_is_removed(self):
        older = {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "old-image"}}]}
        recent = {"role": "user", "content": [{"type": "image_url", "image_url": {"url": "new-image"}}]}
        task = [{"role": "system", "content": "Instructions"}, {"role": "user", "content": "Read images"}]
        messages = [*task, older, recent]

        for remote in (False, True):
            with self.subTest(remote=remote):
                self.assertEqual(bounded_messages(messages, image_limit=1, remote=remote)[0], [*task, recent])
                self.assertEqual(bounded_messages(messages, image_limit=0, remote=remote)[0], task)
        self.assertEqual(messages[2:], [older, recent])

    def test_solving_context_does_not_keep_results_from_a_different_turn_reusing_an_id(self):
        task = [{"role": "system", "content": "Instructions"}, {"role": "user", "content": "Build a report"}]
        rule = tool_turn("record_rules", "Rule")
        exploration = tool_turn("run_shell", "Exploration")
        read = tool_turn("read_document", "Reference")

        selected = solving_messages([*task, *rule, *exploration, *read])

        self.assertEqual(selected, [*task, *rule, *read])

    def test_solving_context_keeps_web_row_batches_and_pdf_evidence(self):
        task = [{"role": "system", "content": "Instructions"}, {"role": "user", "content": "Build a report"}]
        reads = [
            *tool_turn("read_web_rows", '{"batch_index":{"path":"/tmp/rows.json"}}', call_id="rows"),
            *tool_turn("index_pdfs", '{"index_path":"/tmp/pdfs.json"}', call_id="index"),
            *tool_turn("view_pdf_matches", '{"path":"/tmp/review.png"}', call_id="review"),
        ]
        exploration = tool_turn("run_shell", "Speculation", call_id="shell")

        self.assertEqual(solving_messages([*task, *reads, *exploration]), [*task, *reads])

    def test_each_tool_reply_uses_its_own_turn_to_determine_retention_priority(self):
        policy = tool_turn("read_document", "Policy. " * 700)
        shell_turns = [message for _ in range(5) for message in tool_turn("run_shell", "Output. " * 900)]

        compacted, _, size = bounded_messages([*policy, *shell_turns])

        self.assertLessEqual(size, 24_000)
        self.assertEqual(compacted[1], policy[1])

    def test_web_read_fits_a_tight_budget_without_cutting_saved_references(self):
        source = {
            "batch_index": {"path": "/tmp/page-batch.json", "count": 1},
            "pages": [{
                "url": "https://app.example.invalid/",
                "data_path": "/tmp/records.json",
                "attachments": [{"file_path": "/tmp/receipt.pdf", "text": "Receipt preview " * 100}],
            }],
        }
        messages = tool_turn("read_web", json.dumps(source))

        compacted, _, size = bounded_messages(messages, web=True, tool_char_limit=360)

        self.assertLessEqual(size, 360)
        saved = json.loads(compacted[1]["content"])
        self.assertEqual(saved["batch_index"], source["batch_index"])
        self.assertEqual(saved["pages"][0]["data_path"], "/tmp/records.json")
        self.assertEqual(saved["pages"][0]["attachments"][0]["file_path"], "/tmp/receipt.pdf")
        self.assertEqual(compacted[1]["tool_call_id"], messages[1]["tool_call_id"])
        self.assertEqual(json.loads(messages[1]["content"]), source)

        below_reference_size, _, size = bounded_messages(messages, web=True, tool_char_limit=90)
        self.assertEqual(size, len(below_reference_size[1]["content"]))
        self.assertEqual(json.loads(below_reference_size[1]["content"]), saved)

    def test_remote_compaction_keeps_paths_when_some_frames_and_labels_are_malformed(self):
        view = {
            "path": "/tmp/screen.png",
            "checkpoints": [None, {"path": "/tmp/checkpoint.png"}, {}],
            "labels": [None, {"text": "Headers", "center": [1, 100]}, {"text": "Incomplete", "center": [1]}],
            "unused": "preview " * 100,
        }
        followup = [message for index in range(2) for message in tool_turn("read_text", "Rule", call_id=str(index))]

        compacted, _, _ = bounded_messages([*tool_turn("view_remote_screen", json.dumps(view)), *followup], remote=True)

        result = json.loads(compacted[1]["content"])
        self.assertEqual(result["path"], view["path"])
        self.assertEqual(result["checkpoint_paths"], ["/tmp/checkpoint.png"])
        self.assertEqual(result["header"], ["Headers"])
