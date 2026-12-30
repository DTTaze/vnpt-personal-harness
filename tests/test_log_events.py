import unittest
from pathlib import Path

from personal_harness.log_events import (LOG_PROGRAM, apply_maintenance, apply_transcribed_aliases, explicit_level, log_command,
                                         log_tool, maintenance_updates)


class LogTests(unittest.TestCase):
    def test_alias_reconciliation_uses_labeled_approved_rows_and_preserves_handover(self):
        transcripts = {
            "matrix": (
                "Cột: Tên chuẩn báo cáo | Hiệu lực | Tên phụ trong log\n"
                "| --- | --- | --- |\n"
                "Hàng1: search | ✗ | node-j\n"
                "Hàng2: mail | ✓ (đã xác nhận) | node-j\n"
                "Hàng3: alerts | ☑ | node-q\n"
                "Hàng4: archive | ☒ | old-alias\n"
                "Hàng5: indexer | ✓ hoặc ✗ | ambiguous\n"
                "Hàng6: jobs | chưa thấy ✓ | uncertain\n"
                "Nhóm | Ghi chú | Hiệu lực\n"
                "other | merge | ✓"
            ),
            "alternate": "Tên phụ | Tên chuẩn | Áp dụng\nnode-q | inbox | ☑",
        }
        plan = {
            "aliases": {"node-j": "search", "node-q": "alerts", "old-alias": "archive", "foreign": "jobs"},
            "changes": [{"alias": "node-j", "target": "inbox", "from_time": "09:00:00"}],
        }
        corrections = apply_transcribed_aliases(plan, transcripts)
        self.assertEqual(corrections, {"node-j": {"previous": "search", "approved": "mail"}})
        self.assertEqual(plan["aliases"], {"node-j": "mail", "node-q": "alerts", "old-alias": "archive", "foreign": "jobs"})
        self.assertEqual(plan["changes"], [{"alias": "node-j", "target": "inbox", "from_time": "09:00:00"}])

    def test_single_explicit_level_excludes_examples_and_ambiguous_rules(self):
        policy = "Chỉ đếm bản ghi có mức độ chính là WARN (không tính INFO)."
        self.assertEqual(explicit_level({"rules": policy}), "WARN")
        self.assertIsNone(explicit_level({"rules": "Chỉ tính bản ghi có mức ERROR hoặc WARN."}))
        self.assertIsNone(explicit_level({"a": policy, "b": "Chỉ tính bản ghi có mức INFO."}))
        schema = log_tool([], "WARN")["function"]["parameters"]["properties"]["levels"]
        self.assertEqual(schema["items"]["enum"], ["WARN"])

    def test_explicit_amendments_preserve_unrelated_hours(self):
        text = ("Hủy bảo trì dịch vụ mail: Toàn bộ khung giờ bảo trì trong lịch\nđối với mail bị hủy.\n"
                "Gia hạn bảo trì dịch vụ jobs: dịch vụ\njobs được gia hạn bảo trì thêm khung giờ 08:00.\n"
                "Hủy bảo trì dịch vụ queue: Một phần khung giờ bảo trì đối với queue bị hủy.")
        plan = {"exempt": {"mail": [7], "jobs": [6], "queue": [3]}}
        updates = maintenance_updates({"policy": text})
        apply_maintenance(plan, updates)
        apply_maintenance(plan, updates)
        self.assertEqual(plan["exempt"], {"mail": [], "jobs": [6, 8], "queue": [3]})

    def setUp(self):
        self.scope = {"Path": Path}
        exec(LOG_PROGRAM, self.scope)

    def test_projection_preserves_requested_keys_and_rejects_collisions(self):
        data = {"renamed.log": {"text": "2024-02-04T00:30:00Z ERROR scheduler [J2] timeout"}}
        self.scope["index_events"](data)
        plan = dict(offset="+00:00", date="2024-02-04", levels=["ERROR"], ignore=[],
                    aliases={}, changes=[], exempt={}, gap_hours=1, fields=["", "sum", "", "", ""],
                    event_fields=list("abc"), gap_fields=list("abc"), extra_fields={"region": "test"})
        keys = ["sum", "region"]
        log_command("idx", "/app/output/summary.json", plan, keys)
        self.assertEqual(self.scope["aggregate"](data, plan)[0], {"sum": 1, "region": "test"})
        for invalid in ({"sum": 2}, {}, {"unknown": "x"}):
            with self.assertRaises(ValueError):
                log_command("idx", "/app/output/summary.json", dict(plan, extra_fields=invalid), keys)

    def test_mixed_formats_rollover_alias_handover_and_coverage(self):
        data = {"pool/a.log.1.gz": {"text": '\n'.join([
            '2024-01-01T23:30:00Z ERROR old [X1] incident',
            '   Caused by: ERROR ignored',
            '[02/01/2024 02:00:00 +0100] WARN old ERROR within message',
            'ts="02-01-2024 03:30:00" tz=+01:00 level=ERROR svc=old err=X2 msg="test"',
            '{"timestamp":"02/01/2024 04:12:00","tz":"UTC","severity":"ERROR","service":"old","err_code":"X3"}',
            '2024-01-02T07:00:00+01:00 ERROR old [X4] maintenance',
        ])}}
        result = self.scope["index_events"](data)
        self.assertEqual(result, {"services": {"old": 5}, "unparsed": {}})
        plan = dict(offset="+01:00", date="2024-01-02", levels=["ERROR"], ignore=["test"],
                    aliases={"old": "a"}, changes=[dict(alias="old", target="b", from_time="05:00:00")],
                    exempt={"b": [7, 8]}, gap_hours=2, fields=list("abcde"),
                    event_fields=list("xyz"), gap_fields=list("xyz"))
        report, audit = self.scope["aggregate"](data, plan)
        self.assertEqual(report["c"], {"a": 1, "b": 1})
        self.assertEqual(report["d"][1]["y"], "X3")
        self.assertEqual(audit["excluded"], {"ignored": 1, "exempt": 1})
        self.assertEqual(report["e"][-1], dict(x="b", y="2024-01-02 09:00", z="2024-01-02 23:00"))
        self.assertNotIn(2, audit["hours_without_records"]["a"])
        with self.assertRaises(ValueError):
            log_command("index", "/app/output/../input.json", plan, plan["fields"])

    def test_incomplete_logs_are_flagged(self):
        data = {"a.log": {"text": "2024-01-01T00:00:00Z INFO abc hello\nbad record"}}
        self.assertEqual(self.scope["index_events"](data)["unparsed"], {"a.log": [2]})
