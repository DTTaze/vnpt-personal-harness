import json
import unittest

from personal_harness.operation_skills import VerifiedPlan, complete_plan, duplicate_field
from personal_harness.version_selection import version_tool


class OperationSkillTests(unittest.TestCase):
    def test_schema_for_duplicate_groups_is_unambiguous(self):
        keys = ("same", "keep")
        self.assertEqual(duplicate_field('Nhóm trùng {"same": [["a","b"]], "keep":[]}', keys), "same")
        self.assertIsNone(duplicate_field('trùng {"same":[["a"]],"keep":[["b"]]}', keys))
        self.assertIsNone(duplicate_field('{"same":[["a"]]}', keys))

    def test_unverified_and_unparsed_plans_remain_editable(self):
        audit = dict(selection=[["date", "source", "dest"]], review_unparsed=[])
        result = dict(ok=True, stdout=json.dumps(audit))
        self.assertTrue(complete_plan("select_versions", {}, result))
        self.assertFalse(complete_plan("select_versions", {}, dict(result, ok=False)))
        self.assertFalse(complete_plan("select_versions", {"partial": True}, result))
        for raw in ("", "{}", json.dumps(dict(audit, review_unparsed=["unknown"]))):
            self.assertFalse(complete_plan("select_versions", {}, dict(result, stdout=raw)))

    def test_revision_requires_changed_parameters_and_cannot_relax_cutoffs(self):
        name = "select_versions"
        original = dict(cutoffs={"group": "2026-01-10"}, omit=[])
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
