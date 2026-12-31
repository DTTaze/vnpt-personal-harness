"""Read and classify task filesystem evidence before the first model turn."""

from __future__ import annotations

import json
import re
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from personal_harness.agent.trajectory import add_step, write_trajectory
from personal_harness.operations.tree.configuration import config_review, config_root
from personal_harness.operations.tree.index import prepare_tree, source_roots
from personal_harness.operations.tree.materialize import (
    RESTORE_DENIAL_KEYS,
    copy_tool,
    temporary_restore_denials,
)

from ..log_events import explicit_level, log_tool, maintenance_updates
from ..skills import SKILLS, duplicate_field, tree_intent, tree_writer
from .classification import classification_tool
from .version_selection import forbidden_statuses, version_tool

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState


async def prepare_tree_sources(run: RunState) -> None:
    history = run.history
    sources_state = run.sources
    task = run.task
    tree = run.tree
    sources_state.prepared = []
    tree.copy_index = None
    tree.archive_manifest = None
    sources_state.detail_images = []
    tree.plan_writer = None
    tree.plan_saved = False
    tree.protected_plan = None
    run.outputs.expansion_review = None
    run.outputs.maxima_notes_complete = False
    tree.version_groups = None
    tree.banned = []
    tree.writer_choices = set()
    tree.config_note = ""
    tree.config_source = None
    tree.last_config_diff = ""
    tree.config_candidates = []
    tree.config_pending = []
    tree.config_review_retried = False
    tree.direct_labels = False
    tree.partial_labels = None
    tree.maintenance = {}
    tree.observed_tree_sources = set()
    tree.tree_transcriptions = {}
    tree.restore_denials = []
    tree.contact_sheets = {}
    tree.roots = source_roots(run.instruction) if task.tree_workflow else []
    if tree.roots:
        hint = tree_intent(run.instruction)
        classification_request = hint == "classify_tree"
        tree.inventory = await prepare_tree(
            run.environment, tree.roots, instruction=run.instruction, classify=classification_request
        )
        evidence = tree.inventory.pop("evidence", {})
        add_step(
            history.trajectory,
            "system",
            "Lập chỉ mục cây nguồn trong container.",
            extra={"source_roots": tree.roots, "inventory": tree.inventory},
        )
        write_trajectory(history.path, history.trajectory, run.context, run.gateway.api_key)
        if tree.inventory.get("index"):
            documents = tree.inventory.get("documents", {})
            tree.inventory = {key: value for key, value in tree.inventory.items() if key != "documents"}
            if tree.inventory.get("summary"):
                history.system_prompt += (
                    f" Dùng import json; meta=json.load(open({tree.inventory['summary']!r})). "
                    "meta['duplicates'] là các nhóm đường dẫn tuyệt đối giống byte, "
                    "không có khóa này trong data. Chuyển sang đường dẫn tương đối nếu đề yêu cầu. "
                )
                if tree.inventory.get("duplicates"):
                    history.system_prompt += (
                        "Đã phát hiện nhóm trùng, đối chiếu báo cáo với meta['duplicates']. "
                    )
            if documents:
                history.messages[1]["content"] += (
                    "\n\nTài liệu dẫn chiếu trong đề (có thể lỗi OCR):\n"
                    + "\n".join(f"{name}\n{text}" for name, text in documents.items())
                )
            if tree.inventory.get("joins"):
                history.system_prompt += (
                    " Đã tìm thấy CSV liên kết. Với mỗi tệp có joins trong chỉ mục, dùng Python "
                    "duyệt data[path]['joins'][đường_dẫn_bảng_tra] gồm {row, matches}. Đây là "
                    "ứng viên khớp cột chung. Kiểm lại khóa, điều kiện giá trị trống, trạng thái, "
                    "ngày hiệu lực và ưu tiên theo quy chế trước khi tổng hợp. Xử lý riêng mã thay "
                    "thế theo bảng tra dù không khớp regex. Kiểm cả dòng không khớp và bảng gốc."
                )
            history.messages[1]["content"] += (
                "\n\nĐÃ đọc hàng loạt trong container. Nếu cần kiểm tra thêm và có run_shell, dùng "
                f"import json; data=json.load(open({tree.inventory['index']!r})). "
                "data là dict đường dẫn tuyệt đối → dict sha256, text (các trang ngăn bằng \\f, "
                "tệp tar chỉ liệt kê tên thành viên), ocr_pages và error nếu có. "
                "Mỗi dict có text còn chứa dates=[{before,iso},...] với ngữ cảnh ngay trước "
                "từng ngày và ngày ISO đã chuẩn hóa. Dùng dates để chọn mốc theo nhãn, soát "
                "các tệp thiếu mốc bằng ảnh gốc trước khi loại. "
                "sha256_mismatch là tệp có SHA-256 thực khác bảng CSV/TSV cùng thư mục, "
                "cần kiểm tra phạm vi báo cáo theo đề. Tách lỗi checksum khỏi lỗi quyền, trạng thái. "
                "Đọc các phụ lục còn lại. Ưu tiên công cụ chuyên biệt nếu có. "
                "Không đọc lại từng tệp. OCR có thể mất dấu "
                "gạch, tích hoặc cột, dùng view_image để xác minh riêng phần này. "
                "Nếu có sheets, gọi view_image cho các ảnh ghép bảng liên quan thay vì mở từng "
                "trang. top_to_bottom liệt kê [nguồn, số trang thực] từ trên xuống. Bảng ghép "
                "chỉ là gợi ý, vẫn đối chiếu quy định và các tệp khác từ data. "
                "Tổng quan: " + json.dumps(tree.inventory, ensure_ascii=False)
            )
            tree.contact_sheets = {
                sheet["path"]: sheet["top_to_bottom"] for sheet in tree.inventory.get("sheets", [])[:4]
            }
            batch_tools = {"run_shell", "view_image", "write_outputs"}
            if tree.inventory.get("errors"):
                batch_tools.update(("read_document", "ocr_image", "read_table"))
            history.available_tools = [
                t for t in history.available_tools if t["function"]["name"] in batch_tools
            ]
            route = tree_writer(hint, tree.inventory, sources_state.directories)
            if route == "summarize_logs":
                tree.copy_index = tree.inventory["index"]
                tree.plan_writer = "summarize_logs"
                tree.maintenance = maintenance_updates(documents)
                if tree.maintenance:
                    history.system_prompt += (
                        " Phụ lục bảo trì đã nhận diện (null hủy toàn bộ, danh sách "
                        "là giờ cộng thêm vào lịch gốc): " + json.dumps(tree.maintenance)
                    )
                tree.log_level = explicit_level(documents)
                history.available_tools.append(log_tool(task.planned_keys, tree.log_level))
                history.system_prompt += (
                    " Các tệp log đã được parse cả bản nén. Dùng summarize_logs ngay sau khi đọc ảnh. "
                    "Đọc bảng gốc và phụ lục, chỉ dùng dòng được duyệt. Phân biệt ánh xạ đầu ngày "
                    "với bàn giao theo giờ trong changes. Khi chép bảng ánh xạ, giữ tiêu đề cột và dấu "
                    "tích hoặc chéo của từng dòng trong record_image_text để kiểm lại kế hoạch. "
                    "Hủy lịch thì bỏ giờ cũ, gia hạn thì cộng "
                    "giờ mới. Kiểm audit và báo cáo đã ghi, nếu cần sửa quy tắc thì gọi lại công cụ. "
                    "Không tự viết lại parser. events trong chỉ mục gồm [ISO,level,service,code,line]."
                )
            if tree.inventory.get("matrices"):
                sources_state.detail_images = [
                    name
                    for name, rows in tree.inventory["matrices"].items()
                    if name in run.instruction and rows and len(rows[0]) > 1
                ]
                history.system_prompt += (
                    " matrices ghi dấu từng hàng từ hình học bảng, mỗi chuỗi tương ứng một hàng "
                    "từ trên xuống, + là tích và - là chéo, chỉ gồm các cột ô chọn từ trái sang phải. "
                    "Dùng để đối chiếu tất cả cột liên đới theo đúng hàng, ngày, trạng thái và phụ lục. "
                    "Đối chiếu tên đầy đủ theo từng hàng trên ảnh gốc. Nếu tên trong phiếu không "
                    "khớp bản chép, kiểm lại ảnh trước khi từ chối vì có thể chép nhầm tên."
                )
            if tree.inventory.get("text_files") and sources_state.directories and not tree.copy_index:
                if len(sources_state.directories) == 1:
                    tree.config_source = config_root(
                        tree.roots, tree.inventory["text_files"], sources_state.directories[0]
                    )
                config_index = tree.inventory
                if tree.config_source:
                    config_index = dict(
                        tree.inventory,
                        text_files=[
                            p for p in tree.inventory["text_files"] if p.startswith(tree.config_source + "/")
                        ],
                        partial=tree.inventory.get("partial") or len(tree.inventory["text_files"]) >= 80,
                    )
                tree.config_note = config_review(config_index, documents)
                history.system_prompt += tree.config_note
                history.system_prompt += (
                    " Xác nhận danh sách tệp hiện có bằng text_files và ls -a. Nếu đồng bộ chỉ khi "
                    "tệp tồn tại thì không yêu cầu quyền trên tệp vắng mặt. Không tạo tệp đó. "
                    "Lập bảng phiếu → tệp bị tác động thực tế → quyền theo ngày. Đọc hết phụ lục, "
                    "kể cả các yêu cầu bổ sung độc lập. Khi có bảng nhiều dòng phải đọc cả những "
                    "dòng được tích, đừng dừng ở đề xuất bị gạch. Soát giờ và phút cron đã ghi."
                )
            layered_tar = route == "restore_layers"
            if layered_tar and any(key.casefold() in RESTORE_DENIAL_KEYS for key in task.planned_keys):
                tree.restore_denials = temporary_restore_denials(documents)
                if tree.restore_denials:
                    history.system_prompt += (
                        " Phụ lục ghi rõ thu hồi quyền tại ngày yêu cầu với thư mục "
                        + json.dumps(tree.restore_denials, ensure_ascii=False)
                        + ". Ghi các mục này vào danh sách từ chối theo đúng mẫu và loại khỏi directories."
                    )
            if len(sources_state.directories) == 1 and route:
                tree.copy_index = tree.inventory["index"]
                versioned = route == "select_versions"
                classify = route == "classify_tree"
                if classify:
                    tree.direct_labels = bool(
                        evidence
                        and 0 < tree.inventory.get("count", 0) <= 80
                        and not tree.inventory.get("partial")
                        and not tree.inventory.get("errors")
                    )
                    tool = classification_tool(
                        sources_state.directories[0],
                        task.planned_keys,
                        joins=bool(tree.inventory.get("joins")),
                        direct=tree.direct_labels,
                    )
                elif versioned:
                    tree.version_groups = duplicate_field(run.instruction, task.planned_keys)
                    tool = version_tool(sources_state.directories[0], task.planned_keys, tree.version_groups)
                    tree.banned = forbidden_statuses(documents)
                    if tree.banned:
                        history.system_prompt += f" Khi chọn phiên bản, công cụ tự loại trạng thái bị cấm theo tài liệu: {tree.banned}. "
                else:
                    tables = tree.inventory.get("archive_timeline", {})
                    if layered_tar and len(tables) == 1 and not tree.inventory.get("partial"):
                        table, rows = next(iter(tables.items()))
                        archive_holds = {}
                        if any(
                            re.search(r"\b[dđ][iì]nh ch[ỉi]\s+lưu hành\b", doc, re.IGNORECASE)
                            for doc in documents.values()
                        ):
                            names = {row[1] for row in rows}
                            archive_holds = {
                                name: sources
                                for name, sources in tree.inventory.get("archive_holds", {}).items()
                                if name in names
                            }
                        tree.archive_manifest = [
                            table,
                            rows,
                            tree.inventory.get("sha256_mismatch", []),
                            list(archive_holds),
                        ]
                        if archive_holds:
                            history.system_prompt += (
                                " Dấu chéo cột lưu hành đã tìm thấy trên các trang nguồn: "
                                + json.dumps(archive_holds, ensure_ascii=False)
                                + ". Công cụ loại các gói này khi chọn chuỗi. "
                                "Dùng blocked để bổ sung gói đình chỉ đã kiểm trên ảnh."
                            )
                    tool = copy_tool(
                        sources_state.directories[0],
                        run.outputs.json_outputs[0],
                        task.planned_keys,
                        archive=layered_tar,
                        manifest=bool(tree.archive_manifest),
                    )
                tree.plan_writer = tool["function"]["name"]
                history.available_tools.append(tool)
                if route == "choose_copy":
                    tree.banned = forbidden_statuses(documents)
                    history.available_tools.extend(
                        [
                            version_tool(sources_state.directories[0], task.planned_keys),
                            classification_tool(
                                sources_state.directories[0],
                                task.planned_keys,
                                joins=bool(tree.inventory.get("joins")),
                            ),
                        ]
                    )
                    tree.writer_choices = {tree.plan_writer, "select_versions", "classify_tree"}
                    tree.plan_writer = None
                    history.system_prompt += (
                        " Đối chiếu tài liệu trước khi chọn công cụ. Chọn phiên bản theo ngày dùng "
                        "select_versions, phân nhóm theo nhãn dùng classify_tree, sao chép theo "
                        "danh sách dùng save_copies. Nếu cấu trúc khác, dùng run_shell."
                    )
                elif classify:
                    image_details = dict.fromkeys(
                        source
                        for panels in tree.contact_sheets.values()
                        for source, _ in panels
                        if PurePosixPath(source).suffix.casefold()
                        in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
                    )
                    sources_state.detail_images = list(
                        dict.fromkeys([*image_details, *sources_state.detail_images])
                    )
                    history.messages[1]["content"] += (
                        "\nNội dung tệp chữ và hàng tra cứu ứng viên theo từng đường dẫn. "
                        "Với bảng ảnh đã nhận diện cột dấu: tick là dòng đánh dấu chọn, cross là "
                        "dòng gạch chéo, plain là hàng không có cột dấu rõ. Đối chiếu ảnh nếu OCR thiếu chữ. "
                        "Lọc giá trị trống, ngày và hiệu lực theo quy chế.\n"
                        + json.dumps(evidence, ensure_ascii=False)
                    )
                    if hints := tree.inventory.get("visual_identifier_labels"):
                        history.messages[1]["content"] += (
                            "\nNhãn ứng viên có cả tên trường và định dạng khớp trong OCR của từng ảnh. "
                            "Kiểm ảnh gốc để giữ đúng loại và hiệu lực của mỗi giá trị: "
                            + json.dumps(hints, ensure_ascii=False)
                        )
                    history.system_prompt += (
                        " Dùng classify_tree ngay để gán visual_labels cho mọi đường dẫn từ ảnh ghép "
                        "và bảng chữ, cả [] khi loại. Gán cả tệp TXT, DOCX, XLSX và CSV không có "
                        "joins. Với bảng có joins, công cụ tự tính từ lookup. Chú ý từng hàng, nhãn, "
                        "dấu gạch, dấu chọn và ngoại lệ. Đối với tệp ảnh có cả ảnh gốc và ảnh ghép, "
                        "dùng ảnh gốc kiểm từng dòng được tích trước khi gán danh sách rỗng. "
                        "Kiểm tra lại unclassified và ảnh còn lại."
                        " Chú thích digits ghi độ dài toàn bộ sau chuẩn hóa. Nhãn có dấu ? là "
                        "ứng viên đúng độ dài và tiền tố, vẫn cần kiểm ngoại lệ. Kiểm "
                        "cả độ dài lẫn tiền tố và nhãn nghiệp vụ, không khớp một phần dãy dài. "
                        "Phân biệt số của tổ chức (thuế, tổng đài) với số cá nhân theo quy định. "
                        "Ghi chú ngoài mẫu số đã nêu đối chiếu độ dài và cả tiền tố trong quy chế. "
                        "Nếu một tệp có số ngoài mẫu, chỉ gán nhãn tương ứng khi có dòng khác khớp "
                        "hoặc ảnh gốc xác nhận OCR đọc sai. "
                        "So mã đã chuẩn hóa với danh sách miễn trừ trước khi quyết định. "
                        "Đọc đủ mọi cột trên một dòng, một tệp có thể có nhiều nhãn. Dùng compact_text "
                        "nếu có để đối soát số đã nối dấu chấm, dấu cách, gạch ngang. Chỉ xét cả dãy, "
                        "kể cả dạng quốc tế hoặc tách bởi dấu chấm. Không thay kết quả bằng regex "
                        "mới trên văn bản thô sau khi đã xác minh. Sửa qua classify_tree."
                        " Với ngoại lệ có điều kiện theo tiền tố hoặc độ dài, tên nhãn một mình "
                        "không đủ để loại. Kiểm từng giá trị trên dòng tick theo đúng khoảng đầu số "
                        "và bảng miễn trừ. Không loại cả dòng chỉ vì "
                        "tên trường giống ví dụ của ngoại lệ."
                        " Với dòng OCR đánh dấu tick/cross, đối chiếu mỗi loại với chính dòng tick "
                        "chứa dữ liệu. Nếu tệp đã đọc được hộ chiếu từ một chữ cái và nhóm chữ số, "
                        "kiểm đúng loại theo nhãn trường; chỉ thêm định danh số khi có một giá trị "
                        "riêng, đầy đủ và còn hiệu lực."
                    )
                elif versioned:
                    history.system_prompt += (
                        " Dùng select_versions để trích từng nhóm, loại và ngày có nhãn, loại bản "
                        "không hợp lệ và ghi cả cây đích cùng báo cáo. Lấy categories và template "
                        "từ quy định, cutoffs từ bảng mốc, kiểm tra các ngoại lệ bằng ảnh. "
                        "Kiểm review_unparsed và sửa quy tắc khi cần. Dấu bị gạch hoặc đánh chéo "
                        "không có hiệu lực dù OCR đọc được chữ. Không đưa vào omit hay danh sách "
                        "giữ lại chỉ vì có dòng bị gạch. Soát dấu được chọn từng ảnh theo đường dẫn."
                        " Phân biệt bản được sao chép và ngoại lệ chỉ giữ ở nguồn. Xác định ý nghĩa "
                        "mỗi khóa JSON từ quy định trước khi lập danh sách, không suy từ tên khóa."
                    )
                else:
                    history.system_prompt += (
                        " Dùng restore_layers để dựng cây từ đúng một bản toàn phần và chuỗi tăng dần. "
                        "Xem các ảnh ghép trong sheets để đối chiếu tình trạng từng gói trước khi chọn."
                        if layered_tar
                        else " Khi đã phân loại xong, dùng save_copies để ghi ngay báo cáo và mọi bản sao "
                        "bằng danh sách source, target. Không cần viết lệnh sao chép từng tệp."
                    )
                    if tree.archive_manifest:
                        history.system_prompt += (
                            " archive_timeline sắp GIẢM dần [ngày ISO,tệp,cha] từ bảng kê. null là "
                            "không có cha, ? là cha không có trong bảng. Xác định mốc yêu cầu, "
                            "chọn bản toàn phần mới nhất hợp lệ không sau mốc. Đình chỉ hoặc lỗi "
                            "ở một bản gia tăng chỉ chặn chính nó và hậu duệ, KHÔNG làm mất hiệu "
                            "lực bản cha. Bản toàn phần đứng một mình vẫn khôi phục được với "
                            "không có bản gia tăng. Xét sha256_mismatch độc lập trên mọi chuỗi thuộc phạm vi "
                            "kiểm, kể cả chuỗi cũ. Tách danh sách thư mục bị từ chối khỏi directories. "
                            "Dùng restore_layers với cutoff và blocked theo ảnh. Công cụ tự chọn "
                            "chuỗi, tính tên tệp sai checksum tới mốc và xác minh cây. Không giải nén tay."
                        )
    if tree.plan_writer in SKILLS:
        history.system_prompt += " " + SKILLS[tree.plan_writer].prepare
        run.context.metadata["operation_skill"] = tree.plan_writer
    history.messages[0]["content"] = history.system_prompt
