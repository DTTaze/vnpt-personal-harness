"""Guide the model through observed web sources and scoped writes."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.agent.settings import SERVICE_OUTPUT_RESERVE_SECONDS
from personal_harness.agent.turns.prompts import (
    WEB_RECORD_BATCH_PROMPT,
    WEB_STATE_PROMPT,
    WEB_WORKFLOW_PROMPT,
)

from .evidence.reconciliation_sources import ReconciliationSources
from .evidence.sources import observed_post_forms

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def add_web_guidance(run: RunState, turn: TurnState) -> None:
    task = run.task
    web = run.web
    if task.web_task.enabled and (turn.remaining <= 5 or turn.seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
        turn.reminders.append(
            "Chốt các thao tác và tệp từ dữ liệu đã kiểm tra trong container. "
            "Dùng danh sách đầy đủ để phát hiện mã thiếu, và đọc lại trạng thái sau xác nhận."
        )
    if (
        task.web_task.enabled
        and task.web_task.service_write
        and (
            turn.index % 4 == 0
            or turn.write_due
            or turn.web_write_review
            or task.web_task.reconcile_xml
            and turn.app_state_pending
        )
    ):
        if forms := observed_post_forms(web.sources):
            form_hint = (
                "Với form soạn thư trên trang danh sách, dùng chính page_url của trang chứa form "
                "và điền mã thư gốc vào trường trả lời. "
                if task.web_task.reconcile_xml
                else ""
            )
            turn.reminders.append(
                "Các mẫu form POST đã thấy nằm tại các trang dưới đây. Dùng form có đúng trường "
                "cho từng thao tác và trang đã tải tương ứng từng bản ghi. Đối chiếu tên nút "
                "và tiêu đề đã đọc. Dùng page_url để mở form, form_url là đích POST. "
                + form_hint
                + json.dumps(forms, ensure_ascii=False)
            )
        if any(check.get("entry_count") == 0 for check in run.context.metadata.get("output_checks", ())):
            turn.reminders.append(
                "Báo cáo đã lưu hiện có 0 mục. Đối chiếu tập yêu cầu thuộc phạm vi với phép nối nguồn. "
                "Nếu có yêu cầu cần xử lý, ghi lại báo cáo khi đã xác minh từng mục."
            )
    if task.web_task.enabled and run.context.metadata.get("service_write_responses") and turn.index > 1:
        turn.reminders.append(
            "Một hoặc nhiều thao tác ghi đã nhận phản hồi. Đọc trạng thái lưu, dùng lại ID hoặc thư đã gửi "
            "và chỉ thực hiện các thao tác còn thiếu."
        )
    if web.plan_path and task.web_task.verify_plan:
        turn.reminders.append(
            f"Kế hoạch đã lưu ở {web.plan_path}. Dùng nguyên giá trị đã đối chiếu trong kế hoạch khi gửi. "
            "Nếu phát hiện mâu thuẫn, tính lại các mục chưa gửi trước khi cập nhật."
        )
    if turn.planned_web_build:
        turn.reminders.append(
            "Chạy build_json cho kế hoạch vừa duyệt. Biến plan đã chứa các thao tác và giá trị đã lưu. "
            "Gán result đúng cấu trúc báo cáo theo đề ngay trong script. Dùng một lô thực hiện các "
            "thao tác đã đối chiếu. Với chứng từ có dòng chi tiết, lấy page['url'] của trang trả về "
            "sau submit_form. Tìm form POST thêm dòng trong page['forms'], áp từng dòng đã tính, "
            "rồi GET kiểm đủ mã, số lượng, đơn giá và tổng tiền trước khi gửi thư. Nếu chưa biết "
            "form chi tiết, in form đã quan sát và kiểm tiếp trước khi báo hoàn tất."
        )
    if turn.mail_plan_due:
        turn.reminders.append(
            "Chốt kế hoạch từ các thư, bảng và tệp đã đọc. Đối chiếu từng người gửi với dữ liệu đã lưu "
            "và ghi một lần bằng record_web_plan, gồm các thao tác đã tính và căn cứ loại. "
            "Nếu còn thiếu dữ kiện, ghi mục cùng nguồn cần kiểm vào pending. "
            "Chỉ ghi lên ứng dụng khi đã kiểm xong."
        )
    if turn.repair_mail_plan:
        turn.reminders.append(
            "Sửa đúng các mục được công cụ báo. Giữ các giá trị và thao tác đã kiểm. "
            "Với thư có mã trả lời khác, đọc nội dung thư mới nhất để tính lại nếu yêu cầu đã đổi. "
            "Ghi lại kế hoạch bằng record_web_plan ngay trước khi thực thi."
        )
    if turn.web_record_build_due:
        sources = ReconciliationSources.from_observations(web)
        if sources.can_build_report:
            turn.reminders.append(
                f"Đọc source_data['purchase_orders'] đã nạp từ chỉ mục PDF {sources.pdf_index}. "
                "Lấy mã số thuế từ sellers và số lượng, đơn giá, thành tiền từ items. "
                "Nếu ô OCR còn thiếu, in tên tệp và trường cần kiểm."
            )
        if sources.invoice_batches:
            turn.reminders.append(
                "Script build_json có sẵn source_data['invoices']. Lấy khóa sổ từ "
                "(i['seller']['mst'], i['header']['khhdon'], i['header']['shdon']) "
                "và tổng hóa đơn từ int(i['payment']['tgtttbso']). Gán toàn bộ báo cáo vào result."
            )
        turn.reminders.append(
            "Tính và lưu JSON từ các lô đã lưu. Dùng load_web_records theo các đường dẫn dưới đây, "
            "đối chiếu khóa nối và phạm vi trước khi áp công thức. Khi lỗi phép nối, báo khóa nguồn "
            "còn thiếu thay vì gán trạng thái mặc định. Chỉ gửi hoặc đóng bản ghi đã đủ căn cứ. "
            + json.dumps(list(web.record_batches.values())[-5:], ensure_ascii=False)
        )
    if turn.reconciliation_rules_due:
        turn.reminders.append(
            "Gọi build_reconciliation_report với đúng mã lý do và thứ tự ưu tiên từ quy chế. "
            "seller_mismatch là sai mã thuế người bán. zero_remaining là số dư bằng 0. "
            "quantity_mismatch là thực nhập ròng khác đơn hoặc hóa đơn. "
            "amount_mismatch là lệch đơn giá, tổng tiền hoặc tiền phiếu so với số dư."
        )
        if web.reconciliation_visual_orders:
            turn.reminders.append(
                "Chép dữ liệu đã chọn trên ảnh PDF vào visual_order_rows theo từng tên tệp: "
                + ", ".join(web.reconciliation_visual_orders)
                + ". "
                "Mỗi tệp là một mảng dòng có dấu ✓. Dòng người bán ghi MST rồi mã số thuế. "
                "Dòng hàng ghi mã hàng, số lượng, đơn giá, thành tiền cách nhau bằng khoảng trắng. "
                "Bỏ dòng dấu X. So ba số với ảnh trước khi gửi."
            )
        else:
            turn.reminders.append("Chỉ truyền rules. Các dòng được chọn trong PDF đã có trong chỉ mục.")
    if turn.reconciliation_repair and not turn.reconciliation_rules_due:
        turn.reminders.append(
            "Cần sửa cấu trúc của báo cáo đã lưu trước khi ghi tiếp lên ứng dụng. Dùng build_json nạp "
            "báo cáo hiện tại, sửa các trường sai theo mẫu đề và kiểm tập mã còn chờ. Giữ số liệu đã đối soát. "
            + json.dumps(run.outputs.output_issues, ensure_ascii=False)
        )
    if run.outputs.package_names and not turn.verified_outputs:
        entries = ", ".join(f"{code} → {name}" for code, name in sorted(run.outputs.package_names)[:24])
        turn.reminders.append(
            f"Tên nộp đã đọc từ danh mục cho {task.web_task.package_path} gồm {entries}. "
            "Dùng mã loại khi báo cáo cần mã và tên nộp đúng chính tả khi sao chép. "
            "Đối chiếu thời hạn và tiêu chuẩn trước khi chọn tệp nguồn cho từng mục."
        )


def prepare_stock_draft(run: RunState, turn: TurnState) -> None:
    tree = run.tree
    if turn.stock_draft_due:
        turn.reminders.append(
            f"Đã có bản tính tại {run.web.recent_web_json}. Dùng build_json ngay để nạp tệp này và gán result theo "
            "cấu trúc đề. Nếu form đã rõ, dùng cùng script để đọc lại các phiếu của đúng kho và biên bản, "
            "lập kế hoạch đầy đủ cho các dòng còn thiếu, gửi một lần và đọc lại số lượng đã lưu. "
            "Nếu còn thiếu căn cứ để gửi, ghi phần báo cáo đã kiểm rồi dùng update_web_state cho phần "
            "còn thiếu. Không lặp script chỉ tính lại và ghi vào /tmp."
        )
    elif turn.service_report_due and run.task.web_task.enabled:
        turn.reminders.append(
            "Chuyển sang lưu kết quả. Thực thi các thay đổi đã tính bằng submit_web_form hoặc submit_web_json, "
            "hoặc dùng build_json để thực hiện lô, đọc lại trạng thái và ghi báo cáo trong một script. "
            "Chỉ gọi write_outputs khi lệnh sẽ ghi và đối soát tệp đích."
        )
        if run.task.web_task.record_batch:
            turn.reminders.append(
                "Dùng các lược đồ và lô đã đọc để chạy ngay một script đọc trạng thái hiện tại, "
                "gửi phần đã đủ căn cứ mà còn thiếu, GET đối soát và lưu JSON từ kết quả. "
                "Chỉ khảo sát thêm trường còn thiếu làm thay đổi kết quả hoặc chặn thao tác ghi."
            )
        if run.web.recent_web_json:
            turn.reminders.append(
                f"Kiểm tra JSON tạm tại {run.web.recent_web_json}. "
                "Đọc tệp, đối chiếu tập mã và các trường với đề, rồi ghi phần đã xác minh bằng build_json. "
                "Gộp các thao tác dịch vụ đã xác minh vào cùng script khi lược đồ form đã rõ."
            )
        if turn.web_json_due:
            if turn.stock_report_due:
                turn.reminders.append(
                    "Dùng build_json để GET các phiếu đã lưu cùng kho và số biên bản. Đối chiếu mã "
                    "và lượng điều chỉnh với bảng tính theo ngày chốt, rồi ghi JSON từ dữ kiện đã kiểm. "
                    "Giữ tập mã còn sai hoặc chưa lưu. Nếu form chia trang, dùng plan_filtered_form_posts "
                    "với cả tập còn thiếu trước khi gửi tiếp."
                )
            else:
                turn.reminders.append(
                    "Lưu ngay JSON từ dữ kiện đã xác nhận. Cho lần ghi này chỉ tính và ghi tệp, "
                    "để thao tác còn thiếu trên dịch vụ sang lượt công cụ riêng."
                )
    elif turn.service_report_due:
        turn.reminders.append(
            "Lượt này phải tạo tệp đích bằng write_outputs. Thực hiện các thay đổi còn thiếu và ghi báo cáo "
            "trong cùng script. Nếu các thao tác đã xong, viết tệp ngay từ kết quả đã đọc lại. "
            "Không gửi lại thao tác đã thành công."
        )
    elif tree.plan_writer == "summarize_logs" and turn.write_due:
        turn.reminders.append(
            "Gọi summarize_logs với quy tắc từ tất cả bảng đã đọc. Kiểm mọi bí danh "
            "và thay đổi có hiệu lực. Chỉ điền tên khóa theo mẫu, không tính tay."
        )
    elif tree.plan_writer == "classify_tree" and turn.write_due:
        turn.reminders.append(
            "Gọi classify_tree ngay. Chỉ trả tham số, bỏ script. Dùng đường dẫn tương đối "
            "khi tên trùng, tên ngắn khi duy nhất. "
            "Nếu quy chế yêu cầu bảng tra theo khoảng ngày, điền đủ "
            "lookup để tự tính nhóm CSV liên kết. Gán visual_labels cho mọi tên tệp còn lại "
            "từ ảnh và bảng chữ, kể cả tệp không có nhãn dùng []."
        )
    elif tree.plan_writer == "select_versions" and turn.write_due:
        turn.reminders.append(
            "Gọi select_versions ngay với quy tắc chọn bản. Không dùng tên tệp làm tiêu chí. "
            "Đưa mã nhóm và mã loại vào template theo đúng quy định, {ext} gồm dấu chấm."
        )
    elif tree.archive_manifest and turn.write_due:
        turn.reminders.append(
            "Gọi restore_layers. Đọc mốc trong phiếu, blocked gồm đúng các tên gói "
            "có dấu chéo ở cột trạng thái. Chỉ cho phép các thư mục được yêu cầu "
            "và đủ quyền sau khi áp dụng phụ lục. Đặt checksum_key theo mẫu."
        )
    elif tree.plan_writer == "restore_layers" and turn.write_due:
        turn.reminders.append(
            "Dùng restore_layers. Chỉ chọn một bản gốc mới nhất còn hợp lệ, theo các liên kết "
            "cha con tới mốc yêu cầu, dừng trước lớp lỗi. report theo đề, không gộp chuỗi cũ."
        )
    elif tree.copy_index and turn.write_due:
        turn.reminders.append(
            "Gọi save_copies ngay. report là JSON đầy đủ theo đề. files gồm mọi đường dẫn "
            f"nguồn tuyệt đối và đích tương đối dưới {run.sources.directories[0]}. Sau đó kiểm và sửa nếu cần."
            " Đọc kỹ quy định đặt tên đích, nhóm phiên bản và loại trừ. Chỉ giữ cấu trúc nguồn "
            "khi được yêu cầu. Phân biệt tệp bắt buộc giữ ở nguồn với tệp được sao chép."
        )
    elif run.task.tree_workflow and turn.write_due:
        turn.reminders.append(
            "Dùng write_outputs chạy script GHI vào /app/output ngay trong lượt này. "
            "Không dùng lượt ghi chỉ để liệt kê hay đọc. Ghi cả báo cáo và cây đích nếu có. "
            "Trạng thái đã lưu " + json.dumps(run.outputs.output_issues, ensure_ascii=False)
        )
    elif run.task.document_task.enabled and turn.write_due:
        turn.reminders.append(
            "Dùng write_outputs lưu và mở lại tệp đích trong lượt này từ dữ liệu đã xác minh."
        )


def pending_web_update_prompt(run: RunState, turn: TurnState) -> str:
    task = run.task
    base_web_prompt = WEB_RECORD_BATCH_PROMPT if task.web_task.record_batch else WEB_WORKFLOW_PROMPT
    task_requirements = run.history.system_prompt.removeprefix(base_web_prompt)
    if turn.web_state_update:
        turn.reminders.append(
            "Dùng update_web_state với report đã nạp sẵn. Nối các mục trong báo cáo với ID, "
            "trạng thái và người nhận đã lưu. Truyền script vào công cụ và dùng trực tiếp "
            "submit_form, fetch_page, load_web_records đã có trong script. "
            "Chỉ kiểm nguồn cần cho thao tác ghi. "
            + json.dumps(list(run.web.record_batches.values())[-5:], ensure_ascii=False)
        )
        if run.web.stock_forms_path:
            turn.reminders.append(
                f"Các form của đúng kho và từng trang đã lưu trong {run.web.stock_forms_path}. "
                "Dùng plan_stock_snapshot_posts từ task_web với forms_path, dict mã hàng → chênh lệch "
                "còn thiếu và count_reference là số biên bản. So với các phiếu đã ghi cùng số biên bản. "
                "Gửi từng page_url, form_url và fields công cụ trả về bằng submit_form(capture_forms=True), "
                "kiểm và xác nhận preview nếu có, rồi đọc lại phiếu."
            )
    return WEB_STATE_PROMPT + task_requirements
