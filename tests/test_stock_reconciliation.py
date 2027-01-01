import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from deadline_fixture import ControlledDeadline

from personal_harness.agent.run_state import RunState
from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.web.evidence.stock import observed_stock_report_sources
from personal_harness.web.evidence.stock_preparation import collect_stock_sources
from personal_harness.web.transport.reader import WEB_READER_PROGRAM

BASE = "https://stock.example.test"
HISTORY = BASE + "/movements"
SNAPSHOT = BASE + "/count"
ADJUST = BASE + "/adjust"
RECEIPT = BASE + "/movements/in-1"
ISSUE = BASE + "/movements/out-1"
WAREHOUSE = "KHO-NAM"
COOKIE = "/app/auth.session"
WINDOW = ("2026-04-05", "2026-04-10")
COLUMNS = ["Kho", "SKU", "Tồn"]
INSTRUCTION = (
    f"Kiểm kê kho Trung tâm ({WAREHOUSE}) tại {SNAPSHOT}. Dùng `{COOKIE}`. "
    '"dieu_chinh", "ma_hang", "so_luong", "phan_loai", "loai_khoi_bien_ban", "dong", "ma_ly_do", '
    '"tong_gia_tri_chenh_lech".'
)
POLICY = (
    (
        "Tồn hiện tại trừ tổng số lượng các phiếu nhập kho cộng tổng số lượng các phiếu xuất kho "
        "của chính kho đó có ngày sau ngày kiểm kê."
    ),
    "Nhóm hàng Định mức hao hụt xi măng 2,5% Mức hao hụt cho phép làm tròn xuống cho đơn vị kg.",
    "THIEU_HOP_LE: mã thiếu; NGOAI_DINH_MUC: mọi trường hợp còn lại.",
    "KHONG_CO_TON: mã hàng không có dòng tồn; GIU_HO: dòng ghi là hàng giữ hộ.",
)


def read_fixture():
    pages = [
        {
            "url": HISTORY,
            "forms": [
                {
                    "method": "GET",
                    "url": HISTORY,
                    "fields": [{"name": key, "type": "text"} for key in ("kho", "tu", "den")],
                }
            ],
            "tables": [
                {
                    "headers": ["Số CT", "Kho", "Ngày", "Loại"],
                    "first_row_links": [{"text": "IN-1", "url": RECEIPT}],
                    "sample_rows": [["IN-1", WAREHOUSE, "06/04/2026", "Nhập kho"]],
                }
            ],
        },
        {
            "url": SNAPSHOT,
            "links": [{"text": "Lập phiếu điều chỉnh kiểm kê", "url": ADJUST}],
            "forms": [{"method": "GET", "url": SNAPSHOT, "fields": [{"name": "kho", "type": "select"}]}],
            "tables": [{"headers": COLUMNS}],
        },
    ]
    return [
        {"tool": "read_web", "result": {"pages": pages}},
        {"tool": "read_document", "result": {"lines": POLICY}},
    ]


def source_responses():
    return [
        {
            "ok": True,
            "listing_url": HISTORY,
            "count": 1,
            "documents": [
                {"url": RECEIPT, "Số CT": "IN-1", "Kho": WAREHOUSE, "Ngày": "06/04/2026", "Loại": "Nhập kho"}
            ],
            "batch_index": {"path": "/tmp/observed/pages-index.json"},
            "pages": [{"url": RECEIPT, "data_path": "/tmp/observed/page-1.json"}],
        },
        {
            "ok": True,
            "listing_url": SNAPSHOT,
            "pages": [SNAPSHOT],
            "records": {
                "path": "/tmp/observed/stock.json",
                "fields": [*COLUMNS, "Nhóm hàng", "ĐVT", "Giá vốn"],
            },
        },
        {"ok": True, "path": "/tmp/observed/cutoff.json"},
    ]


def stock_run(directory):
    time = ControlledDeadline(600, clock=Mock(return_value=0))
    context = SimpleNamespace(metadata={}, n_input_tokens=0, n_output_tokens=0, n_cache_tokens=0)
    run = RunState(None, INSTRUCTION, object(), context, AsyncMock(), time)
    run.gateway.api_key = ""
    run.task.web_task = SimpleNamespace(stock_count_window=WINDOW)
    run.stock.write_scope = {
        "warehouse": WAREHOUSE,
        "reference": "BB-11",
        "report_path": "/app/output/count.json",
    }
    run.sources.prepared = read_fixture()
    run.history.trajectory = {"steps": []}
    run.history.path = Path(directory) / "trajectory.json"
    return run


class StockSourceTests(IsolatedAsyncioTestCase):
    async def test_stock_flow_builds_report_scope_from_observed_history_snapshot_and_policy(self):
        with TemporaryDirectory() as directory:
            run = stock_run(directory)
            read = AsyncMock(side_effect=source_responses())
            with patch("personal_harness.web.evidence.stock_preparation.collect_web_pages", read):
                sources = await collect_stock_sources(run)

            history, snapshot, cutoff = [call.args[1] for call in read.await_args_list]
            self.assertEqual(
                history["stock_history"]["filters"],
                {"kho": WAREHOUSE, "tu": "06/04/2026", "den": "10/04/2026"},
            )
            self.assertEqual(snapshot["stock_snapshot"]["columns"], COLUMNS)
            self.assertEqual(cutoff["stock_cutoff"]["documents"][RECEIPT]["sign"], 1)
            self.assertEqual(sources.history["data_path"], "/tmp/observed/page-1.json")
            self.assertEqual(sources.snapshot["cutoff_balances"]["path"], "/tmp/observed/cutoff.json")
            self.assertIsNone(sources.api)
            self.assertEqual(run.stock.report_sources["rates"], {"xi măng": "2.5"})
            self.assertEqual(run.stock.batch_inputs["adjust_page"], ADJUST)
            trajectory = json.loads(run.history.path.read_text(encoding="utf-8"))
            self.assertEqual(len(trajectory["steps"]), 3)

    async def test_cutoff_read_defers_at_the_report_reserve(self):
        with TemporaryDirectory() as directory:
            run = stock_run(directory)
            run.time.clock.side_effect = [0, 0, 600 - SERVICE_OUTPUT_RESERVE_SECONDS - 30]
            read = AsyncMock(side_effect=source_responses()[:2])
            with patch("personal_harness.web.evidence.stock_preparation.collect_web_pages", read):
                sources = await collect_stock_sources(run)

            self.assertEqual(read.await_count, 2)
            self.assertNotIn("cutoff_balances", sources.snapshot)
            self.assertIsNone(run.stock.batch_inputs)

    async def test_api_is_used_only_for_routes_seen_in_same_origin_assets(self):
        with TemporaryDirectory() as directory:
            run = stock_run(directory)
            page = run.sources.prepared[0]["result"]["pages"][0]
            page["script_files"] = [
                {
                    "url": BASE + "/ui.js",
                    "routes": [
                        {"route": route}
                        for route in (
                            "/api/inventory",
                            "/api/stock-documents",
                            "/api/stock-documents/${encodeURIComponent(id)}",
                        )
                    ],
                }
            ]
            api = {"ok": True, "path": "/tmp/api/saved.json"}
            read = AsyncMock(side_effect=[{"ok": False}, source_responses()[1], api])
            with patch("personal_harness.web.evidence.stock_preparation.collect_web_pages", read):
                sources = await collect_stock_sources(run)

            self.assertIsNone(sources.history)
            self.assertEqual(sources.api, api)
            specification = read.await_args.args[1]["stock_api"]
            self.assertEqual(specification["detail_template"], BASE + "/api/stock-documents/{id}")
            self.assertIsNone(run.stock.report_sources)


def web_program():
    namespace = {}
    exec(WEB_READER_PROGRAM, namespace)  # noqa: S102 - Run the bundled container source.
    return namespace


def write_json(directory, name, value):
    path = Path(directory) / name
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
    return str(path)


def stock_rows(first_quantity=116):
    return {
        "A": {
            "Kho": WAREHOUSE,
            "SKU": "A",
            "Tồn": str(first_quantity),
            "ĐVT": "kg",
            "Nhóm hàng": "Xi măng",
            "Giá vốn": "1.000",
        },
        "B": {
            "Kho": WAREHOUSE,
            "SKU": "B",
            "Tồn": "-2",
            "ĐVT": "cái",
            "Nhóm hàng": "Khác",
            "Giá vốn": "2,500 VND",
        },
    }


def saved_ledger(directory, *, receipt_kind="Nhập kho", receipt_quantity="20", receipt_date="06.04.2026"):
    definitions = (
        (RECEIPT, "IN-1", receipt_kind, receipt_date, receipt_quantity),
        (ISSUE, "OUT-1", "Xuất kho", "10/04/2026", "4"),
    )
    entries, documents = [], {}
    for index, (url, reference, kind, day, quantity) in enumerate(definitions, 1):
        saved = {
            "url": url,
            "text": f"Phiếu {reference}\nLoại: {kind} · Kho: {WAREHOUSE} · Ngày: {day}",
            "tables": [{"headers": ["SKU", "SL"], "rows": [["A", quantity]]}],
        }
        entries.append({"url": url, "data_path": write_json(directory, f"page-{index}.json", saved)})
        documents[url] = {
            "reference": reference,
            "kind": "Nhập kho" if index == 1 else "Xuất kho",
            "sign": 1 if index == 1 else -1,
            "date": "2026-04-06" if index == 1 else "2026-04-10",
        }
    return write_json(directory, "pages-index.json", entries), documents


def apply_stock_adjustment(directory, quantities, submit):
    program = web_program()
    basis = write_json(directory, "report.json", {"dieu_chinh": [{"ma_hang": "A", "so_luong": 5}]})
    baseline = write_json(directory, "baseline.json", stock_rows())
    snapshot = {"url": SNAPSHOT, "warehouse": WAREHOUSE, "columns": COLUMNS}
    scope = {"warehouse": WAREHOUSE, "reference": "BB-11"}
    fields = {"ma_hang": "A", "ma_kho": WAREHOUSE, "so_luong": "5", "so_bien_ban": "BB-11"}
    readbacks = [
        {"records": {"path": write_json(directory, f"observed-{index}.json", stock_rows(quantity))}}
        for index, quantity in enumerate(quantities)
    ]
    program.update(
        tempfile=SimpleNamespace(TemporaryDirectory=lambda **_: TemporaryDirectory(dir=directory)),
        collect_stock_snapshot=Mock(side_effect=readbacks),
        plan_single_stock_posts=Mock(return_value=[{"form_url": ADJUST, "fields": fields}]),
        submit_form=submit,
    )
    return program["apply_stock_count_snapshot"](basis, snapshot, baseline, scope, COOKIE, adjust_page=ADJUST)


class StockLedgerTests(TestCase):
    def test_cutoff_report_values_the_exact_loss_threshold_in_whole_units(self):
        program = web_program()
        with TemporaryDirectory() as directory:
            history_index, documents = saved_ledger(directory)
            snapshot = write_json(directory, "stock.json", stock_rows())
            result = program["collect_cutoff_stock_snapshot"](
                WAREHOUSE, COLUMNS, snapshot, history_index, documents, *WINDOW, Path(directory)
            )
            balances = json.loads(Path(result["path"]).read_text(encoding="utf-8"))
            self.assertEqual(balances["A"]["at_cutoff"], 100)
            self.assertEqual([movement["delta"] for movement in balances["A"]["movements"]], [20, -4])

            observed = {
                "records": {"path": snapshot, "fields": list(stock_rows()["A"])},
                "cutoff_balances": result,
            }
            sources = observed_stock_report_sources(INSTRUCTION, read_fixture(), observed)
            report = program["build_stock_count_report"](
                [
                    {"line": 1, "sku": "A", "count": 98, "held_for_customer": False},
                    {"line": 2, "sku": "B", "count": 0, "held_for_customer": False},
                    {"line": 3, "sku": "C", "count": 1, "held_for_customer": False},
                    {"line": 4, "sku": "A", "count": 2, "held_for_customer": True},
                ],
                sources,
            )
        self.assertEqual(
            report,
            {
                "dieu_chinh": [
                    {"ma_hang": "A", "so_luong": -2, "phan_loai": "THIEU_HOP_LE"},
                    {"ma_hang": "B", "so_luong": 2, "phan_loai": "NGOAI_DINH_MUC"},
                ],
                "loai_khoi_bien_ban": [
                    {"dong": 3, "ma_ly_do": "KHONG_CO_TON"},
                    {"dong": 4, "ma_ly_do": "GIU_HO"},
                ],
                "tong_gia_tri_chenh_lech": 3_000,
            },
        )

    def test_rejects_listing_mismatch_before_replacing_the_cutoff_balances(self):
        program = web_program()
        for mismatch in (
            {"receipt_kind": "Xuất kho", "receipt_quantity": "-20"},
            {"receipt_kind": "Xuất kho", "receipt_quantity": "0"},
            {"receipt_date": "05/04/2026"},
        ):
            with self.subTest(mismatch=mismatch), TemporaryDirectory() as directory:
                history_index, documents = saved_ledger(directory, **mismatch)
                snapshot = write_json(directory, "stock.json", stock_rows())
                previous = Path(write_json(directory, "stock-cutoff-balances.json", {"prior": 42}))
                with self.assertRaisesRegex(ValueError, "Ngày hoặc loại"):
                    program["collect_cutoff_stock_snapshot"](
                        WAREHOUSE, COLUMNS, snapshot, history_index, documents, *WINDOW, Path(directory)
                    )
                self.assertEqual(json.loads(previous.read_text(encoding="utf-8")), {"prior": 42})

    def test_cutoff_excludes_the_cutoff_day_and_days_after_the_snapshot(self):
        program = web_program()
        key = (WAREHOUSE, "A")
        audit = program["balances_at_cutoff"](
            {key: 20},
            [
                (key, WINDOW[0], 8, "at-cutoff"),
                (key, WINDOW[1], 3, "at-snapshot"),
                (key, "2026-04-11", 6, "future"),
            ],
            cutoff=WINDOW[0],
            snapshot_date=WINDOW[1],
        )
        self.assertEqual(audit[key]["at_cutoff"], 17)
        self.assertEqual([move["reference"] for move in audit[key]["movements"]], ["at-snapshot"])

    def test_stock_is_read_back_before_claiming_the_adjustment_was_saved(self):
        for after_quantity, verified in ((121, True), (119, False)):
            with self.subTest(after_quantity=after_quantity), TemporaryDirectory() as directory:
                submit = Mock(return_value={})
                result = apply_stock_adjustment(directory, [116, after_quantity], submit)

                submit.assert_called_once()
                self.assertIs(result["verified"], verified)
                self.assertEqual(result["saved"], {"A": 5} if verified else {})
                self.assertEqual(result["remaining"], {} if verified else {"A": 2})

    def test_stale_snapshot_prevents_submission(self):
        with TemporaryDirectory() as directory:
            submit = Mock()
            with self.assertRaisesRegex(ValueError, "Tồn hiện tại đã đổi"):
                apply_stock_adjustment(directory, [117], submit)

            submit.assert_not_called()

    def test_preview_requires_the_exact_approved_quantity_before_confirmation(self):
        for quantity, quantity_after in (("5", 121), ("4", 116)):
            with self.subTest(quantity=quantity), TemporaryDirectory() as directory:
                preview = {
                    "page_url": ADJUST,
                    "form_url": ADJUST,
                    "fields": {},
                    "captured_page": "/tmp/count-preview/page-1.json",
                    "preview": [
                        [
                            ["Kho", WAREHOUSE],
                            ["Mã hàng", "A"],
                            ["Số lượng", quantity],
                            ["Số biên bản kiểm kê", "BB-11"],
                        ]
                    ],
                }
                submit = Mock(side_effect=[{"confirmation": preview}, {}])

                result = apply_stock_adjustment(directory, [116, quantity_after], submit)

                if quantity == "5":
                    self.assertTrue(result["verified"])
                    self.assertEqual(submit.call_count, 2)
                    self.assertEqual(submit.call_args.kwargs["captured_page"], preview["captured_page"])
                    self.assertTrue(submit.call_args.kwargs["operation_key"].endswith(":confirm"))
                else:
                    self.assertFalse(result["verified"])
                    submit.assert_called_once()
                    self.assertEqual(result["confirmation"], preview)
