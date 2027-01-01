"""Prepare observed web sources, task plans, and delivery receipt reports."""

from __future__ import annotations

import json
import re
from typing import TYPE_CHECKING

from personal_harness.agent.run_state import LoopAction
from personal_harness.agent.turns.prompts import WORKBOOK_TAX_REVIEW
from personal_harness.spreadsheets.preparation import prepare_workbook_sources
from personal_harness.spreadsheets.review import workbook_tax_excerpt

from .batch_preparation import prepare_sales_and_approvals, prepare_shop_batch
from .evidence.pricing import collect_pricing_listings
from .evidence.receipts import (
    receipt_api_routes,
    receipt_discrepancy_codes,
    receipt_refusal_codes,
)
from .evidence.reconciliation_preparation import collect_reconciliation_sources
from .evidence.stock_preparation import StockSources, collect_stock_sources

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def prepare_web_sources(run: RunState) -> LoopAction | None:
    if not run.sources.prepared or run.tree.contact_sheets:
        return None

    stock = await collect_stock_sources(run)
    await collect_pricing_listings(run)
    await collect_reconciliation_sources(run)
    action = await prepare_workbook_sources(run)
    if action is not None:
        return action
    sources = await prepare_sales_and_approvals(run)
    await prepare_shop_batch(run)
    add_initial_evidence(run, sources, stock)


def add_initial_evidence(run: RunState, general_sources: list | dict, stock: StockSources) -> None:
    history_state = run.history
    sources = run.sources
    task = run.task
    web = run.web
    observations = json.dumps(general_sources, ensure_ascii=False)
    history_state.messages[1] = {
        "role": "user",
        "content": run.instruction + "\n\nNguồn đã đọc trong container. "
        "Dùng các kết quả và đường dẫn này để tránh mở lại cùng nguồn.\n" + observations,
    }
    if stock.history is not None:
        history_state.messages[1]["content"] += "\n\nLịch sử đã lọc theo kho và ngày.\n" + json.dumps(
            stock.history, ensure_ascii=False
        )
        history_state.system_prompt += (
            " Kiểm loại và ngày trong documents của lịch sử đã đọc. Nếu có batch_index.path hoặc data_path, "
            "dùng load_web_records với đường dẫn đó để đọc toàn văn các chứng từ trong cùng script. "
            "Tính tồn ngày chốt trước khi gửi phiếu và dùng các dòng đã đối chiếu để ghi kết quả."
        )
        history_state.messages[0] = {"role": "system", "content": history_state.system_prompt}
    if stock.snapshot is not None:
        history_state.messages[1]["content"] += (
            "\n\nBảng tồn hiện tại đã đọc đủ theo kho kiểm kê.\n"
            + json.dumps(
                stock.snapshot,
                ensure_ascii=False,
            )
        )
        history_state.system_prompt += (
            " Đọc stock_snapshot từ records.path, một dict tra theo mã hàng với tên cột nguyên văn. "
            + (
                "cutoff_balances.path là dict theo cùng mã hàng, mỗi dòng có at_cutoff, snapshot và "
                "movements đã tính từ chi tiết chứng từ. Dùng at_cutoff để đối chiếu số đếm của các dòng đủ "
                "điều kiện, rồi phân loại, lập phiếu và báo cáo từ cùng bản tính. "
                if "cutoff_balances" in stock.snapshot
                else "Dùng trực tiếp bảng tồn và lịch sử đã nạp cùng bản chép biên bản để tính trong một script. "
            )
            + "Chỉ mở lại bảng tồn khi chuẩn bị gửi form hoặc đọc lại trạng thái đã lưu."
        )
        history_state.messages[0] = {"role": "system", "content": history_state.system_prompt}
    if stock.api is not None:
        history_state.messages[1]["content"] += (
            "\n\nTồn và chi tiết phiếu sau ngày chốt đã đọc đủ qua API.\n"
            + json.dumps(
                stock.api,
                ensure_ascii=False,
            )
        )
        history_state.system_prompt += (
            " Nạp tệp JSON stock-api-sources đã lưu ở path. balances tra theo SKU và chứa kho, số tồn, "
            "nhóm vật tư và giá vốn nếu giao diện cung cấp. documents chứa từng chi tiết phiếu đúng kho "
            "và khoảng ngày. Dùng stock_ledger_movements(documents, signs=..., expected_documents=...) "
            "với dấu loại phiếu theo quy chế và expected_documents lưu trong cùng tệp. "
            "Dùng số tồn và phiếu đã đọc để quy ngược, tính và ghi báo cáo trước khi mở lại để xác minh."
        )
        history_state.messages[0] = {"role": "system", "content": history_state.system_prompt}
    if web.price_sources:
        history_state.messages[1]["content"] += (
            "\n\nThao tác đổi giá đã đọc từ giao diện và các danh sách đã lưu.\n"
            + json.dumps(
                web.price_sources.prompt_evidence(),
                ensure_ascii=False,
            )
        )
        history_state.system_prompt += (
            " Dùng danh sách trong records.path đã lưu để nối mã nhà cung cấp, kiểm sản phẩm và điều kiện giá. "
            "Nếu một nguồn cần thiết còn thiếu trong records, đọc theo URL trong listings trước khi tính. "
            "Chỉ giải tham số trong route theo record_binding và gửi đúng method đã đọc, với trường được giao diện nêu. "
            "Từ cùng kế hoạch, chỉ gửi giá còn thiếu, đọc lại từng mã rồi ghi JSON."
        )
        history_state.messages[0] = {"role": "system", "content": history_state.system_prompt}
    if task.workbook.reads and (workbook_tax_policy := workbook_tax_excerpt(sources.prepared)):
        history_state.system_prompt += " " + WORKBOOK_TAX_REVIEW
        history_state.messages[0] = {"role": "system", "content": history_state.system_prompt}
        history_state.messages[1]["content"] += (
            "\n\nTrích nguyên văn phần chịu thuế và miễn thuế từ "
            + workbook_tax_policy["path"]
            + "\n"
            + workbook_tax_policy["text"]
        )


def prepare_receipt_reports(run: RunState) -> None:
    delivery = run.delivery
    sources = run.sources
    delivery.refusal_codes = (
        receipt_refusal_codes(sources.prepared)
        if run.task.web_task.delivery_receipts and '"tu_choi"' in run.instruction
        else {}
    )
    receipt_report_fields = {
        "chenh_lech",
        "tu_choi",
        "tong_gia_tri_nhap",
        "phieu_giao",
        "ma_hang",
        "loai",
        "so_luong",
        "ma_ly_do",
    }
    delivery.codes = None
    delivery.sources = set()
    delivery.routes = set()
    if (
        run.task.web_task.delivery_receipts
        and len(run.outputs.json_outputs) == len(run.outputs.expected_outputs) == 1
        and all(f'"{field}"' in run.instruction for field in receipt_report_fields)
    ):
        delivery.codes = receipt_discrepancy_codes(sources.prepared)
        delivery.routes = receipt_api_routes(
            [
                page
                for read in sources.prepared
                if read["tool"] == "read_web"
                for page in read["result"].get("pages", ())
            ]
        )
        delivery.sources = {
            item
            for read in sources.prepared
            for item in read["result"].get("source_paths", ())
            if not item.casefold().endswith(".pdf")
        }
        delivery.sources.update(
            item
            for item in run.documents.initial_sources.other_paths
            if re.search(r"\.(?:png|jpe?g|tiff?|webp|bmp)$", item, re.IGNORECASE)
        )
