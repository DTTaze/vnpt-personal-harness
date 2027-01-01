import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from personal_harness.tools.output.programs.json_output import (
    BUILD_JSON,
    UPDATE_WEB_STATE,
)
from personal_harness.tools.output.programs.json_validation import JSON_OUTPUT_CHECK
from personal_harness.tools.output.programs.output_verification import CHECK_OUTPUTS


def _run_program(program, arguments):
    with patch.object(sys, "argv", arguments), patch("builtins.print") as printed:
        exec(program, {})  # noqa: S102 - execute the generated container program
    return printed.call_args_list


def _local_report_program(program, root):
    return program.replace("Path('/app/output')", f"Path({str(root)!r})").replace("dir='/tmp'", f"dir={str(root)!r}")


class JsonArtifactTests(unittest.TestCase):
    def test_json_requirements_distinguish_root_keys_from_catalog_and_record_rules(self):
        namespace = {}
        exec(JSON_OUTPUT_CHECK, namespace)  # noqa: S102 - load validators from the generated program
        check = namespace["output_shape"]
        for requirements in (["total"], {"root_keys": ["total"]}, {}):
            with self.subTest(requirements=requirements):
                self.assertEqual(check({"total": 4}, requirements), {"status": "ok"})
        self.assertEqual(check({"total": 4}, {"root_keys": ["other"]}), {
            "status": "missing_keys", "missing_keys": ["other"],
        })
        records = {"records": {"R-01": {"total": 4}}}
        base = {"container_key": "records", "key_prefix": "R-", "entry_fields": ["total"]}
        for changes, invalid in (
            ({"entry_fields": "total"}, "entry_fields"),
            ({"entry_integers": ["another"]}, "entry_integers"),
            ({"entry_dates": {"total": "yes"}}, "entry_dates"),
            ({"entry_enums": {"total": 4}}, "entry_enums"),
            ({"container_key": "another", "root_keys": ["records"]}, "root_keys"),
            ({"root_lists": ["missing"]}, "root_lists"),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(check(records, {**base, **changes}), {
                    "status": "invalid_requirements", "fields": [invalid],
                })

    def test_output_check_rejects_ambiguous_json_and_continues_checking_the_other_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            payloads = {
                "nan.json": '{"total": NaN}',
                "infinity.json": '{"total": 1e1000}',
                "duplicate.json": '{"total": {"part": 1, "part": 2}}',
                "valid.json": '{"total": 4e2}',
            }
            paths = []
            for name, payload in payloads.items():
                path = root / name
                path.write_text(payload, encoding="utf-8-sig")
                paths.append(str(path))

            requirements = {path: ["total"] for path in paths}
            printed = _run_program(CHECK_OUTPUTS, ["check", json.dumps(requirements), *paths])

            self.assertEqual(json.loads(printed[-1].args[0]), [
                {"path": paths[0], "status": "invalid_json"},
                {"path": paths[1], "status": "invalid_json"},
                {"path": paths[2], "status": "invalid_json"},
                {"path": paths[3], "status": "ok"},
            ])

    def test_malformed_source_reports_unavailable_evidence_for_only_its_report(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            listing = root / "listing.json"
            listing.write_text('{"tables": [], "count": 3}', encoding="utf-8")
            report = root / "report.json"
            report.write_text('{"records": {"R-01": {"total": 4}}}', encoding="utf-8")
            independent = root / "independent.json"
            independent.write_text('{"total": 8}', encoding="utf-8")
            requirements = {str(report): {
                "key_prefix": "R-", "entry_fields": ["total"], "container_key": "records",
                "listing_scope": {"path": str(listing), "table_index": 0},
            }}

            printed = _run_program(CHECK_OUTPUTS, ["check", json.dumps(requirements), str(report), str(independent)])

            self.assertEqual(json.loads(printed[-1].args[0]), [
                {"path": str(report), "status": "check_unavailable", "evidence": "listing_scope"},
                {"path": str(independent), "status": "ok"},
            ])

    def test_paged_listing_cannot_verify_an_empty_report(self):
        with tempfile.TemporaryDirectory() as directory:
            listing = Path(directory) / "listing.json"
            requirements = {
                "key_prefix": "R-", "entry_fields": ["total"], "container_key": "records",
                "listing_scope": {"path": str(listing), "format": "json_items"},
            }
            namespace = {}
            exec(JSON_OUTPUT_CHECK, namespace)  # noqa: S102 - exercise the generated validator
            for total, next_offset, expected in (
                (0, None, {"status": "ok", "entry_count": 0}),
                (1, None, {"status": "check_unavailable", "evidence": "listing_scope"}),
                (0, 2, {"status": "check_unavailable", "evidence": "listing_scope"}),
            ):
                with self.subTest(total=total, next_offset=next_offset):
                    listing.write_text(json.dumps({"items": [], "total": total, "nextOffset": next_offset}))
                    self.assertEqual(namespace["output_shape"]({"records": {}}, requirements), expected)

    def test_ledger_headers_are_checked_even_when_there_are_no_postings(self):
        with tempfile.TemporaryDirectory() as directory:
            ledger = Path(directory) / "ledger.csv"
            requirements = {
                "key_prefix": "R-", "entry_fields": ["refs"], "entry_lists": ["refs"],
                "dated_references": {
                    "path": str(ledger), "delimiter": ",", "field": "refs", "reference_column": "id",
                    "date_column": "date", "cutoff": "2026-07-20",
                },
            }
            namespace = {}
            exec(JSON_OUTPUT_CHECK, namespace)  # noqa: S102 - exercise the generated validator
            for headers, expected in (
                ("id,date\n", {"status": "ok"}),
                ("id,other\n", {"status": "check_unavailable", "evidence": "dated_references"}),
                ("id,id,date\n", {"status": "check_unavailable", "evidence": "dated_references"}),
            ):
                with self.subTest(headers=headers):
                    ledger.write_text(headers, encoding="utf-8")
                    self.assertEqual(namespace["output_shape"]({"R-01": {"refs": []}}, requirements), expected)

    def test_builder_keeps_the_previous_report_when_serialization_duplicates_a_key(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            original = b'{"total": 4}\n'
            output.write_bytes(original)
            program = _local_report_program(BUILD_JSON, root)
            script = 'result = {"total": {1: 4, "1": 5}}'

            with self.assertRaisesRegex(ValueError, "trùng khóa JSON"):
                _run_program(program, ["build", str(output), "", script, "{}", '["total"]'])

            self.assertEqual(output.read_bytes(), original)

    def test_builder_keeps_the_previous_report_when_the_staged_readback_differs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            original = b'{"total": 4}\n'
            output.write_bytes(original)
            program = _local_report_program(BUILD_JSON, root)
            arguments = ["build", str(output), "", 'result = {"total": 7}', "{}", '["total"]']

            with (
                patch.object(Path, "read_bytes", return_value=b'{"total": 6}\n'),
                self.assertRaisesRegex(OSError, "Đọc lại tệp JSON tạm"),
            ):
                _run_program(program, arguments)

            self.assertEqual(output.read_bytes(), original)
            self.assertFalse(any(path.is_dir() for path in root.iterdir()))

    def test_web_update_rejects_ambiguous_saved_report_before_running_script(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            original = b'{"total": 4, "total": 7}\n'
            output.write_bytes(original)
            program = _local_report_program(UPDATE_WEB_STATE, root)

            with self.assertRaisesRegex(ValueError, "trùng khóa JSON"):
                _run_program(program, [
                    "update", str(output), "", 'raise AssertionError("Invalid report reached script")', "{}", '["total"]',
                ])

            self.assertEqual(output.read_bytes(), original)

    def test_web_update_accepts_a_valid_utf8_report_with_a_byte_order_mark(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            output.write_text('{"total": 4}\n', encoding="utf-8-sig")
            original = output.read_bytes()
            program = _local_report_program(UPDATE_WEB_STATE, root)

            printed = _run_program(program, ["update", str(output), "", 'print(report["total"])', "{}", '["total"]'])

            self.assertEqual(printed[-1].args, (4,))
            self.assertEqual(output.read_bytes(), original)

    def test_web_update_compares_readback_to_decisions_before_the_script_runs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            original = b'{"records":{"R-01":{"status":"REJECTED","reason_code":"RULE"}}}\n'
            output.write_bytes(original)
            program = _local_report_program(UPDATE_WEB_STATE, root)
            shape = {
                "container_key": "records", "key_prefix": "R-",
                "entry_fields": ["status", "reason_code"],
                "entry_enums": {"status": ["ACCEPTED", "REJECTED"]},
            }
            normalized_readback = 'report["records"]["R-01"]["reason_code"] = "NORMALIZED"'
            for preparation, count in (("", 1), (normalized_readback, 0)):
                with self.subTest(preparation=preparation):
                    code = f'{preparation}\nverified_records = report["records"]'
                    printed = _run_program(program, ["update", str(output), "", code, "{}", json.dumps(shape)])
                    self.assertEqual(printed[-1].args, (f"HARNESS_VERIFIED_RECORDS={count}",))
                    self.assertEqual(output.read_bytes(), original)
