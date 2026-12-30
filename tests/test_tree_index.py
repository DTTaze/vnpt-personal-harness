import tempfile
import gzip
import hashlib
import errno
import os
import json
import io
import tarfile
import time
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import Mock, patch

from personal_harness.tree_index import (
    COPY_PROGRAM, INDEX_PROGRAM, READER_PROGRAM, copy_command, source_roots, temporary_restore_denials,
)
from personal_harness.version_selection import VERSION_PROGRAM, forbidden_statuses
from personal_harness.tree_classification import CLASSIFY_PROGRAM, classification_complete, classification_tool
from personal_harness.tree_classification import incomplete_labels, supplement_labels, validate_direct_labels
from personal_harness.tree_index import proxy_review
from personal_harness.tree_index import (CONFIG_DIFF_PROGRAM, OVERLAP_PROGRAM, absent_optional_config_files,
                                         config_assignment_candidates, config_review, config_root, copy_tool)
from personal_harness.table_marks import MARK_PROGRAM


class TreeIndexTests(unittest.TestCase):
    def test_direct_classification_rejects_incomplete_calls_before_materialization(self):
        plan = dict(root="/data", selected_key="yes", excluded_key="no", path_key="file", labels_key="tags")
        for invalid in ({"root": "/data"}, plan, dict(plan, visual_labels={"row": "A"})):
            with self.assertRaises(ValueError):
                validate_direct_labels(invalid)
        validate_direct_labels(dict(plan, visual_labels={"row": ["A"], "other": []}))

    def test_proxy_warning_requires_both_directives_in_one_file(self):
        self.assertFalse(proxy_review({"one.conf": ["listen"], "two.conf": ["proxy_pass"]}))
        self.assertIn("two.conf", proxy_review({"two.conf": ["listen", "proxy_pass"]}))

    def test_relative_label_recovery_requires_unique_basename_on_both_sides(self):
        scope = {"Path": PurePosixPath, "json": json}
        exec(CLASSIFY_PROGRAM, scope)
        plan = dict(root="src", selected_key="take", excluded_key="skip", path_key="path",
                    labels_key="tags", visual_labels={"wrong/a.png": ["A"]})
        data = {"src/actual/a.png": {}}
        classify = scope["classify_tree"]
        self.assertFalse(classify(plan, data))
        self.assertEqual(plan["files"], [{"source": "src/actual/a.png", "target": "actual/a.png"}])
        self.assertTrue(classify(plan, {**data, "src/other/a.png": {}}))
        self.assertEqual(plan["files"], [])
        for key in ("../a.png", "/other/a.png"):
            plan["visual_labels"] = {key: ["A"]}
            self.assertTrue(classify(plan, data))
            self.assertEqual(plan["files"], [])
        plan["visual_labels"] = {"first/a.png": ["A"], "second/a.png": []}
        self.assertTrue(classify(plan, data))
        self.assertEqual(plan["files"], [])

    def test_classification_uses_only_requested_report_fields_when_schema_is_known(self):
        scope = {"Path": PurePosixPath, "json": json}
        exec(CLASSIFY_PROGRAM, scope)
        keys = ["included", "omitted", "batch"]
        plan = dict(root="input", selected_key="included", excluded_key="omitted",
                    path_key="source", labels_key="tags", visual_labels={"record.png": ["B"]},
                    extra_fields={"batch": "north", "notes": "Review checklist"})
        data = {"input/record.png": {}}
        scope["classify_tree"](plan, data, keys)
        self.assertEqual(plan["report"], {
            "batch": "north", "included": [{"source": "record.png", "tags": ["B"]}], "omitted": [],
        })
        scope["classify_tree"](plan, data)
        self.assertEqual(plan["report"]["notes"], "Review checklist")
        properties = classification_tool("output", keys)["function"]["parameters"]["properties"]
        self.assertEqual(properties["selected_key"]["enum"], keys)
        self.assertEqual(set(properties["extra_fields"]["properties"]), set(keys))
        self.assertFalse(properties["extra_fields"]["additionalProperties"])

    def test_nested_sources_and_variable_report_keys(self):
        self.assertEqual(source_roots("`/app/review/renamed/` `/app/output/ignored/` `/app/n/../`"),
                         ["/app/review/renamed"])
        scope = {"Path": PurePosixPath, "json": json}
        exec(CLASSIFY_PROGRAM, scope)
        plan = dict(root="pool", selected_key="included", excluded_key="", path_key="file",
                    labels_key="tags", visual_labels={"team/photo.png": ["A"]})
        data = {"pool/team/photo.png": {}}
        validate_direct_labels(plan)
        scope["classify_tree"](plan, data)
        self.assertEqual(plan["report"], {"included": [{"file": "team/photo.png", "tags": ["A"]}]})
        plan.update(excluded_key="ignored", extra_fields={"batch": "sample"})
        scope["classify_tree"](plan, data)
        self.assertEqual(set(plan["report"]), {"included", "ignored", "batch"})
        plan["extra_fields"] = {"included": []}
        with self.assertRaises(ValueError):
            scope["classify_tree"](plan, data)

    def test_config_review_covers_repeated_optional_targets_and_extra_json(self):
        docs = {"policy": "Đổi cổng trong api.env và api.json (nếu có). "
                          "Đổi số luồng trong api.env và api . json (nếu có)."}
        note = config_review({"text_files": ["/cfg/api.env"]}, docs)
        self.assertIn("số luồng", note)
        self.assertEqual(absent_optional_config_files({"text_files": ["/cfg/api.env"]}, docs), ["api.json"])
        self.assertEqual(absent_optional_config_files({"text_files": ["/cfg/api.env", "/cfg/api.json"]}, docs), [])
        self.assertEqual(absent_optional_config_files({"text_files": ["/cfg/api.env"], "partial": True}, docs), [])
        scope = {}
        exec(CONFIG_DIFF_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            dest = root / "out"
            dest.mkdir()
            (dest / "api.json").touch()
            self.assertIn("TỆP THỪA", scope["changed_keys"](root, dest, [])["api.json"][0])
            (root / "api.json").touch()
            self.assertFalse(scope["changed_keys"](root, dest, []))

    def test_config_assignment_review_checks_saved_value_and_ignores_unapproved_or_conflicting_rows(self):
        docs = {
            "change-a": (
                "Tệp mục tiêu | Người xác nhận | Nội dung kỹ thuật | Hiệu lực\n"
                "red.env | Lê Anh | Đồng bộ LIMIT=24 trong tệp. | ✓\n"
                "red.env | Lê Anh | Đề xuất LIMIT=9 hoặc RETRIES=2. | ☒\n"
                "blue.env | Lê Anh | Xác nhận LIMIT=3 trong tệp. | ☑\n"
                "ghost.env | Lê Anh | Xác nhận LIMIT=1 trong tệp. | ☑\n"
            ),
            "change-b": "blue.env | Lê Anh | Xác nhận LIMIT=4 trong tệp. | ☑",
        }
        sources = ["/app/config/stack/red.env", "/app/config/blue.env"]
        candidates = config_assignment_candidates(docs, "/app/config", sources)
        self.assertEqual(candidates, [
            {"file": "stack/red.env", "key": "LIMIT", "value": "24", "signer": "Lê Anh", "from": "change-a"},
        ])
        scope = {}
        exec(CONFIG_DIFF_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            dest = Path(directory).resolve()
            (dest / "stack").mkdir()
            path = dest / "stack/red.env"
            path.write_text("LIMIT=12\nOTHER_LIMIT=24\n")
            self.assertEqual(scope["pending_assignments"](str(dest), candidates), candidates)
            path.write_text("export LIMIT = 24 # approved\nOTHER_LIMIT=4\n")
            self.assertEqual(scope["pending_assignments"](str(dest), candidates), [])
            path.write_text("LIMIT=24\nLIMIT=12\n")
            self.assertEqual(scope["pending_assignments"](str(dest), candidates), candidates)

    def test_partial_classification_keeps_previous_decisions(self):
        result = {"ok": True, "stdout": '{"unclassified":["new"],"unmatched_visual_files":[]}'}
        self.assertEqual(incomplete_labels(result), ["new"])
        before = {"root": "/src", "visual_labels": {"scan": ["A"], "blank": []}}
        updated = supplement_labels(before, {"visual_labels": {"new": ["B"]}})
        self.assertEqual(updated["visual_labels"], {"scan": ["A"], "blank": [], "new": ["B"]})
        self.assertNotIn("new", before["visual_labels"])
        with self.assertRaises(ValueError):
            supplement_labels(before, {"root": "/other", "visual_labels": {}})

    def test_direct_label_mode_keeps_lookup_without_script(self):
        params = classification_tool("dest", ["yes", "no"], joins=True, direct=True)["function"]["parameters"]
        self.assertIn("visual_labels", params["required"])
        self.assertIn("lookup", params["required"])
        self.assertNotIn("script", params["properties"])
        self.assertIn("script", classification_tool("dest", [])["function"]["parameters"]["properties"])

    def test_prefix_width_check_respects_short_values(self):
        scope = {}
        exec(CLASSIFY_PROGRAM, scope)
        check = scope["validate_prefixes"]
        with self.assertRaisesRegex(ValueError, "prefix length"):
            check("len(x) == 8 and x[:3] in ('AB', 'CD')")
        check("len(x) == 2 and x[:3] in ('AB', 'CD')")
        check("len(x) == 8 and x[:2] in ('AB', 'CD')")

    def test_cron_review_distinguishes_day_of_month_from_minutes(self):
        scope = {}
        exec(CONFIG_DIFF_PROGRAM, scope)
        summary = scope["cron_summary"]
        self.assertIn("ngày=20", summary("0 6 20 * * run"))
        self.assertEqual(summary("20 6 * * * run"), "6 giờ 20 phút, hằng ngày")
        self.assertFalse(summary("# 20 6 * * * run"))

    def test_config_source_ignores_document_root_and_rejects_ambiguity(self):
        roots = ["/src/docs", "/src/settings"]
        paths = ["/src/settings/main.ini"]
        self.assertEqual(config_root(roots, paths, "/out/copy"), roots[1])
        paths.append("/src/docs/sample.json")
        self.assertEqual(config_root(roots, paths, "/out/settings/"), roots[1])
        self.assertIsNone(config_root(roots, paths, "/out/copy"))
        self.assertIsNone(config_root(roots, ["/src/settings2/main.ini"], "/out/settings"))

    def test_optional_absent_file_scoped_to_specific_rule(self):
        docs = {"rule": "Đồng bộ PORT trong api.env và server . json (nếu có tệp này)."}
        index = {"text_files": ["/cfg/api.env"]}
        self.assertIn("loại server.json", config_review(index, docs))
        index["text_files"].append("/cfg/server.json")
        self.assertNotIn("loại server.json", config_review(index, docs))

    def test_config_diff_reports_only_changed_directives(self):
        scope = {}
        exec(CONFIG_DIFF_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            dest = root / "out"
            dest.mkdir()
            source = root / "server.conf"
            source.write_text("listen 80;\nupstream private;\nlisten 81;\n")
            (dest / source.name).write_text("listen 90;\nupstream private;\nlisten 81;\n")
            paths = [str(source), str(root / "missing.ini")]
            self.assertEqual(scope["changed_keys"](root, dest, paths),
                             {"server.conf": ["listen"], "missing.ini": ["<thiếu>"]})
            (root / "backup.jobs").write_text("TZ=UTC\n0 5 * * * backup\n")
            (dest / "backup.jobs").write_text("30 5 * * * backup\n")
            diff = scope["changed_keys"](root, dest, [str(root / "backup.jobs")])
            self.assertIn("MẤT KHÓA TZ", diff["backup.jobs"])

    def test_exemption_preserves_letter_prefix(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {"docs/list_exempt.txt": {"text": "T1234567"}}
        exemptions = scope["exemption_values"](data, list(data))
        note = scope["number_evidence"]("T123.4567 A1234567 1234567", (), exemptions)
        self.assertEqual(note.count("trùng bảng miễn trừ"), 1)

    def test_exact_exemption_match_ignores_number_format_and_respects_boundaries(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {"docs/policy.txt": {"text": "Example 111223344"},
                "docs/bang_loai_tru.pdf": {"text": "REF 123 456 789"},
                "in/a": {"marks": {"1": [["tick", "123.456.789"], ["tick", "1234567890"],
                                         ["tick", "111223344"]]}}}
        evidence = scope["classification_evidence"](data, ["docs/policy.txt"])
        self.assertEqual(evidence["in/a"].count("trùng bảng miễn trừ"), 1)

    def test_config_review_resolves_ocr_spaces_and_ignores_partial_inventory(self):
        docs = {"policy": "Dùng api .env và extra. json nếu có."}
        index = {"text_files": ["/x/api.env"]}
        note = config_review(index, docs)
        self.assertIn("extra.json", note)
        self.assertNotIn("api.env", note.split(". Xác minh")[0])
        self.assertFalse(config_review(dict(index, partial=True), docs))
        self.assertFalse(config_review({"text_files": ["a.ini"] * 80}, docs))

    def test_overlap_uses_content_not_names_and_skips_nested_lists(self):
        scope = {}
        exec(OVERLAP_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "out"
            folder.mkdir()
            (folder / "renamed").write_bytes(b"original")
            index, report = root / "index", root / "report"
            paths = {str(Path("in") / name): {"sha256": hashlib.sha256(value).hexdigest()}
                     for name, value in [("one", b"original"), ("renamed", b"different")]}
            index.write_text(json.dumps(paths))
            report.write_text(json.dumps({"flat": ["one", "renamed"], "groups": [["one", "two"]]}))
            self.assertEqual(scope["report_overlap"](index, ["in"], folder, report), {"flat": 1})
            self.assertEqual(scope["report_overlap"](index, ["other"], folder, report), {})

    def test_classification_review_requires_full_coverage_and_successful_write(self):
        audit = dict(unclassified=[], unmatched_visual_files=[], report={"selected": ["a"]})
        result = dict(ok=True, stdout=json.dumps(audit) + '\n{"verified":["a"]}')
        self.assertTrue(classification_complete({}, result))
        for index in ({"partial": True}, {"errors": ["bad image"]}):
            self.assertFalse(classification_complete(index, result))
        self.assertFalse(classification_complete({}, dict(result, ok=False)))
        for field in ("unclassified", "unmatched_visual_files"):
            incomplete = json.dumps({**audit, field: ["missing"]})
            self.assertFalse(classification_complete({}, dict(result, stdout=incomplete)))
        for raw in ("", "{}", None, json.dumps(audit)[:-1]):
            self.assertFalse(classification_complete({}, dict(result, stdout=raw)))

    def test_checksum_field_is_a_report_key_when_schema_is_known(self):
        for keys in (["bad", "denied"], []):
            tool = copy_tool("out", "report", keys, archive=True, manifest=True)
            field = tool["function"]["parameters"]["properties"]["checksum_key"]
            self.assertEqual(field.get("enum"), ["", *keys] if keys else None)

    def test_prefix_evidence_is_inferred_and_does_not_decide_exceptions(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {"rules.txt": {"text": "- `REF`: gồm 8 chữ số, bắt đầu bằng mã `10` đến `16`."},
                "pool/scan": {"marks": {"1": [["tick", "16.123.456"], ["plain", "17000000"],
                                              ["tick", "161234567"], ["cross", ""]]}}}
        evidence = scope["classification_evidence"](data, ["rules.txt"])
        self.assertEqual(evidence["pool/scan"].count("REF?"), 1)
        self.assertIn("10<=16<=16", evidence["pool/scan"])

    def test_phone_evidence_checks_whole_numbers_against_each_declared_format(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {
            "docs/policy.txt": {
                "text": "- `CONTACT`: điện thoại cá nhân gồm 9 chữ số bắt đầu bằng `06` hoặc `07` "
                        "(hoặc đầu quốc tế `+41` theo sau 8 chữ số bắt đầu bằng `6` hoặc `7`; "
                        "cho phép dấu cách)."
            },
            "input/scan": {"marks": {"1": [
                ["tick", "Điện thoại cá nhân 071.123.456"],
                ["tick", "Điện thoại liên hệ +41 61 123 456"],
                ["tick", "Điện thoại văn phòng 0711 123 456"],
                ["tick", "Điện thoại cơ quan 021 234 567"],
                ["tick", "Mã hồ sơ 071 234 567"],
            ]}},
        }
        notes = scope["classification_evidence"](data, ["docs/policy.txt"])["input/scan"]
        self.assertEqual(notes.count("CONTACT? khớp mẫu số"), 2)
        self.assertEqual(notes.count("CONTACT: ngoài mẫu số"), 2)
        self.assertNotIn("CONTACT", json.loads(notes)["1"][-1][1])

    def test_structured_phone_check_filters_only_disproved_labels(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM + CLASSIFY_PROGRAM, scope)
        data = {
            "docs/policy.txt": {"text": "- \x60PHONE\x60: điện thoại cá nhân gồm 9 chữ số bắt đầu bằng \x6007\x60.\n"
                                         "Mã số thuế gồm 9 chữ số dưới nhãn \x60Tax ID\x60."},
            "docs/list_exempt.txt": {"text": "071234567"},
            "input/organizations.csv": {"text": "Office phone,Tax ID\n071.234.567,079123456"},
            "input/mixed.xlsx": {"text": "[Organization]\nTax ID\tPhone\n079123456\t051234567\n"
                                         "[People]\nName\tPhone\nNew contact\t072345678",
                                 "rectangular_workbook": True},
            "input/incomplete.csv": {"text": "Tax ID,Phone\n079123456", "error": "truncated"},
        }
        evidence = scope["classification_evidence"](data, ["docs/policy.txt"])
        self.assertEqual(data["input/organizations.csv"]["excluded_number_labels"], ["PHONE"])
        self.assertIn("sau miễn trừ: PHONE", evidence["input/organizations.csv"])
        self.assertNotIn("excluded_number_labels", data["input/mixed.xlsx"])
        self.assertNotIn("excluded_number_labels", data["input/incomplete.csv"])
        plan = {"root": "input", "selected_key": "selected", "excluded_key": "excluded",
                "path_key": "path", "labels_key": "types",
                "visual_labels": {"organizations.csv": ["PHONE", "ID"], "mixed.xlsx": ["PHONE"],
                                  "incomplete.csv": ["PHONE"]}}
        scope["classify_tree"](plan, data)
        self.assertEqual(plan["report"]["selected"], [
            {"path": "incomplete.csv", "types": ["PHONE"]},
            {"path": "mixed.xlsx", "types": ["PHONE"]},
            {"path": "organizations.csv", "types": ["ID"]},
        ])

    def test_identity_review_distinguishes_country_code_and_passport_from_numeric_identity(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM + CLASSIFY_PROGRAM, scope)
        policy = (
            "- `ID`: số định danh cá nhân gồm 11 chữ số bắt đầu bằng mã `001` đến `096`.\n"
            "- `PASSPORT`: số hộ chiếu gồm đúng 1 chữ cái đứng đầu theo sau bởi 7 chữ số.\n"
            "- `CONTACT`: điện thoại cá nhân gồm 10 chữ số bắt đầu bằng `01` hoặc `02` "
            "(hoặc đầu quốc tế `+01` theo sau 9 chữ số bắt đầu bằng `1` hoặc `2`; cho phép dấu cách)."
        )
        data = {
            "docs/policy.txt": {"text": policy},
            "input/people.csv": {"text": "Name,Contact,Passport\nAn,+01 123456789,J1234567"},
            "input/other.csv": {"text": "Name,Identification\nAn,024 6789 1234"},
            "input/photo.png": {"text": "Số giấy tờ xuất nhập cảnh\nJ1234567", "ocr_pages": [1],
                                "line_ocr": {"1": "Số giấy tờ xuất nhập cảnh J1234567"}},
            "input/form.pdf": {"text": "", "ocr_pages": [1],
                               "marks": {"1": [["tick", "Hộ chiếu J1234567"], ["cross", "CCCD 02467891234"]]}},
            "input/sample.png": {"text": "Mẫu thử\nSố giấy tờ xuất nhập cảnh J1234567", "ocr_pages": [1]},
        }
        evidence = scope["classification_evidence"](data, ["docs/policy.txt"])
        self.assertEqual(data["input/people.csv"]["excluded_number_labels"], ["ID"])
        self.assertEqual(data["input/other.csv"]["excluded_number_labels"], ["CONTACT"])
        self.assertNotIn("ID?", evidence["input/people.csv"])
        self.assertIn("PASSPORT? khớp mẫu", evidence["input/people.csv"])
        self.assertEqual(data["input/photo.png"]["visual_identifier_labels"], ["PASSPORT"])
        self.assertEqual(data["input/form.pdf"]["visual_identifier_labels"], ["PASSPORT"])
        self.assertNotIn("visual_identifier_labels", data["input/sample.png"])

    def test_snapshot_blocks_descendants_not_their_ancestors(self):
        scope = {}
        exec(COPY_PROGRAM, scope)
        manifest = ["store/list.csv", [
            ["2025-02-01", "next.tar", None],
            ["2025-01-14", "child.tar", "patch.tar"],
            ["2025-01-13", "patch.tar", "base.tar"],
            ["2025-01-12", "base.tar", None],
            ["2025-01-11", "old.tar", None],
        ], ["store/old.tar", "store/next.tar"]]
        plan = dict(cutoff="2025-01-31", directories=["x"], blocked=["patch.tar"],
                    checksum_key="bad", report={})
        scope["resolve_layers"](plan, manifest)
        self.assertEqual(Path(plan["base"]).name, "base.tar")
        self.assertEqual(plan["increments"], [])
        self.assertEqual(plan["report"]["bad"], ["old.tar"])
        plan["blocked"] = []
        scope["resolve_layers"](plan, manifest)
        self.assertEqual([Path(p).name for p in plan["increments"]], ["patch.tar", "child.tar"])
        scope["resolve_layers"](plan, [*manifest, ["patch.tar"]])
        self.assertEqual(Path(plan["base"]).name, "base.tar")
        self.assertEqual(plan["increments"], [])
        self.assertEqual(plan["report"]["bad"], ["old.tar"])
        plan["blocked"] = ["typo.tar"]
        with self.assertRaises(ValueError):
            scope["resolve_layers"](plan, manifest)

    def test_archive_hold_requires_a_cross_and_a_unique_observed_filename(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        detected = scope["archive_circulation_holds"]
        text = "Biên bản\nGói Ngày lập Lưu hành\npatch_22.tar.gz | 2025-01-13"
        archives = {"base.tar", "patch_22.tar.gz", "child.tar"}
        self.assertEqual(detected(text, [["cross", "patch 22 .tar .gz"], ["tick", "base.tar"]], archives),
                         ["patch_22.tar.gz"])
        self.assertEqual(detected(text, [["cross", ""]], archives), ["patch_22.tar.gz"])
        self.assertEqual(detected(text, [["tick", "patch_22.tar.gz"]], archives), [])
        self.assertEqual(detected(text + " base.tar", [["cross", ""]], archives), [])
        self.assertEqual(detected("Phiếu kiểm kê patch_22.tar.gz", [["cross", "patch_22.tar.gz"]], archives), [])

    def test_timeline_resolves_references_and_distinguishes_orphans(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {"manifest.csv": {"text": "id;source;previous;date\n"
                                 "u;u.tar;;31/12/2024\nv;v.tar;u;01/01/2025\nw;w.tar;absent;02/01/2025"},
                "u.tar": {}, "v.tar": {}, "w.tar": {}}
        self.assertEqual(scope["archive_timeline"](data)["manifest.csv"], [
            ["2025-01-02", "w.tar", "?"], ["2025-01-01", "v.tar", "u.tar"],
            ["2024-12-31", "u.tar", None]])

    def test_number_normalization_does_not_join_columns(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        entry = {"text": "+49 12.345.6789\t1234-5678\n99"}
        scope["classification_evidence"]({"src/a.csv": entry}, [])
        self.assertEqual(entry["compact_text"], "+49123456789\t12345678\n99")

    def test_matrix_reads_each_column_in_its_own_row(self):
        scope = {"re": __import__("re")}
        exec(MARK_PROGRAM, scope)
        rows = [bytearray([255] * 140) for _ in range(100)]
        for dx, dy in ((10,10),(70,10),(10,50),(70,50)):
            for i in range(20):
                rows[dy][dx+i] = rows[dy+19][dx+i] = 0
                rows[dy+i][dx] = rows[dy+i][dx+19] = 0
                if 4 <= i < 16:
                    rows[dy+19-i][dx+i] = 0
                    if dx == dy:
                        rows[dy+i][dx+i] = 0
        self.assertEqual(scope["mark_matrix"](rows), ["-+", "++"])

    def test_normalized_length_covers_the_whole_grouped_value(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        self.assertEqual(scope["number_evidence"]("Ref 123 456 789 012"),
                         "Ref 123 456 789 012 [12 digits: 123456789012]")

    def test_square_mark_distinguishes_cross_and_check(self):
        scope = {"re": __import__("re")}
        exec(MARK_PROGRAM, scope)
        img = [bytearray([255] * 250) for _ in range(84)]
        for y in (1, 41, 81):
            img[y][10:240] = bytes(230)
        for y in range(1, 82):
            img[y][185] = img[y][239] = 0
        for offset in (10, 50):
            for i in range(20):
                img[offset][202+i] = img[offset+19][202+i] = 0
                img[offset+i][202] = img[offset+i][221] = 0
                if 4 <= i < 16:
                    img[offset+19-i][202+i] = 0
                    if offset == 10:
                        img[offset+i][202+i] = 0
        self.assertEqual([m[-1] for m in scope["checkbox_rows"](img)], ["cross", "tick"])

    def test_interval_join_uses_state_and_specificity_before_exclusion(self):
        scope = {}
        exec(CLASSIFY_PROGRAM, scope)
        rule = dict(date="day", value="value", start="start", end="end", label="label",
                    status="state", active="yes", ignore="none")
        def match(first, last, label, state="yes"):
            return dict(start=f"2024-02-{first:02}", end=f"2024-02-{last:02}", label=label, state=state)
        matches = [match(1, 28, "A"), match(4, 16, "B"), match(4, 7, "none"), match(5, 27, "C", "no")]
        rows = [{"row": {"day": f"2024-02-{day:02}", "value": value}, "matches": matches}
                for day, value in [(1, ""), (7, "x"), (16, "y")]]
        self.assertEqual(scope["interval_labels"]({"t": rows}, rule), ["B"])
    def test_partition_by_user_labels_and_model_callback(self):
        scope = {"Path": Path, "json": json}
        exec(CLASSIFY_PROGRAM, scope)
        data = {"x/note": {"text": "green"}, "x/scan": {}, "x/other": {}, "y/note": {}}
        plan = dict(root="x", selected_key="take", excluded_key="stay", path_key="path", labels_key="tags",
                    script="def classify(path, entry, data): return [entry['text']] if entry else []",
                    visual_labels={"scan": ["blue"]})
        scope["classify_tree"](plan, data)
        self.assertEqual(plan["report"], {"take": [{"path": "note", "tags": ["green"]},
                                                   {"path": "scan", "tags": ["blue"]}], "stay": ["other"]})
        self.assertEqual([row["target"] for row in plan["files"]], ["note", "scan"])
        del plan["script"]
        plan["visual_labels"] = {"x/note": ["orange"], "other": [], "scan": []}
        scope["classify_tree"](plan, data)
        self.assertEqual(plan["report"]["take"], [{"path": "note", "tags": ["orange"]}])
    def test_status_bans_require_unconditional_reference_clause(self):
        docs = {"a": "Loại trừ hồ sơ: Mọi hồ sơ ghi nhận tình trạng Chưa kiểm tra (tạm thời)\ntuyệt đối không được chọn.",
                "b": "Mọi hồ sơ có trạng thái Tạm khóa không được lưu nếu chưa ký.",
                "c": "Mọi tài liệu có trạng thái Chờ duyệt không được chọn, trừ bản có dấu.",
                "d": "Mọi tài liệu mang trạng thái Bị hủy không được sao chép."}
        self.assertEqual(forbidden_statuses(docs), ["Chưa kiểm tra", "Bị hủy"])

    def test_select_versions_uses_label_cutoff_and_relative_duplicate_groups(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM + COPY_PROGRAM + VERSION_PROGRAM, scope)
        scope["Path"] = PurePosixPath
        plan = dict(root="pool", group_regex=r"AC-\d+", date_label="Ký ngày",
                    categories={"Biểu mẫu": "form"}, cutoffs={"AC-5": "2025-03-31"},
                    omit=["hold.pdf"], exclude_phrases=["Bị hủy"], template="{group}/{category}{ext}",
                    duplicates_key="duplicates", report={})
        data = {}
        for name, day in [("a", 2), ("b", 7), ("copy", 7), ("hold", 9), ("c", 10), ("d", 8)]:
            text = f"AC-5 Biểu mẫu. Nháp 29/03/2025. Ký ngày {day}/03/2025"
            if name == "c":
                text += " Bị hủy"
            if name == "d":
                text = text.replace("8/03", "8/04")
            data["pool/" + name + ".pdf"] = dict(text=text, dates=scope["labelled_dates"](text),
                                                  sha256=hashlib.sha256(text.encode()).hexdigest())
        folder = PurePosixPath("/app/output/sorted-docs")
        scope["select_versions"](plan, data, folder)
        self.assertEqual(plan["files"], [{"source": "pool/b.pdf", "target": "AC-5/form.pdf"}])
        self.assertEqual(plan["report"]["duplicates"], [["b.pdf", "copy.pdf"]])
        plan["template"] = "{group}/v1.2.{category}.{ext}"
        scope["select_versions"](plan, data, folder)
        self.assertEqual(plan["files"], [{"source": "pool/b.pdf", "target": "AC-5/v1.2.form.pdf"}])
        plan["template"] = f"{folder}/{{group}}/{{category}}{{ext}}"
        scope["select_versions"](plan, data, folder)
        self.assertEqual(plan["files"], [{"source": "pool/b.pdf", "target": "AC-5/form.pdf"}])
        for template in ("/app/output/sorted-docs-other/{group}/{name}", f"{folder}/../{{group}}/{{name}}"):
            plan["template"] = template
            with self.assertRaisesRegex(ValueError, "Mẫu đích"):
                scope["select_versions"](plan, data, folder)
        plan["template"] = "{group}/{category}{ext}"
        plan["omit"] = ["nonexistent.txt"]
        with self.assertRaisesRegex(ValueError, "Unknown exclusions"):
            scope["select_versions"](plan, data, folder)

    def test_version_report_converts_only_indexed_absolute_source_paths(self):
        scope = {"Path": PurePosixPath}
        exec(VERSION_PROGRAM, scope)
        source = "/data/shared/team/locked.png"
        sibling = "/data/shared-other/team/locked.png"
        unknown = "/data/shared/team/missing.png"
        report = {"duplicates": [["team/a.txt", "team/b.txt"]],
                  "held": [source, "team/another.png"]}
        plan = {"root": "/data/shared", "duplicates_key": "duplicates", "report": report}
        data = {source: {}, sibling: {}, "/data/shared/team/another.png": {}}
        scope["normalize_version_report_paths"](plan, data)
        self.assertEqual(report, {"duplicates": [["team/a.txt", "team/b.txt"]],
                                  "held": ["team/locked.png", "team/another.png"]})
        for invalid in (sibling, unknown, "team/missing.png", "../shared/team/locked.png"):
            report["held"] = [source, invalid]
            with self.assertRaisesRegex(ValueError, "Chưa thấy đường dẫn"):
                scope["normalize_version_report_paths"](plan, data)
    def test_related_tables_keep_all_versions_and_unmatched_rows(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {"events.csv": {"text": "org,key,day\na,1,Mon\nb,2,Tue"},
                "catalog.csv": {"text": "key;org;version\n1;a;1\n1;a;2\n1;b;3"}}
        self.assertEqual(scope["related_tables"](data), [["events.csv", "catalog.csv", ["key", "org"]]])
        rows = data["events.csv"]["joins"]["catalog.csv"]
        self.assertEqual([item["version"] for item in rows[0]["matches"]], ["1", "2"])
        self.assertEqual(rows[1]["matches"], [])

    def test_context_only_includes_named_documents_within_budget(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        data = {"a": {"text": "first"}, "b": {"text": "second"}, "c": {"text": "other"}}
        self.assertEqual(scope["document_context"](data, ["a", "b"], limit=7),
                         {"a": "first", "b": "se [truncated]"})

    def test_checksum_comparison_only_uses_unambiguous_matches(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        wrong = "a" * 64
        actual = "b" * 64
        data = {"m.csv": {"text": f"x;{wrong}\ny;{actual}\nz;x;{wrong}\nunknown;{wrong}"},
                "x": {"sha256": actual}, "y": {"sha256": actual}, "z": {"sha256": actual}}
        self.assertEqual(scope["checksum_discrepancies"](data), ["x"])

    def test_date_evidence_keeps_labels_across_line_breaks(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        dates = scope["labelled_dates"]("Nháp 25/10/2025. Ký ngày 11 tháng\n9 năm 2025. 31/02/2024")
        self.assertEqual([d["iso"] for d in dates], ["2025-10-25", "2025-09-11"])
        self.assertTrue(dates[-1]["before"].endswith("Ký ngày"))

    def test_restore_denials_use_the_requested_identity_folder_and_inclusive_date(self):
        request = (
            "Người yêu cầu: Nguyễn Kim Anh\nMốc khôi phục: 2025-05-11\n"
            "Thư mục cần khôi phục: du_lieu, ho_so, so_cu, ban_ve"
        )
        changes = (
            "Điều chỉnh quyền lưu trữ\n"
            "Tạm khóa quyền khôi phục thư mục du lieu của Nguyễn Kim Anh từ ngày 2025-05-01 đến\n"
            "hết ngày 2025-05-11.\n"
            "Tạm thu hồi quyền khôi phục thư mục ho_so của Phạm Ngọc Ân từ 2025-05-01 đến 2025-05-14.\n"
            "Tạm khóa quyền khôi phục thư mục so_cu của Nguyễn Kim Anh từ 2025-05-01 đến 2025-05-10.\n"
            "Tạm khóa quyền khôi phục thư mục nhap của Nguyễn Kim Anh từ 2025-05-01 đến 2025-05-19.\n"
            "Tạm khóa quyền khôi phục thư mục ban_ve của Nguyễn Kim Anh từ 2025-05-01 đến 2025-05-19.\n"
            "Cấp lại quyền thư mục ban_ve cho Nguyễn Kim Anh từ ngày 2025-05-09."
        )
        documents = {"request.txt": request, "changes.pdf": changes}
        self.assertEqual(temporary_restore_denials(documents), ["du_lieu"])
        self.assertEqual(temporary_restore_denials({**documents, "other.txt": request.replace("Kim", "Vân")}), [])

    def test_restore_preserves_nested_paths_and_applies_only_permitted_layers(self):
        scope = {}
        exec(COPY_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            index = {}
            def layer(name, members):
                path = root / name
                with tarfile.open(path, "w:gz") as tar:
                    for item in members:
                        info = tarfile.TarInfo(item)
                        info.size = len(name)
                        tar.addfile(info, io.BytesIO(name.encode()))
                index[str(path)] = {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                return str(path)
            base = layer("base.tar.gz", ["a/n/f", "a/n/g", "a/f", "b/h", "a/tmp.bak"])
            inc = layer("inc.tar.gz", ["a/n/.wh.f", "a/n/g"])
            plan = dict(base=base, increments=[inc], directories=["a", "b"], exclude_suffixes=[".bak"],
                        report={"denied": [{"folder": "b/"}], "approved": [{"folder": "a"}]})
            dest = root / "out"
            with self.assertRaisesRegex(ValueError, "tạm thu hồi quyền"):
                scope["restore_layers"]({**plan, "report": {"denied": []}}, index, dest, ["b"])
            with self.assertRaisesRegex(ValueError, "cả directories và danh sách từ chối.*'b'"):
                scope["restore_layers"](plan, index, dest)
            self.assertFalse(dest.exists())
            scope["restore_layers"](plan, index, dest, ["b"])
            self.assertFalse((dest / "b").exists())
            self.assertEqual((dest / "a/n/g").read_bytes(), b"inc.tar.gz")
            self.assertEqual((dest / "a/f").read_bytes(), b"base.tar.gz")
            self.assertEqual(len(list(p for p in dest.rglob("*") if p.is_file())), 2)
            corrected = {**plan, "report": {"denied": []}}
            scope["restore_layers"](corrected, index, root / "corrected")
            self.assertEqual((root / "corrected/b/h").read_bytes(), b"base.tar.gz")
            plan["increments"] = [layer("unsafe.tar.gz", ["a/../../escape"])]
            with self.assertRaises(ValueError):
                scope["restore_layers"](plan, index, dest, ["b"])
            self.assertFalse((root / "escape").exists())

    def test_copy_plan_verifies_before_replacing_and_rejects_escapes(self):
        scope = {}
        exec(COPY_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            src, folder, report, index = (root / name for name in ('source', 'dst', 'report.json', 'index'))
            src.write_bytes(b'original')
            index.write_text(json.dumps({str(src): {'sha256': hashlib.sha256(b'original').hexdigest()}}))
            item = {'source': str(src), 'target': 'sub/copy'}
            plan = {'files': [item], 'report': {'items': ['sub/copy']}}
            def save():
                scope['materialize'](index, folder, report, plan, ['items'])
            folder.mkdir()
            rename = os.rename
            def overlay_rename(old, new):
                if Path(old) == folder:
                    raise OSError(errno.EXDEV, 'cross-device link')
                return rename(old, new)
            with patch('os.rename', side_effect=overlay_rename), patch('tempfile.tempdir', directory):
                save()
            self.assertEqual((folder / 'sub/copy').read_bytes(), b'original')
            self.assertEqual(json.loads(report.read_text()), plan['report'])
            previous = report.read_bytes()
            plan['report'] = {'items': ['changed']}
            plan['files'] = [dict(item, target='replacement')]
            read = Path.read_text
            def read_bad_report(path, *args, **kwargs):
                return '{}' if path == report else read(path, *args, **kwargs)
            with patch.object(Path, 'read_text', read_bad_report), self.assertRaises(ValueError):
                save()
            self.assertEqual(report.read_bytes(), previous)
            self.assertEqual((folder / 'sub/copy').read_bytes(), b'original')
            for bad in ('../escape', 'sub/copy'):
                plan['files'] = [item, dict(item, target=bad)]
                with self.assertRaises(ValueError):
                    save()
            plan['files'] = [item]
            src.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                save()
            self.assertEqual((folder / 'sub/copy').read_bytes(), b'original')
            self.assertFalse((root / 'escape').exists())
            with self.assertRaises(ValueError):
                copy_command('index', '/app/output/../bad', '/app/output/report.json', plan, [])

    def test_only_explicit_input_roots(self):
        self.assertEqual(source_roots("`/app/a/` `/app/output/` `/app/../` `/app/a/` `/tmp/cache/`"), ["/app/a"])

    def test_inventory_preserves_duplicates_scans_missing_pages_and_skips_private_paths(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            scope.update(ROOTS=(root,), TEMP_DIR=directory, ensure_ocr=Mock(), table_preview=Mock(return_value=None),
                         render_pdf_page=Mock(return_value=root / "temp.png"),
                         execute=Mock(side_effect=["text\f\f", "scan"]))
            (root / "test").mkdir()
            (root / "test" / "ignore.txt").write_bytes(b"ignore")
            (root / "a.pdf").write_bytes(b"pdf fixture")
            for name in ("a.txt", "b.txt"):
                (root / name).write_bytes(b"hello")
            with gzip.open(root / "events.log.1.gz", "wb") as stream:
                stream.write(b"rotated")
            entries, partial, sheets = scope["inventory"]([root], time.monotonic() + 5)
            self.assertFalse(partial)
            self.assertEqual(entries[str(root / "events.log.1.gz")]["text"], "rotated")
            self.assertEqual(sheets, [])
            self.assertEqual(len(entries), 4)
            self.assertEqual(entries[str(root / "a.txt")], entries[str(root / "b.txt")])
            self.assertEqual(entries[str(root / "a.pdf")]["text"], "text\fscan")
            self.assertEqual(entries[str(root / "a.pdf")]["ocr_pages"], [2])
            self.assertEqual(scope["execute"].call_args_list[0].args[0][-1], "-")
            self.assertEqual(len(list(root.iterdir())), 5)

    def test_tables_require_more_than_page_borders(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        rows = [b"\xff" * 300] * 200
        rows[60] = rows[140] = b"\x80" * 300
        self.assertIsNone(scope["table_bounds"](rows, 300))
        rows[85] = b"\xc0" * 200 + b"\xff" * 100
        self.assertEqual(scope["table_bounds"](rows, 300), (10, 152))
