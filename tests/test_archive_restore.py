import hashlib
import io
import json
import tarfile
from contextlib import redirect_stdout
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory
from unittest import TestCase

from personal_harness.operations.tree.index import READER_PROGRAM
from personal_harness.operations.tree.index_program.runner import INDEX_PROGRAM
from personal_harness.operations.tree.materialize import COPY_PROGRAM

MANIFEST = "pool/archives.csv"
CSV = "layer,archive,day,parent\nroot,base.tar,2026-04-01,\nfirst,patch.TAR,2026-04-02,root"
BASE = ["2026-04-01", "base.tar", None]
PATCH = ["2026-04-02", "patch.TAR", "base.tar"]
CHILD = ["2026-04-03", "child.tar", "patch.TAR"]


def index_timeline(text, **observation):
    scope = {"__name__": "reader"}
    exec(READER_PROGRAM + INDEX_PROGRAM, scope)  # noqa: S102 - Run the bundled container source.
    scope["Path"] = PurePosixPath
    data = {
        MANIFEST: {"text": text, **observation},
        "pool/base.tar": {},
        "pool/patch.tar": {},
        "pool/patch.TAR": {},
        "pool/child.tar": {},
    }
    return scope["archive_timeline"](data)


def restore_program():
    scope = {}
    exec(COPY_PROGRAM, scope)  # noqa: S102 - Run the bundled container source.
    return scope


def restore_plan(**options):
    return {
        "cutoff": "2026-04-03",
        "blocked": [],
        "directories": ["records"],
        "exclude_suffixes": [".tmp"],
        "checksum_key": "bad",
        "report": {},
        **options,
    }


def tar_layer(path, files):
    with tarfile.open(path, "w") as archive:
        for name, data in files.items():
            member = tarfile.TarInfo(name)
            member.size = len(data)
            archive.addfile(member, io.BytesIO(data))
    return {"sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


class ArchiveManifestTests(TestCase):
    def test_timeline_accepts_indexed_archives_with_uppercase_extensions(self):
        self.assertEqual(index_timeline(CSV), {MANIFEST: [PATCH, BASE]})

    def test_timeline_requires_a_complete_rectangular_table(self):
        manifest = CSV.replace("patch.TAR", "patch.tar")
        for text, evidence in (
            (manifest, {"error": "truncated"}),
            (manifest + "\nnext,child.tar,2026-04-03", {}),
            (manifest + "\nnext,child.tar,2026-04-03,first,extra", {}),
            (
                manifest.replace("layer,archive,day,parent", "layer,archive,day,parent,day")
                .replace("2026-04-01,", "2026-04-01,,2026-04-01")
                .replace("2026-04-02,root", "2026-04-02,root,2026-04-02"),
                {},
            ),
        ):
            with self.subTest(text=text, evidence=evidence):
                self.assertEqual(index_timeline(text, **evidence), {})

    def test_timeline_requires_distinct_files_for_distinct_layer_ids(self):
        manifest = CSV.replace("patch.TAR", "patch.tar") + "\nnext,base.tar,2026-04-03,first"
        self.assertEqual(index_timeline(manifest), {})


class ArchiveChainTests(TestCase):
    def test_latest_root_uses_only_its_eligible_descendants(self):
        rows = [
            ["2026-03-30", "older.tar", None],
            ["2026-04-03", "older-patch.tar", "older.tar"],
            CHILD,
            PATCH,
            BASE,
            ["2026-04-04", "future.tar", None],
            ["2026-04-03", "orphan.tar", "?"],
            ["2026-03-31", "misdated.tar", "base.tar"],
        ]
        plan = restore_plan()
        with redirect_stdout(io.StringIO()):
            restore_program()["resolve_layers"](plan, [MANIFEST, rows, ["p2/patch.TAR", "pool/future.tar"]])
        self.assertEqual(Path(plan["base"]).name, "base.tar")
        self.assertEqual([Path(path).name for path in plan["increments"]], ["patch.TAR", "child.tar"])
        self.assertEqual(plan["report"], {"bad": []})

    def test_blocked_and_corrupt_layers_each_stop_only_their_own_chain(self):
        resolve = restore_program()["resolve_layers"]
        for mismatches, holds in ((["pool/patch.TAR"], []), ([], ["patch.TAR"])):
            with self.subTest(mismatches=mismatches, holds=holds), redirect_stdout(io.StringIO()):
                plan = restore_plan()
                resolve(plan, [MANIFEST, [BASE, PATCH, CHILD], mismatches, holds])
                self.assertEqual(Path(plan["base"]).name, "base.tar")
                self.assertEqual(plan["increments"], [])
                self.assertEqual(plan["report"], {"bad": ["patch.TAR"] if mismatches else []})

    def test_ties_competing_children_and_repeated_identities_require_review(self):
        resolve = restore_program()["resolve_layers"]
        for extra, reason in (
            (["2026-04-01", "parallel.tar", None], "Ambiguous full archive"),
            (["2026-04-03", "parallel.tar", "base.tar"], "Ambiguous branch"),
            (["2026-04-05", "patch.TAR", None], "same archive"),
        ):
            with self.subTest(extra=extra):
                plan = restore_plan()
                with self.assertRaisesRegex(ValueError, reason):
                    resolve(plan, [MANIFEST, [BASE, PATCH, CHILD, extra], []])
                self.assertEqual(plan, restore_plan())

    def test_manifest_restore_publishes_the_complete_tree_and_keeps_it_on_a_tie(self):
        materialize = restore_program()["materialize"]
        with TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            root = Path(directory).resolve()
            base, patch = root / "base.tar", root / "patch.TAR"
            source_index = root / "index.json"
            source_index.write_text(
                json.dumps(
                    {
                        str(base): tar_layer(
                            base, {"records/deleted": b"old", "records/nested/keep": b"base"}
                        ),
                        str(patch): tar_layer(
                            patch,
                            {
                                "records/.wh.deleted": b"",
                                "records/nested/keep": b"new",
                                "records/notes.tmp": b"skip",
                            },
                        ),
                    }
                ),
                encoding="utf-8",
            )
            output, report = root / "restored", root / "report.json"
            manifest_path = str(root / "archives.csv")
            materialize(
                source_index,
                output,
                report,
                restore_plan(),
                ["bad"],
                operation="restore_layers",
                manifest=[manifest_path, [BASE, PATCH], []],
            )
            self.assertEqual(
                {path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()},
                {"records/nested/keep"},
            )
            self.assertEqual((output / "records/nested/keep").read_bytes(), b"new")
            self.assertEqual(json.loads(report.read_text(encoding="utf-8")), {"bad": []})

            conflicting = [manifest_path, [BASE, PATCH, ["2026-04-02", "parallel.tar", "base.tar"]], []]
            with self.assertRaisesRegex(ValueError, "Ambiguous branch"):
                materialize(
                    source_index,
                    output,
                    report,
                    restore_plan(report={"bad": [], "unexpected": True}),
                    ["bad"],
                    operation="restore_layers",
                    manifest=conflicting,
                )
            self.assertEqual((output / "records/nested/keep").read_bytes(), b"new")
            self.assertEqual(json.loads(report.read_text(encoding="utf-8")), {"bad": []})
