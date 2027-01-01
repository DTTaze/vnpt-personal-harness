import errno
import gzip
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import time
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import Mock, patch
from zipfile import ZipFile

from personal_harness.operations.tree.classification import (
    CLASSIFY_PROGRAM,
    classification_complete,
    classification_tool,
    incomplete_labels,
    supplement_labels,
    validate_direct_labels,
)
from personal_harness.operations.tree.configuration import (
    CONFIG_DIFF_PROGRAM,
    config_review,
    config_root,
    proxy_review,
)
from personal_harness.operations.tree.index import READER_PROGRAM, source_roots
from personal_harness.operations.tree.index_program.runner import INDEX_PROGRAM
from personal_harness.operations.tree.materialize import (
    COPY_PROGRAM,
    TreeDestination,
    restore_manifest_tool,
)
from personal_harness.operations.tree.overlap import OVERLAP_PROGRAM
from personal_harness.operations.tree.table_marks import MARK_PROGRAM
from personal_harness.operations.tree.version_selection import (
    VERSION_PROGRAM,
    forbidden_statuses,
)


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
            tool = restore_manifest_tool("out", "report", keys)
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
        plan["blocked"] = ["typo.tar"]
        with self.assertRaises(ValueError):
            scope["resolve_layers"](plan, manifest)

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

    def test_mark_readers_reject_invalid_grayscale_images(self):
        subprocess = Mock()
        scope = {"re": re, "subprocess": subprocess}
        exec(MARK_PROGRAM, scope)

        for pgm in (b"P5\n0 0\n255\n", b"P5\n5 0\n255\n", b"P5\n2 2\n255\n\x00"):
            with self.subTest(pgm=pgm):
                subprocess.run.return_value.stdout = pgm
                self.assertEqual(scope["read_matrix"]("scan.png"), [])
                self.assertEqual(scope["read_marked_rows"]("scan.png"), [])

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
        plan["omit"] = ["nonexistent.txt"]
        with self.assertRaisesRegex(ValueError, "Unknown exclusions"):
            scope["select_versions"](plan, data, folder)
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
            scope["restore_layers"](plan, index, dest)
            self.assertFalse((dest / "b").exists())
            self.assertEqual((dest / "a/n/g").read_bytes(), b"inc.tar.gz")
            self.assertEqual((dest / "a/f").read_bytes(), b"base.tar.gz")
            self.assertEqual(len(list(p for p in dest.rglob("*") if p.is_file())), 2)
            plan["increments"] = [layer("unsafe.tar.gz", ["a/../../escape"])]
            with self.assertRaises(ValueError):
                scope["restore_layers"](plan, index, dest)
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
            read = Path.read_bytes
            def read_bad_report(path):
                return b'{}' if path == report else read(path)
            with patch.object(Path, 'read_bytes', read_bad_report), self.assertRaises(ValueError):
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

    def test_copy_destination_rejects_paths_outside_output(self):
        for folder, report in (
            ("/app/output/../bad", "/app/output/report.json"),
            ("/app/output/files", "/app/output/../report.json"),
            ("/app/output/files", "/app/output-other/report.json"),
            ("/app/output", "/app/output/report.json"),
        ):
            with self.subTest(folder=folder, report=report), self.assertRaises(ValueError):
                TreeDestination(folder=folder, report=report, report_keys=[])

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

    def test_inventory_keeps_other_entries_when_files_cannot_be_parsed(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + MARK_PROGRAM + INDEX_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            scope["ROOTS"] = (root,)
            (root / "bad.tar").write_bytes(b"broken archive")
            (root / "bad.txt").write_bytes(b"\xff")
            (root / "cut.log.gz").write_bytes(gzip.compress(b"lost footer")[:-8])
            with ZipFile(root / "missing.docx", "w") as document:
                document.writestr("unrelated.xml", "<text/>")
            with tarfile.open(root / "valid.TAR", "w") as archive:
                member = tarfile.TarInfo("report.txt")
                member.size = len(b"report body")
                archive.addfile(member, io.BytesIO(b"report body"))
            (root / "valid.txt").write_text("text after failures", encoding="utf-8")

            entries, partial, sheets = scope["inventory"]([root], time.monotonic() + 5)

            self.assertFalse(partial)
            self.assertEqual(sheets, [])
            self.assertEqual(entries[str(root / "valid.TAR")]["text"], "report.txt")
            self.assertEqual(entries[str(root / "valid.txt")]["text"], "text after failures")
            self.assertEqual(
                {Path(path).name: entry["error"] for path, entry in entries.items() if "error" in entry},
                {"bad.tar": "ReadError", "bad.txt": "UnicodeDecodeError",
                 "cut.log.gz": "EOFError", "missing.docx": "invalid_document"},
            )
            self.assertTrue(all("sha256" in entry for entry in entries.values()))

            scope["extract"] = Mock(side_effect=RuntimeError("extractor defect"))
            with self.assertRaisesRegex(RuntimeError, "extractor defect"):
                scope["inventory"]([root], time.monotonic() + 5)

    def test_inventory_keeps_pdf_text_when_render_or_preview_fails(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + MARK_PROGRAM + INDEX_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            source = root / "mixed.pdf"
            source.write_bytes(b"pdf fixture")

            def render_page(path, number, prefix):
                if number == 2:
                    raise scope["ReadError"]("page_out_of_range", "render failed")
                return prefix.with_suffix(".png")

            def run_extractor(command, **options):
                return "existing text\f\f\f" if command[0] == "pdftotext" else "recognized text"

            scope.update(
                ROOTS=(root,), TEMP_DIR=directory, ensure_ocr=Mock(), execute=run_extractor,
                render_pdf_page=render_page, table_preview=Mock(side_effect=subprocess.TimeoutExpired("convert", 4)),
            )
            entries, partial, sheets = scope["inventory"]([root], time.monotonic() + 5)
            self.assertEqual(entries[str(source)]["text"], "existing text\f\frecognized text")
            self.assertEqual(entries[str(source)]["ocr_pages"], [2, 3])
            self.assertEqual(entries[str(source)]["error"], "unreadable scan")
            self.assertFalse(partial)
            self.assertEqual(sheets, [])

            scope["table_preview"].side_effect = RuntimeError("preview defect")
            with self.assertRaisesRegex(RuntimeError, "preview defect"):
                scope["inventory"]([root], time.monotonic() + 5)

            scope["ensure_ocr"].side_effect = scope["ReadError"]("dependency_unavailable", "missing OCR")
            entries, partial, sheets = scope["inventory"]([root], time.monotonic() + 5)
            self.assertEqual(entries[str(source)]["text"], "existing text\f\f")
            self.assertEqual(entries[str(source)]["error"], "OCR unavailable")
            self.assertFalse(partial)
            self.assertEqual(sheets, [])

    def test_preview_sheet_failure_preserves_the_first_sheet_and_cleans_partial_file(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + MARK_PROGRAM + INDEX_PROGRAM, scope)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            generated = []

            def render_sheet(command, **options):
                destination = Path(command[-1])
                destination.write_bytes(b"preview fixture")
                generated.append(destination)
                if len(generated) == 2:
                    raise scope["ReadError"]("read_failed", "convert failed")

            scope.update(TEMP_DIR=directory, execute=render_sheet)
            preview = [b"\xff" * 760] * 800
            sheets = scope["make_sheets"]([("first.pdf", 2, preview), ("next.pdf", 5, preview)])

            self.assertEqual(sheets, [{"path": str(generated[0]), "top_to_bottom": [["first.pdf", 2]]}])
            self.assertEqual(list(root.iterdir()), [generated[0]])

    def test_tables_require_more_than_page_borders(self):
        scope = {"__name__": "reader"}
        exec(READER_PROGRAM + INDEX_PROGRAM, scope)
        rows = [b"\xff" * 300] * 200
        rows[60] = rows[140] = b"\x80" * 300
        self.assertIsNone(scope["table_bounds"](rows, 300))
        rows[85] = b"\xc0" * 200 + b"\xff" * 100
        self.assertEqual(scope["table_bounds"](rows, 300), (10, 152))
