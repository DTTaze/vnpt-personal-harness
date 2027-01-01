import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from personal_harness.operations.log_events import (
    LOG_PROGRAM,
    log_command,
    log_tool,
)
from personal_harness.operations.log_plan import LogPlanError, validate_log_plan
from personal_harness.operations.log_policy import LogPolicyEvidence
from personal_harness.operations.log_programs import LOG_REPORT_PROGRAM
from personal_harness.operations.tree.index_program.runner import INDEX_PROGRAM
from personal_harness.tools.reader_program.runner import READER_PROGRAM


class LogTests(unittest.TestCase):
    def test_single_explicit_level_excludes_examples_and_ambiguous_rules(self):
        policy = "Chỉ đếm bản ghi có mức độ chính là WARN (không tính INFO)."
        self.assertEqual(LogPolicyEvidence.from_documents([policy]).level, "WARN")
        self.assertIsNone(
            LogPolicyEvidence.from_documents(["Chỉ tính bản ghi có mức ERROR hoặc WARN."]).level
        )
        self.assertIsNone(LogPolicyEvidence.from_documents([policy, "Chỉ tính bản ghi có mức INFO."]).level)
        schema = log_tool([], "WARN")["function"]["parameters"]["properties"]["levels"]
        self.assertEqual(schema["items"]["enum"], ["WARN"])

    def test_explicit_amendments_preserve_unrelated_hours(self):
        text = (
            "Hủy bảo trì dịch vụ mail: Toàn bộ khung giờ bảo trì trong lịch\nđối với mail bị hủy.\n"
            "Gia hạn bảo trì dịch vụ jobs: dịch vụ\njobs được gia hạn bảo trì thêm khung giờ 08:00.\n"
            "Hủy bảo trì dịch vụ queue: Một phần khung giờ bảo trì đối với queue bị hủy."
        )
        plan = {"exempt": {"mail": [7], "jobs": [6], "queue": [3]}}
        policy = LogPolicyEvidence.from_documents([text])
        first = policy.reconcile_plan(plan, []).arguments
        second = policy.reconcile_plan(first, []).arguments
        self.assertEqual(second["exempt"], {"mail": [], "jobs": [6, 8], "queue": [3]})
        self.assertEqual(second, first)
        self.assertEqual(plan["exempt"], {"mail": [7], "jobs": [6], "queue": [3]})

    def setUp(self):
        self.scope = {"Path": Path}
        exec(LOG_PROGRAM, self.scope)  # noqa: S102 - Exercise the bundled container program.

    def test_projection_preserves_requested_keys_and_rejects_collisions(self):
        data = {"renamed.log": {"text": "2024-02-04T00:30:00Z ERROR scheduler [J2] timeout"}}
        self.scope["index_events"](data)
        plan = {
            **report_plan(),
            "date": "2024-02-04",
            "gap_hours": 1,
            "fields": ["", "sum", "", "", ""],
            "extra_fields": {"region": "test"},
        }
        keys = ["sum", "region"]
        log_command("idx", "/app/output/summary.json", plan, keys)
        self.assertEqual(self.scope["aggregate"](data, plan)[0], {"sum": 1, "region": "test"})
        for invalid in ({"sum": 2}, {}, {"unknown": "x"}):
            with self.assertRaises(ValueError):
                log_command("idx", "/app/output/summary.json", {**plan, "extra_fields": invalid}, keys)

    def test_mixed_formats_rollover_alias_handover_and_coverage(self):
        data = {
            "pool/a.log.1.gz": {
                "text": (
                    "2024-01-01T23:30:00Z ERROR old [X1] incident\n"
                    "   Caused by: ERROR ignored\n"
                    "[02/01/2024 02:00:00 +0100] WARN old ERROR within message\n"
                    'ts="02-01-2024 03:30:00" tz=+01:00 level=ERROR svc=old err=X2 msg="test"\n'
                    '{"timestamp":"02/01/2024 04:12:00","tz":"UTC","severity":"ERROR","service":"old","err_code":"X3"}\n'
                    "2024-01-02T07:00:00+01:00 ERROR old [X4] maintenance"
                )
            }
        }
        result = self.scope["index_events"](data)
        self.assertEqual(result, {"services": {"old": 5}, "unparsed": {}})
        plan = {
            **report_plan(),
            "offset": "+01:00",
            "ignore": ["test"],
            "aliases": {"old": "a"},
            "changes": [{"alias": "old", "target": "b", "from_time": "05:00:00"}],
            "exempt": {"b": [7, 8]},
        }
        report, audit = self.scope["aggregate"](data, plan)
        self.assertEqual(report["c"], {"a": 1, "b": 1})
        self.assertEqual(report["d"][1]["y"], "X3")
        self.assertEqual(audit["excluded"], {"ignored": 1, "exempt": 1})
        self.assertEqual(report["e"][-1], {"x": "b", "y": "2024-01-02 09:00", "z": "2024-01-02 23:00"})
        self.assertNotIn(2, audit["hours_without_records"]["a"])
        with self.assertRaises(ValueError):
            log_command("index", "/app/output/../input.json", plan, plan["fields"])

    def test_incomplete_logs_are_flagged(self):
        data = {"a.log": {"text": "2024-01-01T00:00:00Z INFO abc hello\nbad record"}}
        self.assertEqual(self.scope["index_events"](data)["unparsed"], {"a.log": [2]})

    def test_handover_uses_local_clock_times_at_and_after_the_boundary(self):
        data = {
            "service.log.1.gz": {
                "text": (
                    "2024-01-01T16:59:59Z ERROR alias [previous-day] ignored\n"
                    "2024-01-02T01:04:59Z ERROR alias [before] logged\n"
                    "2024-01-02T01:05:00Z ERROR alias [at] logged\n"
                    "2024-01-02T03:00:00Z ERROR alias [later] logged\n"
                    "2024-01-02T17:00:00Z ERROR alias [next-day] ignored"
                )
            },
        }
        self.scope["index_events"](data)
        plan = {
            **report_plan(),
            "offset": "+07:00",
            "aliases": {"alias": "original"},
            "changes": [
                {"alias": "alias", "target": "final", "from_time": "10:00"},
                {"alias": "alias", "target": "morning", "from_time": "8:05:00"},
            ],
        }

        report, _ = self.scope["aggregate"](data, validate_log_plan(plan, list("abcde")))

        self.assertEqual(report["c"], {"original": 1, "morning": 1, "final": 1})
        self.assertEqual([row["y"] for row in report["d"]], ["before", "at", "later"])

    def test_index_recognizes_uppercase_log_suffixes_in_rotated_files(self):
        data = {"service.LOG.1.gz": {"text": "2024-01-02T02:00:00Z ERROR alias [incident] logged"}}

        indexed = self.scope["index_events"](data)

        self.assertEqual(indexed, {"services": {"alias": 1}, "unparsed": {}})
        self.assertEqual(data["service.LOG.1.gz"]["events"][0][2:4], ["alias", "incident"])

    def test_uppercase_rotated_log_is_read_by_the_bundled_tree_indexer(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "service.LOG.1"
            text = "2024-01-02T02:00:00Z ERROR alias [incident] logged"
            path.write_text(text, encoding="utf-8")
            indexing = {"__name__": "reader"}
            exec(READER_PROGRAM + INDEX_PROGRAM, indexing)  # noqa: S102 - Exercise the bundled container program.

            data = {str(path): {"text": indexing["extract"](path)}}
            indexed = indexing["index_events"](data)

        self.assertEqual(indexed["services"], {"alias": 1})

    def test_invalid_hour_rules_and_conflicting_handovers_reject_the_report(self):
        for invalid in (
            {"exempt": {"alias": [-1]}},
            {"exempt": {"alias": [24]}},
            {"exempt": {"alias": [2.5]}},
            {"gap_hours": 0},
            {"changes": [{"alias": "alias", "target": "morning", "from_time": "24:00"}]},
            {
                "changes": [
                    {"alias": "alias", "target": "morning", "from_time": "2:00"},
                    {"alias": "alias", "target": "evening", "from_time": "02:00:00"},
                ]
            },
        ):
            with self.subTest(invalid=invalid), self.assertRaises(LogPlanError):
                log_command("index", "/app/output/summary.json", {**report_plan(), **invalid}, list("abcde"))

    def test_gap_boundaries_and_raw_activity_exclude_different_hours(self):
        data = {
            "service.log": {
                "text": (
                    "2024-01-02T00:00:00Z INFO alias startup\n"
                    "2024-01-02T01:00:00Z ERROR alias [X] ignore me\n"
                    "2024-01-02T23:59:59Z WARN alias shutdown"
                )
            },
        }
        self.scope["index_events"](data)
        plan = {**report_plan(), "exempt": {"alias": [2, 22]}, "ignore": ["ignore me"], "gap_hours": 19}

        report, audit = self.scope["aggregate"](data, plan)

        self.assertEqual(report["e"], [{"x": "alias", "y": "2024-01-02 03:00", "z": "2024-01-02 21:00"}])
        self.assertEqual(audit["hours_without_records"], {"alias": list(range(2, 23))})
        self.assertEqual(audit["excluded"], {"ignored": 1})

    def test_invalid_maintenance_after_amendment_preserves_the_published_report(self):
        with TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            index, report = root / "data.json", root / "report.json"
            data = {"service.log": {"text": "2024-01-02T02:00:00Z ERROR dịch-vụ [incident] Có lỗi"}}
            self.scope["index_events"](data)
            index.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            exec(LOG_REPORT_PROGRAM, self.scope)  # noqa: S102 - Exercise the bundled container program.
            plan = report_plan()
            published = self.scope["save_log_report"](index, report, plan)
            previous = report.read_bytes()

            policy = LogPolicyEvidence(maintenance={"dịch-vụ": [3]})
            amended = policy.reconcile_plan({**plan, "exempt": {"dịch-vụ": [2.5]}}, []).arguments
            with self.assertRaisesRegex(LogPlanError, "exempt"):
                log_command(str(index), "/app/output/summary.json", amended, list("abcde"))

            self.assertEqual(published["saved"]["c"], {"dịch-vụ": 1})
            self.assertEqual(report.read_bytes(), previous)

    def test_reporting_only_the_total_does_not_require_unused_row_keys(self):
        data = {"service.log": {"text": "2024-01-02T02:00:00Z ERROR alias [incident] logged"}}
        self.scope["index_events"](data)
        plan = {
            **report_plan(),
            "fields": ["", "total", "", "", ""],
            "event_fields": [],
            "gap_fields": [],
        }
        validated = validate_log_plan(plan, ["total"])

        report, _ = self.scope["aggregate"](data, validated)

        self.assertEqual(report, {"total": 1})

    def test_failed_final_readback_rolls_back_new_report_and_replacements(self):
        exec(LOG_REPORT_PROGRAM, self.scope)  # noqa: S102 - Exercise the bundled container program.
        for previous in (None, b'{"previous":true}'):
            with self.subTest(previous=previous), TemporaryDirectory() as directory:
                index, report = log_report_fixture(self.scope, directory)
                if previous is not None:
                    report.write_bytes(previous)

                with (
                    patch.object(Path, "read_text", corrupted_log_report(report)),
                    self.assertRaisesRegex(ValueError, "Saved report differs"),
                ):
                    self.scope["save_log_report"](index, report, report_plan())

                if previous is None:
                    self.assertFalse(report.exists())
                else:
                    self.assertEqual(report.read_bytes(), previous)
                self.assertEqual(set(report.parent.iterdir()), {index, report} if previous else {index})

    def test_failed_log_report_rollback_retains_previous_report_for_recovery(self):
        exec(LOG_REPORT_PROGRAM, self.scope)  # noqa: S102 - Exercise the bundled container program.
        with TemporaryDirectory() as directory:
            index, report = log_report_fixture(self.scope, directory)
            previous = b'{"previous":true}'
            report.write_bytes(previous)
            replace = Path.replace

            def refuse_rollback(draft, destination):
                if draft.name == "previous":
                    raise OSError("fixture rollback failed")
                return replace(draft, destination)

            with (
                patch.object(Path, "read_text", corrupted_log_report(report)),
                patch.object(Path, "replace", refuse_rollback),
                self.assertRaises(OSError) as raised,
            ):
                self.scope["save_log_report"](index, report, report_plan())

            (backup,) = report.parent.glob("*/previous")
            self.assertEqual(backup.read_bytes(), previous)
            self.assertIn(str(backup), str(raised.exception))
            self.assertIn("fixture rollback failed", str(raised.exception.__cause__))


def log_report_fixture(scope, directory):
    root = Path(directory).resolve()
    index = root / "data.json"
    data = {"service.log": {"text": "2024-01-02T02:00:00Z ERROR service [incident] data"}}
    scope["index_events"](data)
    index.write_text(json.dumps(data), encoding="utf-8")
    return index, root / "report.json"


def corrupted_log_report(report):
    read_text = Path.read_text

    def read_report(path, *args, **kwargs):
        if path == report:
            return '{"unexpected":true}'
        return read_text(path, *args, **kwargs)

    return read_report


def report_plan():
    return {
        "date": "2024-01-02",
        "offset": "+00:00",
        "aliases": {},
        "changes": [],
        "exempt": {},
        "levels": ["ERROR"],
        "ignore": [],
        "gap_hours": 2,
        "fields": list("abcde"),
        "event_fields": list("xyz"),
        "gap_fields": list("xyz"),
    }
