import json
import unittest
from unittest.mock import patch

from personal_harness.operations.skills import (
    SKILLS,
    VerifiedPlan,
    complete_plan,
    duplicate_field,
    tree_intent,
    tree_writer,
)
from personal_harness.operations.tree.version_selection import version_tool


class OperationSkillTests(unittest.TestCase):
    def test_renamed_sources_and_alternate_wording(self):
        for text, expected in [
            ("Gắn nhãn tài liệu trong `/app/latest/` theo quy chế.", "classify_tree"),
            ("Classify files under `/app/archives/`.", "classify_tree"),
            ("Giữ bản gần nhất đã ký theo từng nhóm.", "select_versions"),
            ("Update configuration to the latest release.", None),
        ]:
            self.assertEqual(tree_writer(tree_intent(text), {}, ["dest"]), expected)

    def test_structural_signals_and_ambiguous_inputs(self):
        self.assertEqual(tree_writer(None, {"archive_timeline": {"meta": []}}, ["dest"]), "restore_layers")
        self.assertEqual(tree_writer(None, {"joins": ["lookup"]}, ["dest"]), "choose_copy")
        self.assertIsNone(tree_writer(None, {"joins": ["lookup"]}, ["a", "b"]))
        logs = {"logs": {"services": {"db": 8}, "unparsed": {}}}
        self.assertEqual(tree_writer(None, logs, []), "summarize_logs")
        self.assertIsNone(tree_writer(None, dict(logs, partial=True), []))
        self.assertIsNone(tree_writer(None, {"logs": {"unparsed": {"db.log": [1]}}}, []))

    def test_schema_for_duplicate_groups_is_unambiguous(self):
        keys = ("same", "keep")
        self.assertEqual(duplicate_field('Nhóm trùng {"same": [["a","b"]], "keep":[]}', keys), "same")
        self.assertIsNone(duplicate_field('trùng {"same":[["a"]],"keep":[["b"]]}', keys))
        self.assertIsNone(duplicate_field('{"same":[["a"]]}', keys))

    def test_unverified_and_unparsed_plans_remain_editable(self):
        audit = {"selection": [["date", "source", "dest"]], "review_unparsed": []}
        result = {"ok": True, "stdout": json.dumps(audit)}
        self.assertTrue(complete_plan("select_versions", {}, result))
        self.assertFalse(complete_plan("select_versions", {}, dict(result, ok=False)))
        self.assertFalse(complete_plan("select_versions", {"partial": True}, result))
        for raw in ("", "{}", json.dumps(dict(audit, review_unparsed=["unknown"]))):
            self.assertFalse(complete_plan("select_versions", {}, dict(result, stdout=raw)))

    def test_registering_a_skill_does_not_automatically_verify_its_output(self):
        with patch.dict(SKILLS, new_writer=SKILLS["restore_layers"]):
            self.assertFalse(complete_plan("new_writer", {}, {"ok": True}))
        for writer in ("restore_layers", "summarize_logs"):
            self.assertTrue(complete_plan(writer, {}, {"ok": True}))

    def test_revision_requires_changed_parameters_and_cannot_relax_cutoffs(self):
        name = "select_versions"
        original = {"cutoffs": {"group": "2026-01-10"}, "omit": []}
        state = VerifiedPlan(name, original)
        tool = version_tool("out", ["groups"], "groups")
        updated = state.tools([tool])[0]["function"]["parameters"]
        self.assertIn("revision_evidence", updated["required"])
        self.assertNotIn("revision_evidence", tool["function"]["parameters"]["required"])
        self.assertTrue(state.rejection("run_shell", {}))
        self.assertFalse(state.rejection("view_image", {}))
        self.assertTrue(state.rejection(name, dict(original, omit=["bad"])))
        proposed = dict(original, revision_evidence="Scanned row marked cancelled")
        self.assertTrue(state.rejection(name, proposed))
        self.assertTrue(state.rejection(name, dict(proposed, cutoffs={})))
        self.assertTrue(state.rejection(name, dict(proposed, cutoffs={"group": "2026-01-11"})))
        self.assertFalse(state.rejection(name, dict(proposed, omit=["bad"])))

    def test_version_revision_requires_valid_calendar_dates_for_all_cutoffs(self):
        writer = "select_versions"
        state = VerifiedPlan(writer, {"cutoffs": {"group": "2028-02-29"}, "omit": []})
        revision = {"revision_evidence": "Đã xác minh lại tài liệu", "omit": ["unread.pdf"]}
        for cutoffs in (
            {"group": ""},
            {"group": 0},
            {"group": "2028-02-00"},
            {"group": "2028-02-29", "other": "2027-02-29"},
        ):
            with self.subTest(cutoffs=cutoffs):
                self.assertTrue(state.rejection(writer, dict(revision, cutoffs=cutoffs)))

        for date in ("2028-02-29", "2028-02-28"):
            with self.subTest(date=date):
                self.assertFalse(state.rejection(writer, dict(revision, cutoffs={"group": date})))
