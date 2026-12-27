import unittest
from pathlib import Path

from personal_harness.log_events import LOG_PROGRAM, log_command


class LogTests(unittest.TestCase):
    def setUp(self):
        self.scope = {"Path": Path}
        exec(LOG_PROGRAM, self.scope)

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
