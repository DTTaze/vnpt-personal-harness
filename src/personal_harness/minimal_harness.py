"""Harbor agent that plans with the model and executes inside the task container."""

import asyncio
import base64
import json
import os
import re
import shlex
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import PurePosixPath
from time import time
from types import SimpleNamespace
from urllib.parse import parse_qsl, quote, urljoin, urlsplit

from harbor.agents.agent_auth_resolution import ModelConnectionSpec, ProviderAccess
from harbor.agents.base import AgentCapabilities, BaseAgent
from harbor.agents.options import AgentOptions
from harbor.models.model_api_format import ModelApiFormat
from openai import APIConnectionError, APITimeoutError, AsyncOpenAI, InternalServerError, RateLimitError
from pydantic import Field

from .credit_ledger import (
    CREDIT_LEDGER_TOOL, apply_observed_limit, check_credit_ledger, confirmed_credit_order, credit_customer_heading,
    credit_decision_request,
    credit_ledger_inputs, credit_ledger_tool_for, credit_modal_button, credit_readback_report_script, credit_report_decision,
    customer_reference_batch,
    matches_observed_order, modal_reason_field, next_credit_order_link, observed_credit_order, observed_credit_readback, observed_order_customer,
    pending_credit_orders, pending_customer_link, positioned_credit_decision, quoted_pending_status, visible_credit_sources,
    visible_customer_limit,
)
from .desktop_correspondence import (
    case_reply_plan, check_compose_draft, closed_ticket_edit, compose_draft_matches, compose_draft_readback,
    compose_draft_regions, compose_guide, compose_parent_visible, compose_submit_action,
    correspondence_list,
    correspondence_next_action,
    correspondence_ready, correspondence_report, correspondence_report_images, correspondence_report_tool,
    correspondence_task, observed_correspondence_visits,
    observed_inbox_rows, observed_support_rows,
    preview_correspondence_draft, remember_correspondence_frames, safe_correspondence_reads, support_status_codes,
    support_close_action, support_row_saved, support_ticket_closed, visible_sent_replies,
)
from .desktop_quotations import (
    collect_quotation_evidence, observed_quotation_reply, quotation_report, quotation_report_tool,
    quotation_source_facts, quotation_task, send_quotation_reply, supplier_reply,
)
from .desktop_progress import (
    DESKTOP_PROGRESS_TOOL, approval_checkpoint_report, approval_checkpoint_script, approval_report_cleanup_script,
    approval_report_department, approval_report_readback, attempted_approval_records,
    confirmation_preview_summary, decision_panel, desktop_checkpoint_message,
    final_approval_confirmation,
    desktop_progress_message, document_text_message, fill_visible_reason_first,
    invalid_decision_control, observed_x11_option_commit, observed_x11_table_maximum, rejected_document_marks, remember_approval_detail,
    remember_confirmation_readback, remember_desktop_checkpoints,
    remember_document_text, repeated_desktop_confirmation, required_document_field, scoped_review_rows, stop_before_visible_undo,
    unverified_x11_menu_click,
    update_desktop_progress,
    uses_decision_panel, visible_balance_rows, x11_form_save_readback, x11_shell_form_edit,
)
from .document_tables import (
    confirmed_receipt_reason, filtered_purchase_table, receipt_field_update_command, receipt_name_crop,
    receipt_number_observation, receipt_payer_observation,
    receipt_payer_update_command, receipt_reason_observation,
    receipt_workbook_command, receipt_workbook_rows, receipt_workbook_scope,
)
from .file_tools import PDF_INDEX_TOOL, PDF_MATCHES_TOOL, SCREEN_DECISIONS_TOOL, SCREEN_TOOL
from .gateway_budget import estimate_tokens, shared_budget
from .payroll import payroll_workbook_command
from .remote_desktop import (
    INSPECT_LINKS_TOOL, REMOTE_SCREEN_TOOL, declared_body_enums, declared_desktop, desktop_action_arguments,
    matching_task_labels, pending_queue_action, remote_action_list, return_to_queue_after_save, same_page_controls, same_screen,
    stop_before_preview_history, visible_start_url, wrapped_record_open,
)
from .tool_runtime import (
    IMAGE_TEXT_TOOL, STOCK_REPORT_TOOL, TOOLS, WEB_FORM_TOOL, WEB_JSON_TOOL, WEB_PLAN_TOOL, WEB_ROWS_TOOL, WEB_STATE_TOOL, check_outputs,
    collect_web_pages,
    document_package_catalog, excerpt, is_web_write_attempt, json_output_requirements, json_tool_for,
    observed_table_source, output_directories, output_paths, output_writer_tool_for,
    package_output_path, package_report_code_fields, prefetch_reconciliation_json, read_web_rows,
    reconciliation_rules_tool, rules_tool_for, run_tool,
    workbook_output_requirements,
)
from .trajectory import add_step, record_usage, write_trajectory
from .web_approval import APPROVAL_TOOL, approval_scope, filing_deadlines, reimbursement_checks, run_approval
from .web_orders import ORDER_PROMPT, order_scope, order_tool_for, prepare_orders, run_orders
from .web_promotions import (
    DISCOUNT_CHECKS, DISCOUNT_PROMPT, DISCOUNT_TOOL, discount_policy, discount_scope, run_discounts,
)
from .web_refunds import REFUND_PROMPT, REFUND_TOOL, refund_policy, refund_scope, run_refunds
from .web_warranties import WARRANTY_PROMPT, WARRANTY_TOOL, run_warranties, warranty_scope
from .web_tenders import TENDER_PROMPT, TENDER_TOOL, prepare_tender, run_tenders, tender_scope
from .tree_index import (RESTORE_DENIAL_KEYS, absent_optional_config_files, check_config_assignments, check_config_changes, check_report_overlap,
                         config_assignment_candidates, config_review, config_root, copy_command, copy_tool, prepare_tree,
                         source_roots, temporary_restore_denials)
from .version_selection import forbidden_statuses, version_tool
from .tree_classification import classification_tool, incomplete_labels, supplement_labels, validate_direct_labels
from .operation_skills import SKILLS, VerifiedPlan, complete_plan, duplicate_field, tree_intent, tree_writer
from .log_events import apply_maintenance, apply_transcribed_aliases, explicit_level, log_tool, log_command, maintenance_updates


MAX_TURNS = 16
TIME_BUDGET_SECONDS = 600
TIMEOUT_CLEANUP_SECONDS = 5
MODEL_REQUEST_TIMEOUT_SECONDS = 60
RECOVERY_REQUEST_TIMEOUT_SECONDS = 40
SERVICE_OUTPUT_RESERVE_SECONDS = 130
MAIL_PLAN_RESERVE_SECONDS = 225
TOOL_CONTEXT_CHARS = 24_000
WORKBOOK_TOOL_CONTEXT_CHARS = 12_000
WEB_TOOL_CONTEXT_CHARS = 16_000
WEB_SCRIPT_CONTEXT_CHARS = 10_000
REMOTE_TOOL_CONTEXT_CHARS = 12_000
REMOTE_NO_CHANGE = (
    "Ảnh sau thao tác vẫn ở cùng màn hình. Kiểm tra lại địa chỉ, tiêu đề và đúng vị trí điều khiển. "
    "Nếu vừa đọc xong tệp mở trong cùng tab, dùng {\"type\":\"back\"} để trở lại trang trước. "
    "Nếu tệp mở ở tab riêng, dùng switch_tab để về tab ứng dụng đã thấy. "
    "Nếu bấm vào vùng không tác dụng, thử click_label với nhãn duy nhất hoặc phóng to vùng cần tìm. "
    "Đọc lại kết quả trước khi gửi hoặc lưu thêm lần nữa."
)
GATEWAY_RETRIES = 2
THINKING_MODELS = {"v-flash", "v-swift"}
FLASH_MODEL = "vnptai-hackathon-2026/v-flash"
SWIFT_MODEL = "vnptai-hackathon-2026/v-swift"
PRO_MODEL = "vnptai-hackathon-2026/v-pro"
VNPT_MODELS = {FLASH_MODEL, SWIFT_MODEL, PRO_MODEL}
SYSTEM_PROMPT = (
    "Thực hiện đề trong container bằng dữ liệu và dịch vụ nhiệm vụ cấp. Không đọc bộ chấm hoặc lời giải mẫu. "
    "Xác định tất cả tệp đích, định dạng, thao tác trên dịch vụ và tiêu chí kiểm tra. "
    "Khảo sát ngắn: gọi các công cụ đọc nguồn độc lập cùng lượt, kiểm tra tên tệp, sheet, cột, link và form. "
    "Đọc đủ tài liệu quy ước; mở PDF lần đầu bằng read_document với max_pages=4 và OCR tắt. "
    "Chỉ bật OCR nếu thiếu lớp chữ. Khi có next_args, chép từng trường của nó vào lần gọi tiếp theo cùng path. "
    "Khi đề cho bảng mã, "
    "dùng read_text với encodings để so mẫu ngay cho mọi tệp nguồn, rồi kiểm bảng mã đã chọn trên toàn tệp; "
    "nếu phải dùng bảng ánh xạ riêng, trích bằng pdftotext -layout. Nhiều tệp có thể dùng chung một bảng mã. "
    "Khớp chuỗi byte dài trước và giữ số dòng gốc. Khi đã có bảng ánh xạ và quy tắc, chạy script "
    "chuyển đổi end-to-end trên toàn bộ tệp, ghi đầu ra và đối chiếu tổng số dòng đầu vào, hợp lệ và bị loại. "
    "Dùng view_image trước với ảnh có bảng, chữ viết tay hoặc dấu chọn. Dùng OCR để đối chiếu, chọn vùng theo "
    "kích thước ảnh khi cần. Với PDF có dấu chọn hoặc dấu mộc, dùng view_image và chỉ rõ số trang. "
    "Nếu chữ nhỏ hoặc mờ, lấy một nhóm vùng gồm tiêu đề, dòng cần đọc và tổng; "
    "đối chiếu cột số bằng phép tính từ các cột liên quan khi có. Nếu tăng tương phản chưa đủ, thử lọc nền cục bộ. "
    "Khi đọc nhiều ảnh hoặc trang dạng ảnh, xem từng nhóm tối đa bốn ảnh. Ghi ngay các dòng đã đọc vào tệp tạm "
    "có tên nguồn và số dòng, giữ riêng từng cột, rồi mở nhóm tiếp theo. "
    "Đọc lại vùng còn nghi ngờ và làm phép tính trên dữ liệu đã ghi. "
    "Dùng read_web lấy các trang liên quan theo nhóm, truyền cookie_file trong đề. "
    "Tải link đính kèm bằng read_web(download=true) và đọc file_path. Đọc form và các trường bắt buộc "
    "trước khi cập nhật; chỉ gửi thao tác được yêu cầu. Với curl, truyền nội dung file cookie một dòng bằng "
    "header Cookie, không in cookie. Sau khi gửi, GET lại trạng thái thật và kiểm số bản ghi đã cập nhật. "
    "Nếu bảng trống hoặc chỉ có khung động, dùng read_web(download=true) cho JavaScript cùng origin mà "
    "trang dẫn để tìm các yêu cầu giao diện thực sự gửi nếu chưa có script_files. Dùng dòng gợi ý để đọc "
    "đúng đoạn gọi và thân yêu cầu, dùng GET mẫu để xác nhận lược đồ. Với form HTML, đọc action, trường ẩn và tên input "
    "chính xác của từng dòng. Dùng submit_form cho form POST đã xác nhận để giữ trường ẩn. "
    "fetch_page trả dict có các khóa text, forms và tables. "
    "Khi đã biết mã và cách mở chi tiết, lấy thẳng các bản ghi đó. "
    "Nếu phải tìm qua danh sách, dùng bộ lọc thật hoặc đi hết phân trang trong phạm vi cần dùng. "
    "Một URL phỏng đoán trả 404 chưa xác nhận bản ghi không tồn tại. Đối chiếu đường dẫn giao diện "
    "và dùng fetch_json_pages khi lược đồ cho biết trường con trỏ trang. "
    "Với cập nhật theo lô, lập danh sách khớp duy nhất và các giá trị trước/sau từ nguồn, kiểm danh sách "
    "trước khi gửi, rồi đọc lại từng mục sau khi lưu. Giữ khóa của từng chứng từ cùng mọi dòng thuộc về nó "
    "khi nối với dữ liệu ứng dụng. Lọc và tính theo từng dòng bằng script, ghi kế hoạch đã tính vào /tmp. "
    "Đọc lại chính tệp kế hoạch để gửi thay đổi và lập báo cáo, tránh gõ lại số đã tính. "
    "Với nhiều chứng từ, kiểm từng chứng từ đều có kết quả xử lý trong kế hoạch. "
    "Nếu đề yêu cầu ghi lý do, nêu đầy đủ điều kiện thực tế và chứng từ làm căn cứ. "
    "Kiểm tra giới hạn và công thức từng dòng trước khi gửi, dừng mục đó nếu một bất biến không đúng. "
    "Nếu tài liệu đã đọc đủ trang và quy định rõ, áp dụng phần đã nêu; chỉ đọc lại khi có dấu hiệu thiếu trang, "
    "lỗi trích xuất hoặc thông tin mâu thuẫn cụ thể. Số mục nhảy cóc trong bản đủ trang không tự nó là dấu hiệu "
    "thiếu văn bản. Không suy diễn ngoại lệ hay mã chưa được nêu. "
    "Nếu lần ghi lỗi hoặc hết giờ, đọc trạng thái trước khi thử lại để tránh gửi trùng. "
    "Các hàm web lưu phản hồi POST giống hệt trong lượt. Chỉ cho phép gửi lặp khi trạng thái đã đọc lại và đề yêu cầu. "
    "Khi có lược đồ và vài mẫu, chạy script đầy đủ ngay, có import, ghi các tệp đích và mở lại để đối soát. "
    "Với bài nhiều bước, lưu script có thể chạy lại trong /tmp, triển khai và ghi sớm phần đã xác minh. "
    "Khi có bài toán xếp lịch hoặc phân bổ nhỏ, liệt kê phương án hợp lệ theo từng mục, thử các tổ hợp "
    "bằng script, rồi kiểm tra ràng buộc và tiêu chí tối ưu trước khi cập nhật dịch vụ. "
    "Dùng build_json khi đã sẵn sàng ghi JSON và gán biến result; dùng run_shell cho thăm dò hoặc tệp khác. "
    "Trong build_json dùng load_page(url) cho bảng đã tải, dùng fetch_page(url) để kiểm tra trạng thái mới; "
    "các hàm dùng cookie theo origin của bảng đã biết. Ưu tiên thư viện chuẩn hoặc phụ thuộc đã có trong container. "
    "Với giao dịch và các bản ghi liên quan, nối đủ dữ liệu bằng khóa gốc rồi áp dụng điều kiện của từng kết quả. "
    "Phân kỳ từng sự kiện theo quy ước trước khi lọc kỳ báo cáo. Một sự kiện thuộc kỳ báo cáo có thể tham chiếu "
    "bản ghi gốc từ kỳ khác; khi tính tổng theo kỳ, giữ bảng tra cứu gốc đủ phạm vi và đối soát các nhóm này. "
    "Dùng ngày hoặc thời điểm đúng theo ranh giới quy định. Lưu dữ liệu thô ở /tmp, chỉ in số dòng, mẫu ngắn "
    "hoặc số liệu kiểm tra. Đọc lỗi và sửa nguyên nhân trước lần gọi mới. "
    "Chỉ kết thúc sau khi kiểm tra đủ mọi tệp và trạng thái dịch vụ theo đề."
)
WEB_WORKFLOW_PROMPT = (
    "Thực hiện đề bằng tệp và giao diện dịch vụ nhiệm vụ cấp. Không đọc bộ chấm hoặc lời giải mẫu. "
    "Giữ cookie trong container và chỉ truyền cho "
    "origin đã quan sát. Dùng trang đã mở, URL liên kết, form và API được JavaScript thực sự gọi. GET dùng cho "
    "trang đọc, POST dùng cho action ghi xác định từ form hoặc mã giao diện. Trong lô đọc đầu, mở trang chứa "
    "form ghi qua liên kết đã thấy để biết action và tên trường cùng lúc với khảo sát dữ liệu. "
    "Với JavaScript, đối chiếu actions và dòng mã đã thấy trước khi POST. Nếu giao diện dùng một thao tác tạo "
    "bản ghi và một thao tác thêm từng dòng, thực hiện đúng hai bước. Chỉ gửi những trường mà mã giao diện truyền. "
    "Đọc lược đồ và vài bản ghi thật. "
    "Với trang chi tiết có definitions, lấy ngày, trạng thái và mã bằng cặp nhãn–giá trị. "
    "Chú giải ở cuối trang chỉ dùng để hiểu mã trạng thái. SKU và các dòng chi tiết lấy từ hàng của bảng đã quan sát. "
    "Ở bảng dài, dùng data_path/row_links hoặc JSON đầy đủ để lấy mọi bản ghi trong phạm vi, đi hết phân trang nếu có. "
    "Với bảng HTML có liên kết chi tiết, dùng read_web_rows với data_path và bảng đã thấy để mở cả lô hàng liên quan. "
    "Khi chỉ xử lý một ngày, dùng cell_prefix theo cột và định dạng ngày đã thấy để lấy các dòng trong ngày đó. "
    "Nếu đã có inbox_batch, dùng json.load để đọc toàn bộ danh sách tại inbox_batch.batch_index.path "
    "trong một script. Mỗi mục đã có URL, đường dẫn trang đã lưu và tệp đính kèm. "
    "Nếu inbox_batch có attachment_index.path, json.load trả list các trang. "
    "Mỗi trang có url, attachments và thông tin PDF trong attachments[].pdf_record "
    "gồm pages, text và marked_rows. Nếu index_pdfs trả attachment_index, dùng theo cùng định dạng. "
    "Văn bản từ tệp ảnh đính kèm nằm trong attachments[].image_record.text khi OCR đã đọc được. "
    "Nếu ảnh có các dòng được đánh dấu, xem cả image_record.marked_rows và xác minh vùng còn mơ hồ. "
    "Hàng của tệp CSV hoặc TSV nhỏ nằm trong attachments[].table_record.rows khi đã đọc được UTF-8. "
    "Nếu attachment_index có mail_timeline.path, đọc dict theo địa chỉ người gửi với các thư xếp từ cũ đến mới. "
    "Mỗi thư có id, subject, received_at, trang đã lưu và tệp đính kèm. Dùng bảng liên hệ nếu một khách có nhiều địa chỉ. "
    "mail_timeline.evidence_path là JSONL gọn gồm thân thư, dấu chọn gắn với hàng nguồn và dữ liệu CSV. "
    "selected_preview là phần xem nhanh các dòng có dấu chọn kèm mã thư và tên gốc; dùng tệp JSONL để lấy đủ. "
    "Dùng một script đọc từng dòng bằng json.loads, nối theo sender/id/received_at và đối chiếu các hàng có dấu. "
    "Dùng chỉ mục đầy đủ cho dữ liệu ngoài hàng đánh dấu hoặc tài liệu chưa có hàng nhận dạng. "
    "Dùng mã thư có thật trong bảng hộp thư và filename hoặc file_path trong attachments cùng thư làm khóa nối. "
    "Dùng một script để lọc các thư và chọn dòng đánh dấu, kể cả khi tên tệp giống nhau. "
    "Chỉ mục lô là mảng JSON của các trang đã lưu. Duyệt trực tiếp json.load(tệp) hoặc dùng load_web_batch. "
    "Trong read_web_rows, dùng chỉ mục lô đã nạp để chọn vị trí từ 0 trong mảng đó. "
    "Với nhóm nhỏ đã lập chỉ mục đính kèm, dùng mail_evidence trong kết quả để đọc thân thư và hàng có dấu. "
    "Dùng data_path của trang có bảng khi cần đọc lại trạng thái dịch vụ. "
    "Nếu inbox_batch có pdf_index, dùng tên tệp trong attachments.file_path làm khóa chỉ mục. "
    "Khi tên bị đổi vì trùng hoặc không hợp lệ, lấy tên gốc từ attachments.filename của cùng mục. "
    "Đọc đủ các trang trong chỉ mục PDF trước khi kết luận tài liệu không có điều kiện có thể đổi quyết định. "
    "In số lượng và tập mã cần xử lý trước khi mở chi tiết. Gộp đọc các chi tiết bằng script, nối theo mã gốc và "
    "ghi dữ liệu về /tmp; kết quả mẫu chỉ để nhận lược đồ. Giữ đúng liên kết thư gốc với tệp tải. "
    "Với trang thư, read_web(download_attachments=true) tải liên kết tệp đã thấy; đường dẫn và tên tệp nằm trong attachments. "
    "Nếu trang JSON chỉ có tên tệp, dùng attachment_template từ URL tải đã thấy, với phần tên là {filename}. "
    "Trong một read_web, mở tối đa 32 trang chi tiết đã chọn cùng origin, gồm cả trang không cần tải tệp. "
    "Sau lượt đọc nhiều trang, dùng load_web_records(batch_index.path) trong build_json để lấy các trang theo URL. "
    "fields là dict từ cặp nhãn–giá trị đã thấy, tables chứa tất cả hàng. Kiểm tên nhãn trên trang mẫu. "
    "Nối theo khóa gốc và kiểm khóa bị thiếu trước khi tính. Khi chưa nối được ngày hoặc trạng thái, "
    "kiểm trang nguồn trước khi áp giá trị mặc định. Chỉ chép tay những trường còn cần xem ảnh. "
    "Tệp tải nằm chung ở thư mục của lượt tải, có ánh xạ đến từng trang. Sau khi gom đủ PDF, lập chỉ mục trên "
    "pdf_batch.directory từ lượt tải. Các lượt chỉ đọc trang HTML tạo thư mục riêng. "
    "Nếu đã tải qua nhiều lượt, gom bản sao PDF vào một thư mục tạm với tên duy nhất trước khi lập chỉ mục. "
    "Với nhiều PDF cùng thư mục, dùng index_pdfs để đọc toàn bộ nhóm và tìm trang chứa từ khóa, rồi lọc index_path "
    "bằng script. Trong index_path, documents là dict theo tên tệp, có sample, hits và pages. Đọc text của các trang "
    "đã lập chỉ mục cho mọi tệp ứng viên trong một script, rồi mở lại riêng trang có dữ kiện mơ hồ. "
    "Dùng json, csv, datetime và openpyxl từ read_table trong script. Đọc PDF bằng công cụ PDF sẵn có của harness. "
    "Nếu workbook đã có snapshot_path, dùng sheets[tên sheet][0] cho hàng tiêu đề và sheets[tên sheet][1:] "
    "cho các hàng dữ liệu khi tiêu đề ở hàng đầu. Mỗi hàng là list giá trị theo thứ tự cột. "
    "Kiểm tập khóa khớp sau phép nối. Khi thiếu giá trị bắt buộc, đối chiếu lại bảng nguồn trước khi tính hoặc ghi. "
    "Nếu phần nguồn đã đọc có index_path của thư mục này, dùng chỉ mục đó để phân loại trước. "
    "Trong index_path, documents[tên tệp].marked_pages có số trang và rows. Dùng dòng có mark=selected. "
    "Nếu marked_files bao phủ đủ tệp thì dùng các dòng này trong script; chỉ mở ảnh cho mã hoặc số còn mơ hồ. "
    "Khi cần kiểm dấu ✓/✗, đặt visual_check=true và terms là nhãn các dòng cần đọc. Nếu index_pdfs trả ảnh "
    "đánh số, đối chiếu và ghi lại mã theo panels ngay. Dùng view_pdf_matches cho phần còn thiếu. Bỏ files để chụp "
    "từng lô tám tệp và đi hết bằng next_start. Sau đó dùng "
    "view_image cho các tệp chưa khớp, tối đa bốn ảnh mỗi lượt. Ghi lại dữ liệu "
    "đã đọc theo đường dẫn và số trang. Khi chọn tệp theo danh mục, lập bảng ứng viên theo loại từ tiêu đề, "
    "rồi đọc các trang điều kiện và ngày hiệu lực của từng ứng viên. Giữ bản trùng và tệp ngoài phạm vi trong ghi chép, "
    "chỉ đưa tệp đã đủ điều kiện vào cây đích với tên theo đề. Dùng mã loại từ danh mục cho trường yêu cầu mã "
    "và dùng tên tệp gốc cho trường yêu cầu đối chiếu tệp. Với tên nộp đọc từ bảng scan, chép nguyên văn từ ảnh, "
    "gồm cả số đầu, dấu gạch dưới và phần mở rộng. Dùng đúng phiên bản hoặc thông báo hiệu lực mới nhất. "
    "Đọc hết chính sách, ưu tiên lớp chữ, dùng ảnh/OCR nếu là bản scan. Lập bảng quy tắc, kiểm đủ điều kiện có "
    "độ ưu tiên cao hơn trước khi chốt mã lý do. Khách tự tính số, dữ liệu cũ và giá trị gợi ý chỉ là nguồn đối chiếu. "
    "Với điều kiện theo từng bản ghi hoặc dòng hàng, nối các bảng theo mã nguồn và giữ riêng dữ kiện của mỗi mục. "
    "Đối chiếu cột trong tables[].rows để tính tập hợp dòng còn lại sau mỗi điều kiện, rồi dùng tập đó để tính tiền. "
    "Tính theo các dòng và khóa nguồn bằng script. Đối chiếu tập mã trong kế hoạch với danh sách đủ trong phạm vi. "
    "Với bản ghi độc lập, thực hiện sớm theo nhóm đã đủ căn cứ. Trước cập nhật kiểm người nhận, mã gốc, số lượng, "
    "số tiền và điều kiện riêng của từng thao tác. Tách điều kiện lập chứng từ, gửi thư và đóng yêu cầu. "
    "Chỉ làm bước tùy chọn sau các thao tác và báo cáo bắt buộc. "
    "Một thư hỏi thông tin không mặc nhiên yêu cầu tổng tiền hoặc chốt giao dịch. Đối chiếu thư mới nhất với chuỗi thư gốc "
    "và chỉ gửi khi khớp điều kiện trả lời trong đề. Khi đề xử lý theo khách, nhóm thư theo khách và nối theo thời điểm. "
    "Ghi yêu cầu hiệu lực sau khi đã xét thư sửa, hủy hoặc chuyển sang báo giá, rồi chốt tập khách lập đơn và tập khách "
    "gửi thư riêng. Thư cũ cùng chuỗi là căn cứ để tra lại dòng hàng. Lập đúng một lần cho mỗi bản ghi yêu cầu. "
    "Với thao tác không thể sửa lại, đối chiếu mọi nguồn có thể làm đổi quyết định trước khi ghi. "
    "Khi ảnh có dòng được chọn hoặc gạch bỏ, xem trực tiếp ô đánh dấu trước khi dùng số liệu từ OCR. "
    "Nếu bản ghi mới đã có nhưng thiếu dòng, đọc lại rồi bổ sung vào đúng bản ghi đó. Chỉ hủy hoặc xóa khi "
    "đề hoặc quy chế được cấp yêu cầu thao tác ấy. "
    "Với một form, dùng submit_web_form để giữ cookie và trường ẩn. Trong script dùng hàm Python submit_form. "
    "Với trường chọn, đọc options của từng bản ghi từ form hiện tại và chọn đúng value. "
    "Với một thao tác API đã thấy trong JavaScript, dùng submit_web_json với URL và body đúng lược đồ. "
    "Tạo bản ghi một lần, lấy ID từ JSON trả về và dùng ID đó để thêm dòng liên quan. "
    "Với nhiều thao tác, dùng các hàm web từ build_json hoặc từ helper trong run_shell. Đặt operation_key ổn định "
    "theo bản ghi và thao tác. Ghi ngay mã trả về cho từng lần tạo hoặc gửi. Khi sửa script, tiếp tục từ mã đã lưu, "
    "không chạy lại phần tạo hoặc gửi đã có phản hồi. Khi POST trả tệp phản hồi có form cho dòng phụ, dùng luôn "
    "URL và action đã trả về. Với nhiều form dùng các lời gọi cùng lượt hoặc vòng lặp trong script. "
    "Nếu ứng dụng báo từ chối toàn bộ thay đổi, đọc lại trạng thái để xác nhận. Khi đã xác nhận chưa ghi gì, "
    "sửa dữ liệu theo form hiện tại và dùng operation_key mới cho lần gửi đã sửa. "
    "Sau POST, đọc cả nội dung và form trả về. Trang yêu cầu xác nhận là một bước trung gian. Nếu có confirmation, "
    "đối chiếu preview với kế hoạch, rồi gửi đúng page_url, form_url, captured_page và fields trả về, dùng "
    "operation_key khác bước đầu. Form chỉ có trường ẩn thì gửi fields={} để giữ giá trị mà ứng dụng cấp. "
    "Trong script đặt capture_forms=True ở bước đầu, bỏ preview khỏi tham số gửi xác nhận. "
    "Đọc lại từng trạng thái đã lưu và thư đã gửi qua GET. Giữ đủ số lần gửi, người nhận, mã thư được trả lời và các dòng nhãn. "
    "Ghi báo cáo từ cùng kết quả đã đối chiếu; cập nhật báo cáo trong cùng lượt công cụ với thao tác và kiểm tra. "
    "Tệp báo cáo chứa đúng định dạng và tập khóa đề nêu. Phân biệt mã loại, mã bản ghi và tên tệp. Đối chiếu riêng "
    "điều kiện đưa một mục vào từng danh sách báo cáo. Lưu dữ liệu thô trong /tmp. Chỉ kết thúc sau khi kiểm đủ "
    "mọi bản ghi, tệp nộp và trạng thái dịch vụ."
)
OUTPUT_REVIEW = (
    "Đối soát tệp đầu ra với quy ước và đặc tả đã ghi. Kiểm tra từng nhánh được nêu trong tài liệu, "
    "kể cả các trường hợp biên và bản ghi liên quan ngoài phạm vi lọc chính. "
    "Đối chiếu các trường mã hoặc enum với giá trị nguyên văn trong nguồn, kể cả hoa thường. "
    "Nếu cần sửa, chạy script hoàn chỉnh và ghi lại tệp ngay trong cùng lần gọi. "
    "Đối chiếu tất cả thao tác dịch vụ đề yêu cầu bằng trạng thái đọc lại. Chỉ kết thúc khi đã kiểm đủ."
)
WEB_STATE_PROMPT = (
    "Báo cáo đã lưu và đúng cấu trúc. Đọc báo cáo, đối chiếu tập mã với phạm vi đề và sửa mục ngoài phạm vi nếu có. "
    "Kiểm trạng thái trên ứng dụng, xác định thao tác bắt buộc nào còn thiếu. Với các mục đã đủ căn cứ, dùng "
    "submit_web_form, submit_web_json hoặc một script gộp để thực thi theo action và trường đã quan sát. "
    "Giữ cookie trong container và chỉ gửi tới origin đã quan sát. Ghi theo đúng điều kiện của từng thao tác "
    "và đọc lại trạng thái sau mỗi lô. Nếu nguồn mâu thuẫn báo cáo, đối chiếu riêng mục đó trước khi gửi. "
    "Dùng mã thư, người nhận và giá trị đã xác nhận. Kiểm mẫu trước khi chạy cả lô, rồi chỉ gửi phần còn thiếu. "
    "Nếu mọi thao tác đã hoàn tất hoặc dữ liệu dẫn đến không có thay đổi hợp lệ, xác nhận bằng dữ liệu ứng dụng."
)
WEB_RECORD_BATCH_PROMPT = (
    "Thực hiện tác vụ bằng dữ liệu và giao diện dịch vụ trong đề. Giữ nguyên nguồn. "
    "Chỉ gửi cookie cho origin của dịch vụ đã quan sát. Ưu tiên URL, action và trường từ HTML hoặc JavaScript "
    "đã đọc. Dùng read_web mở trang có form hoặc API, đọc một mẫu nhỏ để biết lược đồ rồi lập lô nguồn. "
    "Với JSON, tên trường lấy từ bản ghi thực. Với HTML, đọc tables, row_links, definitions và forms "
    "từ data_path. Khi có danh sách dài, dùng bộ lọc trên giao diện hoặc đọc hết phân trang. "
    "Dùng submit_form giữ trường ẩn. Nếu có trang xác nhận, so mã và giá trị xem trước rồi xác nhận đúng form đó. "
    "Với API JSON, chỉ gửi trường và phương thức đã thấy trong JavaScript. Dùng operation_key ổn định theo bản ghi "
    "cho các thao tác đã biết, đọc lại khi lần ghi trước chưa rõ kết quả. "
    "Dùng dialog_fields và json_writes trong actions của tệp JavaScript đã đọc nếu có. Kiểm trường có điều kiện "
    "trên giao diện và dùng route kèm phương thức đã trích để tránh đọc lại toàn bộ script. "
    "Dùng công cụ đọc tài liệu và ảnh để lấy quy chế và dữ liệu. Với bảng trên ảnh, chép mã, số liệu, dấu và ghi "
    "chú theo từng dòng. Dùng record_image_text nếu có để giữ bản chép và mở lại vùng mơ hồ. "
    "Với báo cáo JSON, truyền Python vào build_json và gán result. Có thể đọc, ghi ứng dụng, đối soát và lưu JSON "
    "ngay trong cùng script. Chỉ trả tóm tắt từ script."
)
WEB_RECORD_BATCH_GUIDANCE = (
    "Khi JSON có phân trang, dùng fetch_json_pages từ task_web với tên trường đã quan sát, hoặc read_web với "
    "pagination={rows_key,next_key,cursor_key} và mở mảng records.path. Sau khi đọc một lô, in ngay tên trường "
    "từ bản ghi mẫu trước khi viết phép nối. "
    "Sau khi read_web trả helper_dir, run_shell và write_outputs có thể import task_web. Với GET đơn lẻ "
    "dùng fetch_page hoặc fetch_json với cookie_file. Dùng json_path của trang mẫu để lấy khóa thật và tái sử dụng lô đã lưu; "
    "chỉ in số dòng, tên trường và các khóa bị thiếu. Dùng thư viện chuẩn và các hàm web có sẵn. "
    "Lập một kế hoạch theo khóa duy nhất của bản ghi, gồm giá trị hiện tại, giá trị mới và căn cứ; "
    "kiểm tập khóa đầu vào bằng tập khóa đã xử lý, kể cả các mục giữ nguyên. Nếu dùng mã của nhiều đơn vị, "
    "nối bằng mã cùng nhà cung cấp hoặc địa điểm theo quy chế. Khi đối chiếu tại ngày chốt, "
    "dùng parse_calendar_date từ task_web để đọc DD.MM.YYYY, DD/MM/YYYY và ISO; đếm riêng ngày không đọc được, "
    "xác minh phạm vi trang và ngày trước khi kết luận không có biến động. "
    "Tách tạo chứng từ, thêm dòng và đóng hồ sơ thành các thao tác riêng. Chỉ đóng khi có căn cứ theo điều kiện đóng. "
    "Kiểm đủ các ngoại lệ trước khi gửi lô. Gộp lần ghi theo lô đã xác minh và GET lại để lập danh sách giá trị đã lưu. "
    "Tạo JSON bằng chính tập giá trị trước và sau, lý do và mã đã đọc lại trong script cập nhật. Nếu một bản ghi có "
    "nhiều trường, phân loại theo đúng trường mà đề hỏi. Khi gửi lại, chỉ xử lý bản ghi thiếu."
)
X11_FORM_GUIDANCE = (
    "Với form một dòng mỗi ô, lấy tọa độ pixel gốc ở bên trong từng ô. Dùng fields của view_screen "
    "để thay toàn bộ giá trị Unicode của từng ô trong một lô. Với nhãn và ô nằm cùng dòng, đối chiếu y của dòng "
    "từ OCR rồi chọn x ở giữa ô nhập nhìn thấy. So các giá trị trên ảnh trả về với kế hoạch, "
    "sửa riêng ô sai, rồi gọi riêng view_screen để bấm Lưu. Xác nhận form đã lưu đúng giá trị hoặc mở lại để kiểm. "
    "Nếu cần thử lại, xem trạng thái hiện tại trước để tránh ghi trùng và nối vào nội dung cũ. "
    "Dùng fields để thay ô cũ. Với bàn phím, Home rồi Shift+End chọn cả dòng trong ô một dòng. "
    "Sau khi sửa bất kỳ ô nào đã lưu, bấm Lưu lần nữa và đọc lại thông báo."
)
SIGNER_REQUEST = re.compile(r"\b(?:người ký|người kí|ký công văn|chữ ký|signatory)\b", re.I)
WORKBOOK_PROMPT = (
    "Hoàn thành workbook trong container bằng đề, dữ liệu và tài liệu quy định được cấp. "
    "Chỉ đọc nguồn của nhiệm vụ. Dùng các mẫu sheet đã đọc để chọn đúng vùng dữ liệu; "
    "đọc hết bằng openpyxl trong script. Lấy vị trí theo tiêu đề thực tế, kể cả cột ngoài cùng và dòng tiêu đề phụ. "
    "Dùng phần chú giải hoặc sheet thông tin để xác định mọi mã ký hiệu. "
    "Xác nhận số hàng, vùng gộp, ô trống, kiểu ô và khóa nối bằng dữ liệu gốc. "
    "Khi có tài liệu, kiểm tra đã đọc đủ trang và chuyển từng điều khoản thành bước hoặc phép tính cụ thể. "
    "Tách danh sách ngày, tỷ lệ, ngưỡng và ngoại lệ đầy đủ từ nguồn; tính ngày và làm tròn bằng script. "
    "Khi mỗi cột là một ngày, lấy ngày từ ô tiêu đề và kiểm lại với lịch. Python date.weekday() trả 0 cho thứ Hai "
    "và 6 cho Chủ nhật; thứ Bảy và Chủ nhật là 5 và 6. Kiểm một ngày cuối tuần cùng một ngày thường nếu cách tính khác nhau. "
    "Nếu đề quy định làm tròn phần lẻ 0,5 lên, dùng Decimal với ROUND_HALF_UP hoặc phân số chính xác. "
    "Với ghi chú hoặc trạng thái tự do, dùng text_profiles để xem các cụm đã xuất hiện, số lần và dòng mẫu. "
    "Dùng embedded_notes cho các cụm nằm trong ngoặc trong cùng một ô với dữ liệu. "
    "Khi ghi chú quyết định giữ, loại hoặc điều chỉnh dòng, lập bảng phân loại theo từng ghi chú nguyên văn "
    "trong phạm vi đề. Tách câu phủ định và điều kiện đã hoặc chưa xảy ra. Khi values_partial=true hoặc có "
    "nhiều bảng trong sheet, trích lại danh sách duy nhất từ đúng cột và khoảng dòng. Kiểm mọi ghi chú "
    "không rỗng đều khớp đúng một mục của bảng phân loại trước khi cộng dồn hoặc tách dòng. In riêng cụm "
    "chưa khớp cùng số dòng nguồn để bổ sung, rồi đối chiếu tổng số dòng đã phân loại với số dòng đọc được. "
    "Chạy từng phép tính theo đúng thứ tự phụ thuộc. Với dữ liệu cập nhật theo bước, bước sau dùng giá trị mới nhất. "
    "Với tổng hợp qua nhiều nhóm hoặc bảng, kiểm khóa và số lượng bản ghi sau mỗi bước trung gian để tránh cộng thiếu hoặc trùng. "
    "Sau khảo sát ngắn, gọi write_outputs để chạy một script từ đầu vào gốc, ghi workbook đúng đường dẫn và mở lại file đã lưu. "
    "Khi đề yêu cầu cập nhật các ô hoặc một sheet của tệp đã có, mở nguồn bằng load_workbook, sửa đúng vùng đích "
    "rồi save bản sao ở đường dẫn đầu ra. Giữ thứ tự các sheet, ô, kiểu và vùng gộp ngoài phạm vi. "
    "Chỉ khởi tạo Workbook() khi đề yêu cầu tạo bảng tính mới. Mở lại tệp vừa lưu bằng load_workbook. "
    "Kiểm kiểu số và số bản ghi, đối soát mỗi nhánh quy tắc với dữ liệu thật; chỉ in các tổng, số lượng và khác biệt. "
    "Khi phát hiện lỗi, sửa script tính chính và ghi lại workbook trong cùng lượt công cụ. "
    "Dùng lại đường dẫn script đã lưu khi cần. Kết thúc khi đã kiểm đủ workbook lưu trên đĩa."
)
WORKBOOK_REVIEW = (
    "Dùng run_shell chạy kiểm tra độc lập, đọc nguồn và workbook đích đã lưu. "
    "Với mỗi quy tắc thay đổi kết quả, chọn một bản ghi mà quy tắc đó tác động và so giá trị đã lưu với phép tính độc lập. "
    "Kiểm riêng các thuộc tính có thể cùng đúng, như ngày đặc biệt và thứ trong tuần. Kiểm các nhóm hoặc mức áp dụng khác nhau, "
    "điều kiện loại và ngoại lệ, khóa trùng và các phép tính phụ thuộc thứ tự nếu có. "
    "Nếu đã phân loại ghi chú, rà toàn bộ cụm khác nhau, gồm cả cụm ít gặp, và đối chiếu số bản ghi theo từng nhóm. "
    "Đối chiếu toàn bộ vùng ngoài phạm vi sửa với workbook nguồn khi đề yêu cầu giữ nguyên. "
    "Nếu phát hiện sai, áp dụng bản sửa vào script chính, ghi lại và đọc lại workbook ngay. "
    "Một script thử trong /tmp chỉ kiểm được giả thuyết. Nếu tất cả điều kiện đã được kiểm thì kết thúc."
)
WORKBOOK_TAX_REVIEW = (
    "Đối chiếu căn cứ chịu thuế và phần được miễn với nguyên văn từ PDF. Viết riêng công thức của từng phần "
    "và kiểm một dòng bị tác động trong bảng đã lưu. Nếu quy chế có nhiều hệ số trả tiền cho cùng loại giờ, "
    "kiểm hai hệ số khác nhau xem phần nào thay đổi theo quy định. Giữ đúng mốc làm tròn của từng khoản."
)
DOCUMENT_PROMPT = (
    "Chỉ dùng tài liệu được cấp để trích dữ liệu và ghi vào đúng tệp đích trong container. Giữ nguyên nguồn. "
    "Đối chiếu danh sách nguồn với ảnh hoặc trang đã đọc. Ghi dữ liệu kèm đường dẫn cho từng ảnh của nhóm "
    "đã xem trước khi đổi nhóm. Dùng tối đa bốn lần view_image mỗi lượt, kể cả vùng cắt. "
    "Với PDF có lớp chữ, đọc theo bố cục và áp bộ lọc trên toàn bộ bảng bằng script. Với PDF scan, đọc ảnh "
    "trang chứa tiêu đề và trang chứa thông tin cần lấy. Khi tìm thông tin người ký, xem khối chức danh và tên gần "
    "cuối nội dung, kể cả tên in. Phân biệt số hiệu ở đầu văn bản với số hiệu được nhắc trong nội dung. "
    "Dùng ảnh toàn cảnh xác định mép giấy và vị trí trường trên ảnh gốc, rồi gọi các vùng nhỏ cần phóng to "
    "cùng lượt. Giữ dấu tiếng Việt và nguyên văn các trường cần trích. Nếu đề quy định cách đánh dấu trường bị "
    "làm mờ hoặc không đọc được, áp đúng quy định cả khi có thể ước tính từ dữ liệu liên quan. "
    "Với tổng tiền, giữ một dòng nguồn cho mỗi chứng từ cùng tên in trên ảnh và giá trị thanh toán thực tế. "
    "Chỉ gộp sau khi kiểm các tên gần giống, trường cần cộng và số lượng chứng từ. "
    "Dùng write_outputs để tính từ dữ liệu đã kiểm và ghi tệp sớm. Chỉ ghi dữ liệu quan sát được trong nguồn. "
    "Mở lại đúng tệp vừa lưu, kiểm định dạng, "
    "số dòng, kiểu ô và các trường chính. Nếu đối soát phát hiện sai, sửa script và ghi lại ngay."
)
HANDWRITTEN_FIELDS = (
    "Với biểu mẫu viết tay, xem từng ảnh, chép đủ các trường theo yêu cầu rồi mới chuyển ảnh. "
    "Giữ nguyên từng chữ số của mã, kể cả số 0 đầu. Đọc lý do từ sau nhãn đến hết dòng, giữ đủ từng tiếng. "
    "Nếu từ vừa đọc khiến cụm từ thiếu nghĩa trong nghiệp vụ của chứng từ, đọc lại nét đầu, nét cuối và dấu "
    "của từ trong cả cụm. Chọn cách đọc được nét chữ và ngữ cảnh cùng hỗ trợ. "
    "Với số tiền bằng chữ, chép nguyên cụm rồi quy đổi riêng theo triệu, nghìn và đồng. "
    "Đọc lại từ chỉ hàng trăm, hàng chục hoặc hàng đơn vị nếu số viết bằng chữ khác số viết bằng số. "
    "Sau đó chọn giá trị theo thứ tự ưu tiên trong đề. Phóng riêng họ tên nếu hai cách đọc chỉ khác một âm. "
    "Đối chiếu cả chữ ngay trước và sau, dấu thanh và nét kết thúc trong ảnh nguồn."
)
DOCUMENT_REVIEW = (
    "Đọc lại tệp đích đã lưu và đối chiếu các trường có rủi ro với từng ảnh hoặc trang nguồn. "
    "Kiểm cả những dòng chưa từng được phóng to nếu chữ hoặc số có thể nhầm. Kiểm đủ ảnh và khóa duy nhất "
    "nếu đầu ra có một dòng mỗi chứng từ. Khi đọc lại làm thay đổi một trường, chạy write_outputs để sửa "
    "tệp đích và mở lại ngay trong lượt thực thi tiếp theo."
)
APP_WRITE = re.compile(r"\b(?:cập nhật|lập phiếu|đóng đơn|gửi thư|thay đổi|điền|lưu|chỉnh sửa|xóa)\b")
APP_DECISION = re.compile(r"\b(?:duyệt|từ chối)\s+(?:hoặc|với|kèm|từng)\b")
WEB_FORM_WRITE = re.compile(
    r"\b(?:tạo\s+(?:\*\*)?(?:một\s+)?(?:đơn|phiếu|bản ghi)|"
    r"trả lời\s+(?:đúng|thư|vào)|đóng\s+(?:ticket|yêu cầu hỗ trợ))\b"
)
TASK_URL = re.compile(r"https?://[\w.-]+\.local(?![\w-]|\.[\w-])(?::[0-9]+)?(?:/[^\s`'\"<>]*)?")
SOURCE_PDF = re.compile(r"`(/app/files/[^`\r\n]+\.pdf)`|(/app/files/[^\s`<>]+\.pdf)\b", re.IGNORECASE)
SOURCE_DELIMITED = re.compile(r"`(/app/files/[^`\r\n]+\.(?:csv|tsv))`|(/app/files/[^\s`<>]+\.(?:csv|tsv))\b", re.I)
XML_ATTACHMENT = r'hóa đơn\s+XML(?:\s+`[^`\r\n]+\.xml`)?'
SOURCE_IMAGE = re.compile(
    r"`(/app/files/[^`\r\n]+\.(?:png|jpe?g|tiff?|webp|bmp))`|"
    r"(/app/files/[^\s`<>]+\.(?:png|jpe?g|tiff?|webp|bmp))\b", re.IGNORECASE,
)
SOURCE_DOCUMENT_DIRECTORY = re.compile(r"`(/app/files/(?:[^`\r\n]*/)?)`|(/app/files/(?:[^\s`'\"<>]*/)?)(?=$|[\s`'\"<>.,;:)])")
WEB_SOURCE_DIRECTORY = re.compile(r"`(/app/(?!output/)[^`\r\n]+/)`|(/app/(?!output/)[^\s`'\"<>]+/)(?=$|[\s`'\"<>.,;:)])")
SOURCE_WORKBOOK = re.compile(
    r"`(/app/(?!output/)[^`\r\n]+\.(?:xlsx|xlsm))`|"
    r"(/app/(?!output/)[^\s`'<>]+\.(?:xlsx|xlsm))\b", re.IGNORECASE,
)
LOCAL_SOURCE_FILE = re.compile(
    r"`/app/(?!output/)[^`\r\n]+\.(?:pdf|docx|csv|tsv|xlsx|xlsm)`|"
    r"/app/(?!output/)[^\s`<>]+\.(?:pdf|docx|csv|tsv|xlsx|xlsm)\b|/app/files/", re.I,
)
DOCUMENT_SOURCE_DESCRIPTION = re.compile(r"\b(?:ảnh|scan|chụp|photo|image|screenshot|pdf|chứng từ)\b", re.IGNORECASE)
LIST_SOURCE_DOCUMENTS = """
import json
import sys
from pathlib import Path

root = Path('/app/files').resolve()
extensions = {'.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.webp', '.bmp'}
sources = []
for directory in json.loads(sys.argv[1]):
    path = Path(directory).resolve()
    if not path.is_relative_to(root) or not path.is_dir():
        continue
    for child in sorted(path.iterdir()):
        if child.suffix.casefold() in extensions and child.is_file() and child.resolve().is_relative_to(root):
            sources.append(str(child))
print(json.dumps(list(dict.fromkeys(sources))[:24], ensure_ascii=False))
"""
COOKIE_PATH = re.compile(r"`(/app/[^`\r\n]*\.(?:session|cookie))`")
LOCAL_DISPLAY = re.compile(r"\bDISPLAY\s*=\s*['\"]?(:[0-9]{1,4}(?:\.[0-9]{1,2})?)\b", re.IGNORECASE)
X11_UI_ONLY = re.compile(
    r"\b(?:dữ liệu|bản ghi)\s+chỉ\s+(?:có thể\s+)?xem\s+và\s+sửa\s+(?:được\s+)?"
    r"(?:qua|trong)\s+(?:phần mềm|ứng dụng|giao diện)\b"
)
X11_RECORD_PREVIEW = re.compile(
    r"\b(?:khung\s+chi tiết|ảnh\s+(?:của\s+)?từng|(?:ảnh|chi tiết)[^.\n]{0,140}\bkhi\s+chọn\s+(?:một\s+)?(?:dòng|hàng))\b"
)
SOLVE_CONTEXT_TOOLS = {
    "read_document", "read_web", "read_text", "read_table", "ocr_image", "view_image", "record_image_text",
    "record_rules", "build_json",
}
WEB_READ_TOOLS = {'read_web', 'read_web_rows'}
WEB_SCRIPT_ARGUMENTS = {'run_shell': 'command', 'build_json': 'script', 'update_web_state': 'script'}
TEMP_JSON_PATH = r'/tmp/(?:[\w-]+/)*[\w.-]+\.json'
SAVED_JSON_LINE = re.compile(
    rf'(?im)^\s*(?:đã (?:lưu|ghi)|saved(?: to)?|wrote)\s+({TEMP_JSON_PATH})(?=\s|$)'
)
JSON_WRITE_TARGET = re.compile(
    rf"""\bopen\s*\(\s*['"]({TEMP_JSON_PATH})['"]\s*,\s*(?:mode\s*=\s*)?['"][wax][bt]?['"]"""
)


def web_read_pointer(content):
    try:
        observation = json.loads(content)
        pages = observation.get('pages', ())
    except (ValueError, AttributeError):
        return content
    pointers = []
    for page in pages:
        pointer = {name: page[name] for name in ('url', 'data_path', 'json_path', 'records', 'file_path', 'filename', 'error')
                   if name in page}
        if forms := [form for form in page.get('forms', ()) if form.get('method') == 'POST']:
            pointer['forms'] = forms[:6]
        if tables := page.get('tables'):
            pointer['tables'] = [{key: table[key] for key in ('index', 'heading', 'headers', 'row_count') if key in table}
                                 for table in tables[:6]]
        for key in ('attachments', 'script_files'):
            if assets := page.get(key):
                pointer[key] = [{name: asset[name] for name in ('text', 'filename', 'file_path', 'url', 'error')
                                 if name in asset} for asset in assets]
        pointers.append(pointer)
    if not pointers:
        return content
    summary = json.dumps({key: value for key, value in (
        ('helper_dir', observation.get('helper_dir')), ('pdf_batch', observation.get('pdf_batch')),
        ('batch_index', observation.get('batch_index')), ('inbox_batch', observation.get('inbox_batch')),
        ('pages', pointers),
    ) if value is not None}, ensure_ascii=False)
    return min((summary, content), key=len)


def compact_web_scripts(messages):
    scripts = []
    for index, message in enumerate(messages):
        if message is None:
            continue
        for call_index, call in enumerate(message.get('tool_calls', ())):
            function = call.get('function', {})
            field = WEB_SCRIPT_ARGUMENTS.get(function.get('name'))
            if field is None:
                continue
            try:
                arguments = json.loads(function['arguments'])
            except (KeyError, TypeError, ValueError):
                continue
            code = arguments.get(field) if isinstance(arguments, dict) else None
            if isinstance(code, str):
                scripts.append((index, call_index, field, arguments, code))
    size = sum(len(code) for _, _, _, _, code in scripts)
    for index, call_index, field, arguments, code in scripts[:-3]:
        if size <= WEB_SCRIPT_CONTEXT_CHARS:
            break
        limit = min(1000, max(400, len(code) - (size - WEB_SCRIPT_CONTEXT_CHARS) - 40))
        summary = excerpt(code, limit)
        if len(summary) >= len(code):
            continue
        calls = list(messages[index]['tool_calls'])
        call = calls[call_index]
        calls[call_index] = {**call, 'function': {
            **call['function'], 'arguments': json.dumps({**arguments, field: summary}, ensure_ascii=False),
        }}
        messages[index] = {**messages[index], 'tool_calls': calls}
        size -= len(code) - len(summary)


def bounded_messages(messages, *, image_limit=4, tool_char_limit=TOOL_CONTEXT_CHARS, remote=False, web=False):
    """Shorten older tool results while keeping each tool call and response paired."""
    indices = [index for index, message in enumerate(messages) if message["role"] == "tool"]
    size = sum(len(messages[index]["content"]) for index in indices)
    compacted = list(messages)
    images_left = image_limit
    for index in range(len(messages) - 1, 1, -1):
        message = messages[index]
        if message["role"] != "user" or not isinstance(message["content"], list):
            continue
        content = []
        for part in message["content"]:
            if part["type"] == "text":
                content.append(part)
            elif images_left:
                content.append(part)
                images_left -= 1
        compacted[index] = {**message, "content": content}
        if len(content) == 1:
            compacted[index]["content"] = content[0]["text"]
        if remote and not any(part["type"] == "image_url" for part in content):
            compacted[index] = None  # Older frame paths remain in their paired tool results.
    count = 0
    tool_names = {
        call["id"]: call.get("function", {}).get("name")
        for message in messages
        for call in message.get("tool_calls", ())
    }
    document_views = set()
    if remote:
        snapshots = set()
        for index in reversed(indices):
            if tool_names.get(messages[index]["tool_call_id"]) != "view_remote_screen":
                continue
            try:
                view = json.loads(messages[index]["content"])
            except ValueError:
                continue
            if not isinstance(view, dict):
                continue
            for frame in [view, *view.get("checkpoints", [])]:
                if frame.get("document_label") and len(frame.get("labels", ())) >= 10:
                    stamp = frame.get("frame_sha256")
                    if stamp not in snapshots:
                        document_views.add(index)
                        snapshots.add(stamp)
            if len(document_views) >= 2:
                break
    # Keep a complete bounded document before shortening exploratory tool results.
    def is_reference(index):
        message = messages[index]
        name = tool_names.get(message["tool_call_id"])
        limit = 7000 if name == "read_document" else 4000
        return index in document_views or (
            name in {"read_document", "read_text", "record_rules"} and len(message["content"]) <= limit
        )

    if remote:
        for index in indices[:-2]:
            message = messages[index]
            if index in document_views or tool_names.get(message["tool_call_id"]) != "view_remote_screen":
                continue
            try:
                full = json.loads(message["content"])
            except ValueError:
                continue
            if not isinstance(full, dict):
                continue
            brief = {key: full[key] for key in ("path", "actions_applied", "action_error", "error") if key in full}
            if frames := full.get("checkpoints"):
                brief["checkpoint_paths"] = [frame["path"] for frame in frames]
            if labels := full.get("labels"):
                brief["header"] = [label["text"][:70] for label in labels if 82 <= label["center"][1] <= 200][:3]
            summary = json.dumps(brief, ensure_ascii=False)
            if len(summary) < len(message["content"]):
                compacted[index] = {**message, "content": summary}
                size -= len(message["content"]) - len(summary)
                count += 1

    if web and size > tool_char_limit:
        for index in indices[:-3]:
            message = messages[index]
            if tool_names.get(message['tool_call_id']) not in WEB_READ_TOOLS:
                continue
            content = message['content']
            summary = web_read_pointer(content)
            if len(summary) < len(content):
                compacted[index] = {**message, 'content': summary}
                size -= len(content) - len(summary)
                count += 1

    older = indices[:-3]
    latest = sorted(indices[-3:], key=lambda index: len(messages[index]["content"]), reverse=True)
    ordered = ([index for index in older if not is_reference(index)]
               + [index for index in latest if not is_reference(index)]
               + [index for index in older if is_reference(index)])
    for index in ordered:
        if size <= tool_char_limit:
            break
        content = compacted[index]["content"]
        # Leave room for the omission marker added by excerpt().
        recent_minimum = 2000 if remote else 3600
        limit = max(recent_minimum, len(content) - (size - tool_char_limit) - 40) if index in latest else 650
        if web and tool_names.get(messages[index]['tool_call_id']) in WEB_READ_TOOLS:
            shortened = web_read_pointer(content)
        else:
            shortened = excerpt(content, limit)
        if len(shortened) < len(content):
            compacted[index] = {**messages[index], "content": shortened}
            size -= len(content) - len(shortened)
            count += 1
    if remote or web:
        for index in sorted(indices, key=lambda item: (is_reference(item), item in latest, item)):
            if size <= tool_char_limit:
                break
            content = compacted[index]["content"]
            if len(content) < 320:
                continue
            limit = max(240, len(content) - (size - tool_char_limit) - 50)
            shortened = excerpt(content, limit)
            compacted[index] = {**compacted[index], "content": shortened}
            size -= len(content) - len(shortened)
            count += 1
    if web:
        compact_web_scripts(compacted)
    return [message for message in compacted if message is not None], count, size


def solving_messages(messages):
    """Keep source observations and build attempts, dropping exploratory shell turns."""
    selected = list(messages[:2])
    call_ids = set()
    for message in messages[2:]:
        if message["role"] == "user":
            selected.append(message)
            continue
        calls = message.get("tool_calls", ())
        if any(call["function"]["name"] in SOLVE_CONTEXT_TOOLS for call in calls):
            selected.append(message)
            call_ids.update(call["id"] for call in calls)
        elif message.get("tool_call_id") in call_ids:
            selected.append(message)
    return selected


def preserve_desktop_frame(logs_dir, frame, encoded, *, name):
    extension = {"image/png": "png", "image/jpeg": "jpg"}.get(frame.get("media_type"))
    if extension is None or len(encoded) > 2_800_000:
        return
    try:
        data = base64.b64decode(encoded, validate=True)
        if not data.startswith(b"\x89PNG\r\n\x1a\n" if extension == "png" else b"\xff\xd8\xff"):
            return
        name = f"desktop-{name}.{extension}"
        (logs_dir / name).write_bytes(data)
    except (OSError, ValueError):
        return
    frame["diagnostic_frame"] = name


def retry_delay(error):
    default = 60 if isinstance(error, RateLimitError) else 5
    response = getattr(error, "response", None)
    header = response.headers.get("retry-after") if response is not None else None
    if not header:
        return default
    try:
        seconds = float(header)
        if 0 <= seconds < float("inf"):
            return seconds
    except ValueError:
        try:
            return max(0, (parsedate_to_datetime(header) - datetime.now(timezone.utc)).total_seconds())
        except (OverflowError, TypeError, ValueError):
            pass
    return default


def requires_web_write(instruction, *, include_form_actions=False):
    """Identify instructions that require service changes as well as a file."""
    text = instruction.casefold()
    if not re.search(r"https?://", text):
        return False
    authenticated_service = COOKIE_PATH.search(instruction) and TASK_URL.search(instruction)
    for clause in re.split(r"[\n.!?;]", text):
        prefix = clause.strip(" -*\t")
        if prefix.startswith(("không ", "nếu ", "đừng ")) or "/app/output/" in clause:
            continue
        if APP_WRITE.search(clause) or authenticated_service and (
            APP_DECISION.search(clause) or include_form_actions and WEB_FORM_WRITE.search(clause)
        ):
            return True
    return False


def needs_web_plan(instruction):
    """Identify scoped writes that depend on comparing values before sending."""
    return bool(re.search(r'\bkhông\s+(?:thực hiện|làm)\s+(?:thao tác|việc)\s+(?:nào\s+)?khác\b', instruction, re.I)
                and re.search(r'\b(?:đối chiếu|áp dụng|tuân thủ|tính theo)\b', instruction, re.I)
                and re.search(r'\b(?:số tiền|đơn giá|số lượng|hiệu lực|mã lý do)\b', instruction, re.I))


def reads_web_attachments(instruction):
    attachment = rf'\b(?:tệp|file|ảnh|tem(?: thiết bị)?|tài liệu|{XML_ATTACHMENT})\s+đính kèm\b'
    exclusion = rf'\b(?:(?:không|đừng)\s+(?:mở|đọc|tải)|bỏ qua)\s+(?:các\s+)?{attachment}'
    if re.search(exclusion, instruction, re.I):
        return False
    return bool(re.search(rf'\b(?:mở|đọc|tải)\b[^\n.]{{0,160}}{attachment}|{attachment}[^\n.]{{0,60}}\bmở\b',
                          instruction, re.I))


def requested_inbox_day(instruction):
    date_token = r'\d{1,2}/\d{1,2}/\d{4}\b'
    scope = rf'\bthư nhận(?: được)? trong ngày\s+({date_token})'
    if re.search(rf'{scope}[*\s]*(?:đến|và|hoặc)\s*(?:ngày\s+)?{date_token}', instruction, re.I):
        return None
    dates = set(re.findall(scope, instruction, re.I))
    if len(dates) == 1:
        try:
            return datetime.strptime(dates.pop(), '%d/%m/%Y').date()
        except ValueError:
            pass
    return None


def inventory_count_window(instruction):
    date_token = r"(?:\d{4}-\d{2}-\d{2}|\d{1,2}[/.]\d{1,2}[/.]\d{4})"
    labels = (r"(?:cuối ngày|ngày chốt(?: kiểm kê)?(?: là)?)", r"hôm nay(?: là)?")
    days = []
    for label in labels:
        values = set(re.findall(rf"\b{label}\s+({date_token})\b", instruction, re.I))
        if len(values) != 1:
            return None
        value = values.pop().replace(".", "/")
        try:
            days.append(datetime.strptime(value, "%d/%m/%Y" if "/" in value else "%Y-%m-%d").date())
        except ValueError:
            return None
    if days[0] < days[1]:
        return tuple(day.isoformat() for day in days)
    return None


def named_stock_warehouse(instruction):
    warehouses = set(re.findall(r'\bkho\s+[^()\r\n]{1,80}\(([A-Z0-9]+(?:-[A-Z0-9]+)+)\)', instruction, re.I))
    return next(iter(warehouses)) if len(warehouses) == 1 else None


def declared_stock_write_scope(instruction, outputs):
    if len(outputs) != 1 or '"dieu_chinh"' not in instruction or not (warehouse := named_stock_warehouse(instruction)):
        return None
    references = {value.rstrip('.') for value in re.findall(
        r'\bbiên bản(?: kiểm kê)?\s+số\s*[:`]?\s*([A-Z0-9]+(?:[-./][A-Z0-9]+)+)\b', instruction, re.I,
    )}
    if len(references) == 1:
        return {'warehouse': warehouse, 'reference': references.pop(), 'report_path': outputs[0]}
    return None


def observed_page_fields(page):
    parsed = urlsplit(page['url'])
    return {name for link in page.get('links', ()) if re.fullmatch(r'[1-9][0-9]*', link.get('text', ''))
            and urlsplit(link['url'])[:3] == parsed[:3]
            for name, value in parse_qsl(urlsplit(link['url']).query) if value == link['text']}


def documented_stock_query(page, warehouse, window):
    fields = dict(re.findall(r'\?([a-z][a-z_0-9]*)=([A-Z]+(?:-[A-Z]+)*)?(?=[\s,;]|$)', page.get('text', '')))
    locations = fields.keys() & {'ma_kho', 'kho', 'warehouse', 'warehouse_id'}
    starts = fields.keys() & {'tu_ngay', 'tu', 'from_date', 'start_date'}
    ends = fields.keys() & {'den_ngay', 'den', 'to_date', 'end_date'}
    if len(locations) != 1 or len(starts) != 1 or len(ends) != 1:
        return None
    start, end = starts.pop(), ends.pop()
    if fields[start] != 'YYYY-MM-DD' or fields[end] != 'YYYY-MM-DD':
        return None
    return {locations.pop(): warehouse, start: (datetime.fromisoformat(window[0]) + timedelta(days=1)).date().isoformat(),
            end: window[1]}


def observed_stock_history(instruction, window, pages):
    """Find a stock history with either a visible filter or rows that can be filtered locally."""
    if not (warehouse := named_stock_warehouse(instruction)):
        return None
    candidates, saved_candidates = [], []
    for page in pages:
        forms = [form for form in page.get('forms', ()) if form.get('method') == 'GET'
                 and urlsplit(form['url'])[:2] == urlsplit(page['url'])[:2]
                 and {'kho', 'tu', 'den'} <= {field['name'] for field in form.get('fields', ()) if field['type'] != 'hidden'}]
        if len(forms) > 1 or len(page_fields := observed_page_fields(page)) > 1:
            continue
        for table in page.get('tables', ()):
            headers = table['headers']
            names = {label.casefold(): label for label in headers}
            references = names.keys() & {'số ct', 'số chứng từ', 'số phiếu'}
            if len(references) != 1 or not {'ngày', 'kho', 'loại'} <= names.keys() or not table.get('first_row_links'):
                continue
            cutoff, as_of = window
            specification = {'url': page['url'], 'warehouse': warehouse, 'cutoff': cutoff, 'as_of': as_of,
                             'columns': [names[references.pop()], names['kho'], names['ngày']],
                             'page_field': next(iter(page_fields), None)}
            if not forms:
                if query := documented_stock_query(page, warehouse, window):
                    candidates.append({**specification, 'documented_query': query})
                elif page.get('data_path'):
                    saved_candidates.append({**specification, 'saved_page': page['data_path']})
                continue
            day_column = headers.index(names['ngày'])
            sample = table.get('sample_rows', ())
            date_formats = [pattern for regex, pattern in ((r'[0-9]{1,2}\.[0-9]{1,2}\.[0-9]{4}', '%d.%m.%Y'),
                                                           (r'[0-9]{1,2}/[0-9]{1,2}/[0-9]{4}', '%d/%m/%Y'),
                                                           (r'[0-9]{4}-[0-9]{2}-[0-9]{2}', '%Y-%m-%d'))
                            if sample and all(len(row) > day_column and re.fullmatch(regex, row[day_column]) for row in sample)]
            if len(date_formats) != 1:
                continue
            dates = [datetime.fromisoformat(cutoff) + timedelta(days=1), datetime.fromisoformat(as_of)]
            candidates.append({
                **specification, 'form_url': forms[0]['url'],
                'filters': {'kho': warehouse, **dict(zip(('tu', 'den'), (day.strftime(date_formats[0]) for day in dates)))},
            })
    candidates = candidates or saved_candidates
    return candidates[0] if len(candidates) == 1 else None


def observed_stock_api(instruction, window, pages):
    """Resolve the stock endpoints only when a same-origin UI script exposes all three reads."""
    if not (warehouse := named_stock_warehouse(instruction)):
        return None
    routes_by_origin = {}
    remember_script_routes(routes_by_origin, pages)
    candidates = []
    for (scheme, netloc), routes in routes_by_origin.items():
        inventory = [route for route in routes if re.fullmatch(r'/(?:[\w-]+/)*inventory', route)]
        documents = [route for route in routes if re.fullmatch(r'/(?:[\w-]+/)*stock-documents', route)]
        if len(inventory) != 1 or len(documents) != 1:
            continue
        detail = re.escape(documents[0]) + r'/\$\{encodeURIComponent\([\w.]+\)\}'
        if not any(re.fullmatch(detail, route) for route in routes):
            continue
        base = f'{scheme}://{netloc}'
        candidates.append({'inventory_url': urljoin(base, inventory[0]), 'listing_url': urljoin(base, documents[0]),
                           'detail_template': urljoin(base, documents[0] + '/{id}'), 'warehouse': warehouse,
                           'cutoff': window[0], 'snapshot_date': window[1]})
    return candidates[0] if len(candidates) == 1 else None


def observed_stock_snapshot(instruction, pages):
    """Find the current stock table using a warehouse filter or the table heading."""
    if not (warehouse := named_stock_warehouse(instruction)):
        return None
    candidates, saved_candidates = [], []
    warehouse_heading = re.compile(rf'^{re.escape(warehouse)}(?=\s*(?:[·:|–—]|$))', re.I)
    for page in pages:
        filters = [(form, field['name']) for form in page.get('forms', ()) if form.get('method') == 'GET'
                   and urlsplit(form['url'])[:2] == urlsplit(page['url'])[:2]
                   for field in form.get('fields', ()) if field.get('type') != 'hidden'
                   and (field['name'] == 'kho' or any(option.get('value') == warehouse
                                                     for option in field.get('options', ())))]
        if len(filters) > 1 or len(page_fields := observed_page_fields(page)) > 1:
            continue
        for table in page.get('tables', ()):
            names = {label.strip().casefold(): label for label in table['headers']}
            products = names.keys() & {'mã vt', 'mã hàng', 'sku'}
            quantities = names.keys() & {'tồn', 'tồn hiện tại', 'số lượng tồn'}
            if len(products) != 1 or len(quantities) != 1:
                continue
            specification = {'url': page['url'], 'warehouse': warehouse,
                             'columns': [names.get('kho', 'Kho'), names[products.pop()], names[quantities.pop()]],
                             'page_field': next(iter(page_fields), None)}
            if filters and 'kho' in names:
                (form, filter_name), = filters
                candidates.append({**specification, 'form_url': form['url'], 'filter_name': filter_name})
            elif page.get('data_path') and warehouse_heading.match(heading := table.get('heading', '').strip()):
                saved_candidates.append({**specification, 'saved_page': page['data_path'], 'table_heading': heading})
    candidates = candidates or saved_candidates
    return candidates[0] if len(candidates) == 1 else None


def stock_cutoff_sources(prepared, history, snapshot, specification, window):
    if urlsplit(history['listing_url'])[:2] != urlsplit(snapshot['listing_url'])[:2]:
        return None
    formula = re.compile(
        r'\btồn hiện tại[^.=]{0,160}(?:−|-|trừ) tổng số lượng các phiếu nhập kho\s*'
        r'(?:\+|cộng)\s*tổng số lượng các phiếu xuất kho của chính kho đó có ngày sau ngày kiểm kê\b',
        re.I,
    )
    if not any(formula.search(' '.join(' '.join(source['result'].get('lines', ())).split()))
               for source in prepared if source.get('tool') == 'read_document'):
        return None
    warehouse = specification['warehouse']
    if len(history['documents']) != history['count'] or (history['count'] and 'batch_index' not in history):
        return None
    kinds = {'nhập kho': 1, 'xuất kho': -1}
    documents = {}
    for row in history['documents']:
        kind = row.get('Loại', '')
        reference = row.get('Số CT') or row.get('Số chứng từ') or row.get('Số phiếu')
        if (not reference or not row.get('Ngày') or kind.casefold() not in kinds or row.get('Kho') != warehouse
            or row['url'] in documents):
            return None
        documents[row['url']] = {'reference': reference, 'kind': kind, 'sign': kinds[kind.casefold()], 'date': row['Ngày']}
    if len({row['reference'] for row in documents.values()}) != len(documents):
        return None
    return {'warehouse': warehouse, 'columns': specification['columns'], 'snapshot_path': snapshot['records']['path'],
            'history_index': (history.get('batch_index') or {}).get('path'), 'documents': documents,
            'cutoff': window[0], 'snapshot_date': window[1]}


def observed_stock_report_sources(instruction, prepared, snapshot):
    required_fields = ('dieu_chinh', 'ma_hang', 'so_luong', 'phan_loai')
    if any(f'"{field}"' not in instruction for field in required_fields):
        return None
    report_exclusions = '"loai_khoi_bien_ban"' in instruction
    report_total = '"tong_gia_tri_chenh_lech"' in instruction
    if report_exclusions and any(f'"{field}"' not in instruction for field in ('dong', 'ma_ly_do')):
        return None
    records = snapshot['records']
    fields = {field.casefold().strip(): field for field in records['fields']}
    groups = fields.keys() & {'nhóm hàng', 'nhóm vt', 'nhóm vật tư'}
    units = fields.keys() & {'đvt', 'đơn vị', 'đơn vị tính'}
    if len(groups) != 1 or len(units) != 1 or report_total and 'giá vốn' not in fields:
        return None
    for source in prepared:
        if source.get('tool') != 'read_document':
            continue
        lines = source['result'].get('lines', ())
        text = ' '.join(' '.join(lines).split())
        table = re.search(r'nhóm hàng định mức hao hụt (.+?) mức hao hụt cho phép', text, re.I)
        if not table or 'làm tròn xuống' not in text.casefold() or not re.search(r'đơn vị kg', text, re.I):
            continue
        bindings = {'allowed': r'mã thiếu\b', 'other': r'mọi trường hợp còn lại\b',
                    'absent': r'mã hàng không có dòng tồn\b', 'held': r'dòng ghi là hàng giữ hộ\b'}
        codes = {key: match[1] for key, phrase in bindings.items()
                 if (match := re.search(rf'\b([A-Z]+(?:_[A-Z]+)+)\s*:\s*{phrase}', text))}
        rates = re.findall(r'([^%]+?)\s+(\d+(?:[,.]\d+)?)\s*%', table[1])
        if {'allowed', 'other'} <= codes.keys() and rates:
            return {'stock_path': records['path'], 'cutoff_path': snapshot['cutoff_balances']['path'],
                    'unit_field': fields[units.pop()], 'group_field': fields[groups.pop()],
                    'cost_field': fields['giá vốn'] if report_total else None, 'report_exclusions': report_exclusions,
                    'rates': {' '.join(group.casefold().split()): rate.replace(',', '.') for group, rate in rates},
                    'codes': codes}
    return None


def observed_stock_adjustment_page(pages, listing_url):
    origin = urlsplit(listing_url)[:2]
    candidates = {link['url'] for page in pages if urlsplit(page['url'])[:2] == origin
                  for link in page.get('links', ()) if urlsplit(link['url'])[:2] == origin
                  and re.fullmatch(r'(?:lập (?:chứng từ|phiếu) )?điều chỉnh kiểm kê', link['text'].strip(), re.I)}
    return candidates.pop() if len(candidates) == 1 else None


async def apply_saved_stock_count(environment, web_helper, scope, inputs):
    program = ('import json\nfrom task_web import apply_stock_count_snapshot\n'
               f'print(json.dumps(apply_stock_count_snapshot(**{inputs!r}), ensure_ascii=False))')
    operation = SimpleNamespace(name='run_shell', arguments=json.dumps({
        'command': shlex.join(['python3', '-X', 'utf8', '-c', program]), 'timeout_sec': 60,
    }))
    _, result = await run_tool(environment, operation, web_helper=web_helper, stock_write_scope=scope)
    if result.get('ok') and result.get('stdout'):
        try:
            result['read_back'] = json.loads(result['stdout'])
        except ValueError:
            pass
    return result


def inbox_day_rows(pages, day, *, attachments):
    candidates = []
    for page in pages:
        if not page.get('data_path'):
            continue
        for table in page.get('tables', []):
            headers = [' '.join(value.casefold().split()) for value in table.get('headers', ())]
            if not {'người gửi', 'tiêu đề'} <= set(headers):
                continue
            for column, header in enumerate(headers):
                if header not in {'nhận lúc', 'ngày nhận', 'thời điểm nhận'}:
                    continue
                examples = [row[column].split()[0] for row in table.get('sample_rows', ())
                            if len(row) > column and row[column].strip()]
                for pattern, date_format in ((r'\d{4}-\d{2}-\d{2}', '%Y-%m-%d'),
                                             (r'\d{2}/\d{2}/\d{4}', '%d/%m/%Y')):
                    if examples and all(re.fullmatch(pattern, value) for value in examples):
                        candidates.append({
                            'data_path': page['data_path'], 'table_index': table['index'],
                            'cell_prefix': {'column': column, 'value': day.strftime(date_format)},
                            'download_attachments': attachments,
                        })
    return candidates[0] if len(candidates) == 1 else None


def web_pdf_batch(result):
    if batch := result.get('pdf_batch'):
        images = list(dict.fromkeys(
            path for page in result['pages'] for attachment in page.get('attachments', ())
            if (path := attachment.get('file_path'))
            and path.casefold().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.tif', '.tiff', '.webp'))
        ))[:4]
        single_page = result['pages'][0].get('data_path') if len(result['pages']) == 1 else None
        return {**batch, 'helper_dir': result['helper_dir'], 'batch_index': result.get('batch_index'),
                'images': images, 'possible_mail_listing': single_page}
    return None


async def link_web_pdf_index(environment, batch, indexed, *, recognize_images=False, mail_list_path=None):
    if not (batch and batch['count'] and batch.get('batch_index') and indexed.get('index_path')):
        return {}
    image_records = {}
    if recognize_images and batch['images'] and not indexed.get('ocr_error'):
        reads = [SimpleNamespace(name='ocr_image', arguments=json.dumps({'path': path, 'visual_check': True}))
                 for path in batch['images']]
        try:
            async with asyncio.timeout(12):
                results = await asyncio.gather(*(run_tool(environment, read) for read in reads))
        except TimeoutError:
            pass
        else:
            for args, result in results:
                if not (result.get('ok') and result.get('lines')):
                    continue
                record = {'source': 'ocr', 'text': '\n'.join(result['lines'])[:1800]}
                if marked := result.get('marked_rows'):
                    record['marked_rows'] = [{**row, 'text': row['text'][:200]} for row in marked[:10]]
                image_records[args['path']] = record
    command = shlex.join([
        'python3', '-X', 'utf8', '-c',
        'import json,sys; sys.path.insert(0,sys.argv[1]); '
        'from task_web import save_web_attachment_index; '
        'print(json.dumps(save_web_attachment_index(*sys.argv[2:4], json.loads(sys.argv[4]), sys.argv[5]), ensure_ascii=False))',
        batch['helper_dir'], batch['batch_index']['path'], indexed['index_path'], json.dumps(image_records, ensure_ascii=False),
        mail_list_path or batch['possible_mail_listing'] or '',
    ])
    join = SimpleNamespace(name='run_shell', arguments=json.dumps({'command': command, 'timeout_sec': 12}))
    _, combined = await run_tool(environment, join)
    if combined.get('ok'):
        try:
            index = json.loads(combined['stdout'])
        except (KeyError, ValueError):
            pass
        else:
            if isinstance(index, dict) and index.get('path'):
                return index
    return {}


async def prefetch_inbox_day(environment, result, arguments, cookie_file, *, index_attachments=False):
    call = SimpleNamespace(name='read_web_rows', arguments=json.dumps(arguments))
    _, batch = await run_tool(environment, call, web_sources=saved_web_sources(result['pages'], cookie_file))
    report = {'ok': batch.get('ok'), 'arguments': arguments}
    if batch.get('ok'):
        result['pages'].extend(batch['pages'])
        for key in ('batch_index', 'pdf_batch'):
            if key in batch:
                report[key] = batch[key]
                result.setdefault(key, batch[key])
        report['pages'] = len(batch['pages'])
        pdfs = batch.get('pdf_batch')
        if index_attachments and pdfs and 2 <= pdfs['count'] <= 32:
            index_call = SimpleNamespace(name='index_pdfs', arguments=json.dumps({
                'path': pdfs['directory'], 'max_pages': 6, 'visual_check': True,
            }))
            index_args, indexed = await run_tool(environment, index_call)
            report['pdf_index'] = {'arguments': index_args, **{
                key: indexed[key] for key in (
                    'ok', 'index_path', 'max_pages', 'total_files', 'marked_files', 'unindexed_files',
                    'ocr_error', 'index_format', 'visual_match_files', 'error', 'message', 'duration_ms',
                ) if key in indexed
            }}
            if indexed.get('ok') and (linked := await link_web_pdf_index(
                    environment, web_pdf_batch(batch), indexed, recognize_images=True, mail_list_path=arguments['data_path'])):
                report['attachment_index'] = linked
    else:
        report.update(error=batch.get('error'), message=batch.get('message'))
    result['inbox_batch'] = report
    if batch.get('ok'):
        return {'arguments': arguments, 'result': {**batch, 'inbox_batch': report}}
    return None


def compact_prefetched_inbox(result):
    """Keep source pages and a detail preview when every detail is in the saved batch index."""
    batch = result.get('inbox_batch', {})
    count = batch.get('pages', 0)
    pages = result.get('pages', ())
    index = batch.get('batch_index', {})
    if not (batch.get('ok') and 8 < count <= len(pages) and index.get('path') and index.get('count') == count):
        return result
    details = pages[-count:]
    if any(page.get('error') for page in details):
        return result
    return {
        **result,
        'pages': [*pages[:-count], details[0]],
        'inbox_batch': {**batch, 'preview_pages': 1},
    }


def web_source_index(source_lines):
    """Prefetch a named input folder when the task tells the agent to compare its documents."""
    for line in source_lines:
        scopes = re.finditer(r'\b(?:tài liệu|hồ sơ|chứng từ)\s+(?:nguồn\s+)?(?:nằm\s+)?(?:trong|tại)\s+', line, re.I)
        for scope in scopes:
            match = WEB_SOURCE_DIRECTORY.match(line, scope.end())
            if not match:
                continue
            path = match[1] or match[2]
            if not any(marker in path for marker in '*?[]<>') and '..' not in path.split('/'):
                return path
    return None


def initial_reads(instruction, *, spreadsheet=False, local_documents=False, web_workflow=False, image_limit=4):
    """Seed the model with explicitly named sources and the task's entry pages."""
    source_lines = tuple(line for line in instruction.splitlines()
                         if not re.search(r"\b(?:không|đừng)\s+(?:mở|đọc|dùng|truy cập)\b", line, re.I))
    pdf_paths = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines for match in SOURCE_PDF.finditer(line)))
    docs = tuple(path for path in pdf_paths if not any(marker in path for marker in '*?['))[:3]
    paths = (match[1] or match[2] for line in source_lines for match in SOURCE_WORKBOOK.finditer(line))
    workbooks = tuple(dict.fromkeys(path for path in paths if not any(marker in path for marker in '*?[')))[:2]
    if spreadsheet:
        if not workbooks:
            return []
        options = {"overview": True}
        if re.search(r"\b(?:ngoặc|parentheses)\b", instruction, re.I):
            options["embedded_notes"] = True
        return [
            *(SimpleNamespace(name="read_table", arguments=json.dumps({"path": path, **options}))
              for path in workbooks),
            *(SimpleNamespace(name="read_document", arguments=json.dumps({"path": path, "max_pages": 4}))
              for path in docs),
        ]
    images = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines
                                 for match in SOURCE_IMAGE.finditer(line)))[:image_limit]
    directories = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines
                                      if DOCUMENT_SOURCE_DESCRIPTION.search(line) or web_workflow and re.search(
                                          r'\b(?:chính sách|quy chế|quy định|hướng dẫn)\s+bổ sung\b', line, re.I)
                                      for match in SOURCE_DOCUMENT_DIRECTORY.finditer(line)))[:3]
    urls = tuple(dict.fromkeys(match[0].rstrip('.,;)') for line in source_lines for match in TASK_URL.finditer(line)))[:3]
    if (not urls and not local_documents) or not (web_workflow or docs or images or directories):
        return []
    reads = [("read_document", {"path": path, "max_pages": 4}) for path in docs]
    cookie = COOKIE_PATH.search(instruction)
    if cookie and urls:
        reads.append(("read_web", {"urls": list(urls), "cookie_file": cookie[1], "inspect_scripts": True}))
    if web_workflow:
        reads.extend(("read_table", {"path": path, "overview": True, "snapshot": True})
                     for path in workbooks)
        xml_reconciliation = bool(re.search(XML_ATTACHMENT, instruction, re.I) and reads_web_attachments(instruction))
        if xml_reconciliation:
            tables = tuple(dict.fromkeys(match[1] or match[2] for line in source_lines
                                         for match in SOURCE_DELIMITED.finditer(line)))
            reads.extend(('read_table', {'path': path, 'max_rows': 5}) for path in tables[:2]
                         if not any(marker in path for marker in '*?['))
        for path in pdf_paths:
            if not any(marker in path for marker in '*?['):
                continue
            folder, pattern = path.rsplit('/', 1)
            if any(marker in folder for marker in '*?[') or '..' in folder.split('/'):
                continue
            index_args = {'path': folder, 'file_pattern': pattern, 'max_pages': 3, 'visual_check': True}
            if xml_reconciliation:
                index_args['row_layout'] = True
            reads.append(('index_pdfs', index_args))
            directories = tuple(path for path in directories if path.rstrip('/') != folder)
        if source_index := web_source_index(source_lines):
            index_args = {'path': source_index, 'max_pages': 3}
            if '✓' in instruction and '✗' in instruction:
                index_args['visual_check'] = True
            reads.append(('index_pdfs', index_args))
            directories = tuple(path for path in directories if path != source_index)
    reads.extend(("view_image", {"path": path}) for path in images)
    if directories and (len(images) < image_limit or len(docs) < 3):
        command = shlex.join(["python3", "-X", "utf8", "-c", LIST_SOURCE_DOCUMENTS, json.dumps(directories)])
        reads.append(("run_shell", {"command": command, "timeout_sec": 12}))
    return [SimpleNamespace(name=name, arguments=json.dumps(arguments)) for name, arguments in reads]


def saved_web_sources(pages, cookie_file, previous=None):
    sources = {}
    for page in pages:
        paths = {key: page[key] for key in ("data_path", "json_path") if key in page}
        if paths:
            sources[page["url"]] = {**paths, "cookie_file": cookie_file}
            if page.get('forms'):
                sources[page['url']]['forms'] = page['forms']
            if page.get('tables'):
                sources[page['url']]['tables'] = [table['index'] for table in page['tables'] if 'index' in table]
                mail_tables = [
                    table['index'] for table in page['tables'] if 'index' in table
                    and {'người gửi', 'tiêu đề'} <= {header.strip().casefold() for header in table.get('headers', ())}
                ]
                if mail_tables:
                    sources[page['url']]['mail_tables'] = mail_tables
            earlier = (previous or {}).get(page['url'], {})
            if earlier.get('data_path') and earlier['data_path'] != paths.get('data_path') and earlier.get('tables'):
                old_tables = dict(earlier.get('previous_tables', {}))
                old_tables[earlier['data_path']] = {key: earlier[key] for key in ('tables', 'mail_tables') if key in earlier}
                sources[page['url']]['previous_tables'] = dict(list(old_tables.items())[-8:])
            elif earlier.get('previous_tables'):
                sources[page['url']]['previous_tables'] = earlier['previous_tables']
    return sources


def observed_mail_table(arguments, sources):
    source = observed_table_source(arguments.get('data_path'), sources)
    return bool(source and arguments.get('table_index') in source.get('mail_tables', ()))


def remember_web_batch(batches, result):
    batch = result.get('batch_index', {})
    if not batch.get('path') or not result.get('pages'):
        return
    pages = result['pages']
    attachments = [asset for page in pages for asset in page.get('attachments', ())]
    invoices = any(asset.get('invoice') for asset in attachments)
    if batch.get('count', 0) < 2 and not invoices:
        return
    page = next((page for page in pages if page.get('definitions') or page.get('tables')), pages[0])
    batches[batch['path']] = {
        'path': batch['path'], 'count': batch['count'], 'sample_url': page['url'],
        'fields': batch.get('definition_labels', []),
        'table_headers': [table['headers'] for table in page.get('tables', ()) if table.get('headers')][:2],
        'complete': not any(page.get('error') for page in pages),
    }
    if batch.get('listing_fields'):
        batches[batch['path']]['listing_fields'] = batch['listing_fields']
    if any(asset.get('file_path', '').casefold().endswith('.xml') for asset in attachments):
        batches[batch['path']]['xml_attachments'] = True
    if invoices:
        batches[batch['path']]['invoices'] = True
    if any(page.get('json_path') and re.search(r':\s*\[\s*\{', page.get('sample', '')) for page in pages):
        batches[batch['path']]['json_records'] = True
    if any(page.get('json_path') and {'id', 'type', 'orderId', 'lines'} <= saved_json_sample(page).keys()
           for page in pages):
        batches[batch['path']]['json_stock'] = True


def observed_post_forms(sources, *, limit=6):
    forms = {}
    for page_url, source in reversed(sources.items()):
        for form in source.get('forms', ()):
            if form['method'] != 'POST':
                continue
            fields = [field['name'] for field in form['fields'] if field.get('type', '').lower() != 'hidden']
            signature = tuple(dict.fromkeys(re.sub(r'\[[^\]]*\d[^\]]*\]', '[]', field) for field in fields))
            labels = tuple(form.get('submit_labels', ()))
            hint = {'page_url': page_url, 'form_url': form['url'], 'fields': fields[:6]}
            if heading := form.get('heading'):
                hint['heading'] = heading
            if labels:
                hint['submit_labels'] = list(labels)
            forms.setdefault((form['url'], signature, labels), hint)
            if len(forms) == limit:
                return list(forms.values())
    return list(forms.values())


def named_web_links(instruction, pages, *, limit=3, navigation_labels=(), seen=()):
    """Select visible same-origin navigation named in the task or its active workflow."""
    task = ' '.join(instruction.casefold().split())
    visited = set(seen) | {page['url'] for page in pages}
    links = []
    for page in pages:
        origin = urlsplit(page['url'])[:2]
        for link in page.get('links', ()):
            label = ' '.join(link['text'].casefold().split())
            url = link['url']
            terms = {
                'thư': ('hộp thư',),
                'chứng từ kho': ('chứng từ kho', 'phiếu kho'),
                'danh sách phiếu kho': ('danh sách phiếu kho', 'phiếu kho', 'chứng từ kho'),
            }.get(label, (label,))
            matched = [term for term in terms if len(term.split()) >= 2
                       and re.search(rf'(?<!\w){re.escape(term)}(?!\w)', task)]
            if not matched and label not in navigation_labels:
                continue
            if any(re.search(rf'\b(?:không|đừng)\s+(?:mở|đọc|vào|truy cập)\s+{re.escape(term)}(?!\w)', task)
                   for term in (*terms, label)):
                continue
            if re.search(r'\b(?:đăng xuất|thoát|hủy|xoá|xóa|logout|log out|sign out|delete|cancel)\b', label):
                continue
            if urlsplit(url)[:2] == origin and url not in visited:
                visited.add(url)
                links.append(url)
                if len(links) == limit:
                    return links
    return links


def declared_mail_labels(instruction):
    if not re.search(r'\b(?:gửi|trả lời|phản hồi)\b[^\n.]{0,90}\bthư\b', instruction, re.I):
        return ()
    labels = []
    for label, example in re.findall(r'`([^`:\r\n]{2,80}):\s+([^`\r\n]+)`', instruction):
        if example.startswith('<') or re.fullmatch(r'[A-Z0-9_]+(?:\s*\|\s*[A-Z0-9_]+)+', example):
            labels.append(label.strip())
    return tuple(dict.fromkeys(labels))


def reconciliation_reply_options(instruction, key_prefix):
    fields = re.findall(r'`([^`:\r\n]+):\s+([^`\r\n]+)`', instruction)
    by_type = {}
    for label, example in fields:
        if re.fullmatch('[A-Z][A-Z0-9_]+', example):
            by_type.setdefault('outcome', []).append((label, example))
        elif example.startswith('<' + key_prefix):
            by_type.setdefault('record', []).append((label, example))
        elif re.fullmatch(r'<[A-Z][A-Z0-9_]*(?:\s*\|\s*[A-Z][A-Z0-9_]*)+>', example):
            by_type.setdefault('reason', []).append((label, example))
    if by_type.keys() == {'outcome', 'record', 'reason'} and all(len(v) == 1 for v in by_type.values()):
        return [by_type[role][0][0] for role in ('outcome', 'reason', 'record')], by_type['outcome'][0][1]
    return None


def web_ocr_visual_source(name, arguments, result):
    path = arguments.get('path')
    if not result.get('ok') or not isinstance(path, str):
        return None
    suffix = path.casefold()
    if name == 'ocr_image' and suffix.endswith(('.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp', '.webp')):
        return {'path': path}
    pdf_ocr = (name == 'ocr_image' and suffix.endswith('.pdf')) or (name == 'read_document' and result.get('ocr'))
    if not pdf_ocr or not result.get('page'):
        return None
    file_rows = [line for line in result.get('lines', ())
                 if re.search(r'\.\s*(?:pdf|docx|xlsx|csv|png|jpe?g|zip)\b', line, re.I)]
    if len(file_rows) >= 2:
        return {'path': path, 'page': result['page']}
    return None


def package_json_requirements(requirements, package):
    if not package or not package[2]:
        return requirements
    _, catalog, reports, _ = package
    checks = requirements.copy()
    for report, fields in reports.items():
        keys = requirements.get(report)
        if isinstance(keys, (list, tuple)) and set(fields) <= set(keys):
            checks[report] = {'root_keys': keys, 'catalog_fields': fields,
                              'catalog_codes': sorted({code for code, _ in catalog})}
    return checks


def ledger_reference_rule(instruction, shape, table):
    cutoff = re.search(r'\bngày\s+chốt\s*(?:[:*]\s*)*(\d{4}-\d{2}-\d{2})\b', instruction, re.I)
    fields = re.findall(r'"([\w]+)"\s*:\s*\[\s*<?mã\s+dòng\s+sổ\b', instruction, re.I)
    if not cutoff or len(set(fields)) != 1 or fields[0] not in shape.get('entry_lists', ()):
        return None
    rows = table.get('rows') or []
    path = table.get('path', '')
    if not rows or not path.casefold().endswith(('.csv', '.tsv')):
        return None
    headers = rows[0].get('values') or []
    codes = [name for name in headers if name.casefold() in {'ma_dong', 'mã dòng', 'entry_id', 'posting_id'}]
    dates = [name for name in headers if name.casefold() in {'ngay_hach_toan', 'ngày hạch toán', 'posting_date', 'posted_date'}]
    if len(codes) != 1 or len(dates) != 1:
        return None
    try:
        date = datetime.strptime(cutoff[1], '%Y-%m-%d').date().isoformat()
    except ValueError:
        return None
    result = {'field': fields[0], 'path': path, 'delimiter': '\t' if path.casefold().endswith('.tsv') else ',',
              'reference_column': codes[0], 'date_column': dates[0], 'cutoff': date}
    if {'mst_ban', 'ky_hieu', 'so_hoa_don', 'trang_thai', 'loai', 'so_tien'} <= set(headers):
        result['electronic_invoice_keys'] = True
    return result


def pending_report_scope(instruction, shape, pages):
    """Identify a saved listing with the explicit group and pending state from the request."""
    match = re.search(r'\bđang\s+chờ\s+duyệt\s+của\s+\*\*([^*\n]+)\*\*', instruction, re.I)
    prefix = shape.get('key_prefix')
    if not match or not prefix:
        return None
    for page in pages:
        if page.get('json_path') and (rows := saved_json_sample(page).get('items')):
            if all(isinstance(row, dict) for row in rows) and any(
                {'id', 'department', 'status', 'purpose', 'amount'} <= row.keys()
                and isinstance(row['id'], str) and row['id'].startswith(prefix) for row in rows
            ):
                return {'path': page['json_path'], 'format': 'json_items', 'url': page['url'],
                        'key_prefix': prefix, 'scope_value': match[1].strip().casefold(), 'state': 'chờ duyệt'}
        if not page.get('data_path'):
            continue
        for table in page.get('tables', ()):
            headers = {header.strip().casefold() for header in table['headers']}
            if ('index' in table and {'bộ phận', 'tình trạng'} <= headers
                    and any(cell.startswith(prefix) for row in table.get('sample_rows', ()) for cell in row)):
                return {'path': page['data_path'], 'table_index': table['index'], 'key_prefix': prefix,
                        'scope_column': 'bộ phận', 'scope_value': match[1].strip().casefold(),
                        'state_column': 'tình trạng', 'state': 'chờ duyệt'}
    return None


def saved_json_sample(page):
    try:
        parsed = json.loads(page.get('sample', ''))
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def remember_script_routes(by_origin, pages):
    for page in pages:
        base = urlsplit(page['url'])[:2]
        routes = [record['route'] for asset in page.get('script_files', ())
                  if urlsplit(asset['url'])[:2] == base for record in asset.get('routes', ())]
        if routes:
            by_origin.setdefault(base, set()).update(routes)


def observed_receipt_lookup(pages, sources):
    if not pages:
        return None
    entry = pages[0]['url']
    site = urlsplit(entry)[:2]
    listings = [source['data_path'] for url, source in sources.items()
                if urlsplit(url)[:2] == site and source.get('data_path') and source.get('tables')]
    routes = {}
    remember_script_routes(routes, pages)
    details = [match[1] for route in routes.get(site, ()) if (match := re.fullmatch(
        r'(/(?:[\w-]+/)*purchase-orders)/\$\{encodeURIComponent\([\w.]+\)\}', route,
    ))]
    if not listings and len(details) != 1:
        return None
    return {'entry_url': entry, 'listing_paths': list(dict.fromkeys(listings))[-12:],
            'detail_template': urljoin(entry, details[0] + '/{id}') if len(details) == 1 else None}


def invalid_receipt_order_code(prepared):
    codes = set()
    for source in prepared:
        if source.get('tool') != 'read_document':
            continue
        policy = ' '.join(' '.join(source['result'].get('lines', ())).split())
        for match in re.finditer(r'\bđơn mua\b[^.:]{0,140}\bđã h[ủu][yỷ]\b\s+hoặc\s+đã đóng\s*:\s*mã\s+([A-Z]+(?:_[A-Z]+)+)\b',
                                 policy, re.I):
            codes.add(match[1])
    return codes.pop() if len(codes) == 1 else None


def receipt_refusal_codes(prepared):
    supplier_codes = set()
    for source in prepared:
        if source.get('tool') == 'read_document':
            policy = ' '.join(' '.join(source['result'].get('lines', ())).split())
            supplier_codes.update(re.findall(
                r'nhà cung cấp ghi trên phiếu giao\b[^.]{0,250}\bkhác nhà cung cấp\b[^.]{0,180}?\bmã\s+([A-Z]+(?:_[A-Z]+)+)\b',
                policy, re.I))
    return {'invalid_order': invalid_receipt_order_code(prepared),
            'supplier_mismatch': supplier_codes.pop() if len(supplier_codes) == 1 else None}


def receipt_discrepancy_codes(prepared):
    meanings = {'damaged': r'dòng có hàng hỏng|số lượng là số hỏng',
                'excess': r'số đạt lớn hơn còn phải giao',
                'shortage': r'số nhập nhỏ hơn còn phải giao'}
    matches = set()
    for source in prepared:
        if source.get('tool') != 'read_document':
            continue
        policy = '\n'.join(source['result'].get('lines', ()))
        entries = re.findall(r'^\s*([A-Z][A-Z_]+):\s*([^.;]+)', policy, re.M)
        codes = {kind: {code for code, label in entries if re.search(meaning, ' '.join(label.casefold().split()))}
                 for kind, meaning in meanings.items()}
        if all(len(values) == 1 for values in codes.values()):
            matches.add(tuple((kind, values.pop()) for kind, values in codes.items()))
    if len(matches) == 1:
        return dict(matches.pop())
    return None


def remember_receipt_decisions(observed, plans, rejected):
    for entry in observed.get('receipt_rejections', ()):
        key = entry['order'], entry['delivery']
        rejected[key] = entry
        plans.pop(key, None)
    for plan in observed.get('receipt_plans', ()):
        key = plan['order'], plan['delivery']
        if key not in rejected:
            plans.setdefault(key, plan)


def saved_receipt_observation(result, plans):
    saved = result.get('receipt_confirmation_result', result)
    if not saved.get('ok') or not saved.get('captured_page') or saved.get('confirmation'):
        return None
    if not any(form.get('method') == 'POST' and 'Hủy phiếu nhập' in form.get('submit_labels', ())
               for form in saved.get('forms', ())):
        return None
    body = saved.get('text', '')
    reference = re.search(r'\b(?:Phiếu|Chứng từ) gốc:\s*([\w/-]+)', body, re.I)
    order = re.search(r'\bĐơn mua:\s*([\w/-]+)', body, re.I)
    if not reference or not order or not re.search(r'\bLoại:\s*Nhập kho\b', body, re.I):
        return None
    key = order[1], reference[1]
    plan = plans.get(key)
    if not plan or urlsplit(saved.get('url', ''))[:2] != urlsplit(plan['page_url'])[:2]:
        return None
    positions = []
    for table in saved.get('tables', ()):
        headers = [name.casefold().strip() for name in table['headers']]
        sku = [index for index, name in enumerate(headers) if name in {'sku', 'mã hàng', 'mã vật tư'}]
        if len(sku) == 1 and headers.count('số lượng') == 1:
            positions.append((table, sku[0], headers.index('số lượng')))
    if len(positions) != 1:
        return None
    (table, sku, quantity), = positions
    rows = table.get('sample_rows', ())
    if not rows or len(rows) != table.get('row_count'):
        return None
    quantities = {}
    for row in rows:
        if (len(row) != len(table['headers']) or not row[sku] or row[sku] in quantities
                or not re.fullmatch(r'[1-9][0-9]*', row[quantity])):
            return None
        quantities[row[sku]] = int(row[quantity])
    expected = {sku: line['to_receive'] for sku, line in plan['lines'].items() if line['to_receive']}
    if quantities == expected:
        return key, (saved['url'], quantities)
    return None


def remember_saved_delivery_receipt(tool, result, plans, saved):
    writes = result.get('http_write_responses')
    if not writes:
        return
    if observed := saved_receipt_observation(result, plans):
        key, document = observed
        if key not in saved or saved[key] == document:
            saved[key] = document
            return
    if tool == 'submit_web_form' and result.get('ok') and writes['total'] == 1:
        if result.get('confirmation'):
            return
        if (any(plan['page_url'] == result.get('url') for plan in plans.values())
                and re.search(r'\bTrạng thái:\s*Đã đóng\b', result.get('text', ''), re.I)):
            return
    saved.clear()


def receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes):
    decisions = [*plans.values(), *rejected.values()]
    if (not sources or not codes or not decisions or len(decisions) != len(sources)
            or {entry['image'] for entry in decisions} != sources
            or len({entry['delivery'] for entry in decisions}) != len(decisions)):
        return None
    refusals = {delivery: refusal_codes.get(entry.get('reason', 'invalid_order'))
                for (_, delivery), entry in rejected.items()}
    return refusals if all(refusals.values()) else None


def receipt_report_script(sources, plans, rejected, saved, codes, refusal_codes):
    refusals = receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes)
    if refusals is None or plans.keys() != saved.keys():
        return None
    audit_plans = {(delivery, order): {'lines': plan['lines'], 'total_value': plan['total_value']}
                   for (order, delivery), plan in plans.items()}
    observed = {(delivery, order): quantities for (order, delivery), (_, quantities) in saved.items()}
    return ('from task_web import checked_delivery_report\n'
            f'result = checked_delivery_report({audit_plans!r}, {observed!r}, {codes!r}, {refusals!r})')


def receipt_api_routes(pages):
    routes = set()
    required_fields = {'deliveryNote', 'warehouseId', 'note'}
    for page in pages:
        for asset in page.get('script_files', ()):
            if urlsplit(asset['url'])[:2] != urlsplit(page['url'])[:2]:
                continue
            for action in asset.get('actions', ()):
                if (action['label'].casefold() != 'lập phiếu nhập kho'
                        or set(action.get('dialog_fields', ())) != required_fields):
                    continue
                for write in action.get('json_writes', ()):
                    match = re.fullmatch(r'(/(?:[\w-]+/)*)\$\{encodeURIComponent\([\w.$]+\.id\)\}(/[\w-]+)',
                                         write['route'])
                    if match and write['method'] == 'POST' and set(write.get('body_fields', ())) == required_fields | {'lines'}:
                        routes.add((urljoin(page['url'], match[1]), match[2]))
    return routes


def receipt_api_script(sources, plans, rejected, codes, refusal_codes, routes, cookie):
    refusals = receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes)
    if refusals is None or not 1 <= len(plans) <= 4 or not cookie:
        return None
    entries = []
    for plan in plans.values():
        targets = [plan['page_url'] + suffix for base, suffix in routes
                   if plan['page_url'] == base + quote(plan['order'], safe='')]
        if len(targets) != 1 or not plan.get('api_order'):
            return None
        entries.append({'plan': plan, 'url': targets[0]})
    return ('from task_web import apply_receipt_api_batch\n'
            f'result = apply_receipt_api_batch({entries!r}, {codes!r}, {refusals!r}, {cookie!r})')


def receipt_html_script(sources, plans, rejected, codes, refusal_codes, cookie, prepared):
    no_close_without_note = any(
        re.search(r'không ghi gì về phần còn thiếu\s*,?\s*thì không đóng\b',
                  ' '.join(source['result'].get('lines', ())), re.I)
        for source in prepared if source.get('tool') == 'read_document'
    )
    refusals = receipt_scope_refusals(sources, plans, rejected, codes, refusal_codes)
    if (not no_close_without_note or refusals is None or not 1 <= len(plans) <= 4 or not cookie
            or any(not plan.get('html_order') or not plan.get('form_arguments') for plan in plans.values())):
        return None
    return ('from task_web import apply_receipt_html_batch\n'
            f'result = apply_receipt_html_batch({list(plans.values())!r}, {codes!r}, {refusals!r}, {cookie!r})')


def verified_receipt_confirmation(confirmation, submitted, plans):
    if not isinstance(confirmation, dict) or not isinstance(submitted.get('fields'), dict):
        return None
    if not all(isinstance(confirmation.get(key), str) for key in ('page_url', 'form_url', 'captured_page')):
        return None
    tables = confirmation.get('preview', ())
    rows = [row for table in tables for row in table]
    if len(tables) != 1 or any(len(row) != 2 for row in rows):
        return None
    preview = dict(rows)
    if len(preview) != len(rows):
        return None
    key = preview.get('Số chứng từ'), preview.get('Số phiếu giao hàng')
    plan = plans.get(key, {})
    if not (suggested := plan.get('form_arguments')) or not confirmation.get('captured_page'):
        return None
    action = suggested['form_url']
    if (confirmation['page_url'] != action or confirmation['form_url'] != action
            or urljoin(submitted.get('page_url', ''), submitted.get('form_url', '')) != action):
        return None
    fields = suggested['fields']
    warehouse = fields.get('kho_nhap', fields.get('warehouse_id'))
    quantities = {f'Số lượng nhập {field.partition("_")[2]}': value for field, value in fields.items()
                  if field.startswith(('nhap_', 'qty_'))}
    if not warehouse or not quantities:
        return None
    expected = {'Số chứng từ': key[0], 'Kho nhập': warehouse, 'Số phiếu giao hàng': key[1], **quantities}
    if 'Ghi chú' in preview:
        expected['Ghi chú'] = ' '.join(submitted['fields'].get('ghi_chu', submitted['fields'].get('note', '')).split())
    if preview != expected or not isinstance(confirmation.get('fields'), dict):
        return None
    return {field: confirmation[field] for field in ('page_url', 'form_url', 'captured_page', 'fields')}


def observed_price_sources(pages):
    """Select the pricing dialog and listing endpoints exposed by the loaded UI."""
    observed = {}
    for page in pages:
        base = page['url']
        assets = [asset for asset in page.get('script_files', ()) if urlsplit(asset['url'])[:2] == urlsplit(base)[:2]]
        routes = {entry['route'] for asset in assets for entry in asset.get('routes', ())}
        for asset in assets:
            for action in asset.get('actions', ()):
                fields = set(action.get('dialog_fields', ())) | set(action.get('conditional_dialog_fields', ()))
                for write in action.get('json_writes', ()):
                    template = re.fullmatch(r'(/(?:[\w-]+/)*[\w-]+)/\$\{([^/{}]+)\}/price', write['route'])
                    if not (template and write['method'] == 'POST' and {'price', 'cost'} <= fields and template[1] in routes):
                        continue
                    collection = template[1]
                    siblings = {name: urljoin(base, route) for name in ('suppliers', 'promotions')
                                if (route := collection.rsplit('/', 1)[0] + '/' + name) in routes}
                    observed[base, write['route'], write['method']] = {
                        'method': write['method'], 'route': urljoin(base, write['route']),
                        'record_binding': action.get('route_values', {}).get(template[2], template[2]),
                        'fields': action['dialog_fields'], 'conditional_fields': action.get('conditional_dialog_fields', ()),
                        'listings': {'products': urljoin(base, collection), **siblings},
                    }
    return next(iter(observed.values())) if len(observed) == 1 else None


def reconciliation_api_reads(base, routes):
    """Resolve collection and detail templates from the loaded client."""
    collections = {}
    for route in routes:
        if re.fullmatch(r'/(?:[\w-]+/)+(?:payment-vouchers|stock-documents|mails)', route):
            name = route.rsplit('/', 1)[-1]
            if name in collections:
                return []
            collections[name] = route
    if collections.keys() != {'payment-vouchers', 'stock-documents', 'mails'}:
        return []
    requests = [('vouchers', urljoin(base, collections['payment-vouchers']), None, None)]
    for kind, resource in (('stock', 'stock-documents'), ('attachments', 'mails')):
        path = collections[resource]
        if not any(re.fullmatch(re.escape(path) + r'/\$\{[^/{}]+\}', route) for route in routes):
            return []
        attachment = None
        if kind == 'attachments':
            candidates = {route.split('${', 1)[0] for route in routes
                          if re.fullmatch(r'/(?:[\w-]+/)+\$\{encodeURIComponent\(\w+\.attachment\)\}', route)}
            if len(candidates) != 1:
                return []
            attachment = urljoin(base, candidates.pop() + '{filename}')
        requests.append((kind, urljoin(base, path), urljoin(base, path + '/{id}'), attachment))
    return requests


def json_stock_listing(pages):
    for page in pages:
        sample = saved_json_sample(page) if page.get('json_path') else {}
        items = sample.get('items', [])
        if (isinstance(items, list) and items
                and all(isinstance(item, dict) and {'id', 'type', 'orderId'} <= item.keys()
                        and item['type'] in {'Nhập kho', 'Xuất trả'} for item in items)
                and sample.get('nextOffset') is None and type(sample.get('total')) is int):
            return page['json_path']
    return None


def reconciliation_listing_reads(pages, scope):
    """Resolve detail batches from observed inventory, inbox and pending-record tables."""
    for page in pages:
        if not (path := page.get('data_path')):
            continue
        for table in page.get('tables', ()):
            count = table.get('row_count', 0)
            if not 1 <= count <= 32 or 'index' not in table or not table.get('first_row_links'):
                continue
            headers = {label.strip().casefold() for label in table['headers']}
            args = {'data_path': path, 'table_index': table['index']}
            if scope and (path, table['index']) == (scope['path'], scope['table_index']):
                yield args, [(scope['scope_column'], 'equals', scope['scope_value']),
                             (scope['state_column'], 'equals', scope['state'])]
            elif {'số chứng từ', 'đơn bán', 'loại'} <= headers:
                yield args, []
            elif {'người gửi', 'tiêu đề', 'tệp kèm'} <= headers:
                yield {**args, 'download_attachments': True}, [('tệp kèm', 'contains', '.xml')]


async def inspect_outputs(environment, paths, requirements, context, trajectory, *, package=None):
    requirements = package_json_requirements(requirements, package)
    if package:
        path, catalog, _, unique_contents = package
        if catalog or unique_contents:
            paths = [*paths, path]
            directory = {'unique_contents': True} if unique_contents else {}
            if catalog:
                directory['allowed_filenames'] = sorted({name for _, name in catalog})
            requirements = {**requirements, path: directory}
    results = await check_outputs(environment, paths, requirements)
    context.metadata["output_checks"] = results
    add_step(trajectory, "system", "Kiểm tra tệp đầu ra trong container.", extra={"output_checks": results})
    return [entry for entry in results if entry["status"] not in {"ok", "check_unavailable"}]


EXPANSION_NOTE_FIELDS = ('keep_notes', 'exclude_notes')


def numeric_expansion_review(plan, write_result):
    try:
        notes = json.loads(write_result.get('stdout') or '{}').get('note_examples')
    except (AttributeError, ValueError):
        return None
    if notes:
        layout = {field: value for field, value in plan.items() if field not in EXPANSION_NOTE_FIELDS}
        return layout, notes


def numeric_expansion_revision(calls, review):
    if len(calls) != 1 or calls[0].function.name != 'write_outputs':
        return None
    try:
        arguments = json.loads(calls[0].function.arguments)
    except (TypeError, ValueError):
        return None
    layout, notes = review
    if not isinstance(arguments, dict) or arguments.keys() != {'exclude_note_numbers'}:
        return None
    numbers = arguments['exclude_note_numbers']
    if (not isinstance(numbers, list) or any(type(number) is not int or not 1 <= number <= len(notes) for number in numbers)
            or len(numbers) != len(set(numbers))):
        return None
    excluded = set(numbers)
    return {**layout,
            'keep_notes': [note for number, note in enumerate(notes, 1) if number not in excluded],
            'exclude_notes': [note for number, note in enumerate(notes, 1) if number in excluded]}


def workbook_tax_excerpt(prepared):
    for source in prepared:
        if source['tool'] != 'read_document':
            continue
        document = source['result']
        text = ' '.join(' '.join(document.get('lines', ())).split())
        clauses = re.split(r'(?<=[.;])\s+', text)
        for index, clause in enumerate(clauses):
            if re.search(r'\b(?:miễn thuế|tax[- ]exempt)\b', clause, re.IGNORECASE):
                context = ' '.join(clauses[max(0, index - 1):index + 2])
                if re.search(r'\b(?:chịu thuế|taxable)\b', context, re.IGNORECASE) and len(context) <= 1800:
                    return {'path': source['arguments']['path'], 'text': context}
    return None


def align_wall_deadline(timeout, wall_deadline):
    clock = asyncio.get_running_loop().time
    remaining = wall_deadline - time()
    deadline = min(timeout.when(), clock() + max(0, remaining))
    if deadline < timeout.when():
        timeout.reschedule(deadline)
    return deadline


async def watch_wall_deadline(timeout, wall_deadline):
    while not timeout.expired():
        align_wall_deadline(timeout, wall_deadline)
        await asyncio.sleep(1)


class MinimalAgentOptions(AgentOptions):
    gateway_retries: int = Field(default=GATEWAY_RETRIES, ge=0, le=GATEWAY_RETRIES)
    max_turns: int = Field(default=MAX_TURNS, gt=0, strict=True)
    enable_thinking: bool = True
    specialist_model: str | None = None
    initial_model: str | None = None
    allow_model_fallback: bool = True
    desktop_trace_frames: bool = False


class MinimalAgent(BaseAgent):
    MODEL_CONNECTION = ModelConnectionSpec(
        base_url_destination_names={"default": None},
        base_url_overrides={("openai", None): None},
        agent_provider_access=ProviderAccess(
            api_key_candidate_names=["OPENAI_API_KEY"],
            base_url_candidate_names=["OPENAI_BASE_URL", "OPENAI_API_BASE"],
        ),
        supported_api_formats=[ModelApiFormat.OPENAI_CHAT_COMPLETIONS],
    )
    capabilities = AgentCapabilities(base_url=True)
    options_model = MinimalAgentOptions
    options: MinimalAgentOptions

    def __init__(self, *args, max_turns: int | None = None, **kwargs):
        if max_turns is not None:
            kwargs["max_turns"] = max_turns
        super().__init__(*args, **kwargs)

    @property
    def max_turns(self):
        return self.options.max_turns

    @staticmethod
    def name():
        return "vnpt-personal-minimal"

    def version(self):
        return "0.372.0"

    async def setup(self, environment):
        self.logs_dir.mkdir(parents=True, exist_ok=True)

    async def run(self, instruction, environment, context):
        clock = asyncio.get_running_loop().time
        usable_seconds = TIME_BUDGET_SECONDS - TIMEOUT_CLEANUP_SECONDS
        deadline = clock() + usable_seconds
        wall_started = time()
        wall_deadline = wall_started + usable_seconds
        connection = self.model_connection
        api_key = connection.api_key
        model = connection.model_id
        models = VNPT_MODELS.intersection(name.strip() for name in os.environ.get("VNPTAI_MODELS", "").split(","))
        if model not in models or not api_key or not connection.resolved_base_url:
            raise ValueError("Track 2 chưa cung cấp cấu hình gateway và model hợp lệ.")

        task_text = instruction.casefold()
        display = LOCAL_DISPLAY.search(instruction)
        remote_desktop = declared_desktop(instruction)
        if remote_desktop and (body_enums := declared_body_enums(instruction)):
            remote_desktop['body_enums'] = body_enums
        local_desktop = bool(display or "xdotool" in task_text)
        desktop = local_desktop or remote_desktop is not None
        app_write = not remote_desktop and requires_web_write(instruction)
        expected_outputs = output_paths(instruction)
        web_workflow = bool(not desktop and expected_outputs and COOKIE_PATH.search(instruction) and TASK_URL.search(instruction))
        web_visual_marks = web_workflow and '✓' in instruction and '✗' in instruction
        web_attachment_rows = web_workflow and reads_web_attachments(instruction)
        xml_reconciliation = bool(web_attachment_rows and re.search(XML_ATTACHMENT, instruction, re.I))
        inbox_day = requested_inbox_day(instruction) if web_workflow else None
        mail_plan_day = inbox_day.isoformat() if inbox_day and re.search(
            r'\bmã thư mới nhất của khách\b', task_text,
        ) else None
        mail_labels = declared_mail_labels(instruction) if web_workflow else ()
        package_path = package_output_path(instruction) if web_workflow else None
        package_names = set()
        service_write = app_write or web_workflow and requires_web_write(instruction, include_form_actions=True)
        web_record_batch = bool(web_workflow and service_write and not web_attachment_rows
                                and re.search(r"\b(?:giá nhập|phiếu nhập|kiểm kê)\b", task_text))
        delivery_receipts = web_record_batch and all(re.search(rf"\b{term}\b", task_text) for term in ('phiếu giao', 'phiếu nhập'))
        price_update = web_record_batch and all(re.search(rf"\b{field}\b", task_text) for field in ('giá nhập', 'giá bán'))
        stock_count = web_record_batch and bool(re.search(r"\bkiểm kê\b", task_text))
        stock_count_window = inventory_count_window(instruction) if stock_count else None
        verify_web_plan = web_workflow and service_write and needs_web_plan(instruction)
        json_outputs = tuple(output for output in expected_outputs if output.lower().endswith(".json"))
        stock_write_scope = declared_stock_write_scope(instruction, json_outputs) if stock_count_window else None
        approval = approval_scope(instruction, json_outputs[0]) if verify_web_plan and len(json_outputs) == len(expected_outputs) == 1 else None
        sales = (order_scope(instruction, inbox_day, json_outputs[0], mail_labels)
                 if web_workflow and service_write and len(json_outputs) == len(expected_outputs) == 1 else None)
        shop_transaction = None
        if web_workflow and service_write and len(json_outputs) == len(expected_outputs) == 1:
            entry = TASK_URL.search(instruction)[0].rstrip('.,;)')
            if scope := discount_scope(instruction, json_outputs[0], entry):
                shop_transaction = ('discount', scope, discount_policy, run_discounts, DISCOUNT_TOOL, DISCOUNT_PROMPT)
            elif scope := refund_scope(instruction, json_outputs[0], entry):
                shop_transaction = ('refund', scope, refund_policy, run_refunds, REFUND_TOOL, REFUND_PROMPT)
            elif scope := warranty_scope(instruction, json_outputs[0], entry):
                shop_transaction = ('warranty', scope, None, run_warranties, WARRANTY_TOOL, WARRANTY_PROMPT)
            elif scope := tender_scope(instruction, json_outputs[0], entry, package_path, mail_labels):
                shop_transaction = ('tender', scope, None, run_tenders, TENDER_TOOL, TENDER_PROMPT)
        x11_ui_report = local_desktop and len(json_outputs) == len(expected_outputs) and bool(
            json_outputs and X11_UI_ONLY.search(task_text)
        )
        x11_reason_codes = set(re.findall(r'`([A-Z0-9]+(?:_[A-Z0-9]+)+)`', instruction)) if x11_ui_report else set()
        screen_decisions = len(x11_reason_codes) >= 2 and bool(X11_RECORD_PREVIEW.search(task_text))
        irreversible_menu = (bool(x11_reason_codes) and not screen_decisions
                             and bool(re.search(r'\bkhông\s+(?:thể\s+)?(?:sửa\s+lại|hoàn\s+tác)\b', task_text)))
        x11_decision_panel = None
        x11_running_balance = False
        x11_reject_marks = []
        x11_document_field = None
        package_reports = {path: fields for path in json_outputs
                           if package_path and (fields := package_report_code_fields(instruction, path))}
        unique_package_contents = bool(package_path and re.search(
            r'\b(?:bản|tệp)\s+trùng\s+nội dung[^.\n]{0,100}\bchỉ\s+(?:nộp|sao chép|giữ)\s+một\b', instruction, re.I,
        ))
        package_output = (package_path, package_names, package_reports, unique_package_contents)
        tree_workflow = False
        if (not desktop and not app_write and not re.search(r"https?://", instruction, re.I)
                and len(json_outputs) == len(expected_outputs) == 1):
            directories = output_directories(instruction)
            tree_workflow = bool(directories or re.search(r"\.(?:gz|log)\b", task_text)
                                 or (source_roots(instruction) and re.search(r"\b(?:nhật ký|logs?)\b", task_text)))
            expected_outputs.extend(directories)
        workbook_reads = []
        if not desktop and not app_write and expected_outputs and all(
            output.lower().endswith((".xlsx", ".xlsm")) for output in expected_outputs
        ):
            workbook_reads = initial_reads(instruction, spreadsheet=True)
        workbook_sources = [json.loads(read.arguments)["path"] for read in workbook_reads if read.name == "read_table"]
        workbook_requirements = workbook_output_requirements(instruction, expected_outputs, workbook_sources)
        workbook_edits = len(expected_outputs) == 1 and any(scope["same_sheets"] for scope in workbook_requirements.values())
        workbook_cancellations = (
            workbook_edits and re.search(r"\b(?:chứng từ|giao dịch|transaction)\b", task_text)
            and re.search(r"\b(?:hủy|huỷ|void|cancel(?:led|ed)?)\b", task_text)
        )
        workbook_period_ledger = (
            workbook_cancellations and re.search(r"\b(?:kỳ kế toán|accounting period)\b", task_text)
            and re.search(r"\b(?:chốt|closing date)\b", task_text)
            and any(scope.get("workbook_edit_ranges_explicit") and len(scope["workbook_edit_ranges"]) == 1
                    for scope in workbook_requirements.values())
        )
        workbook_numeric_expansion = (
            workbook_edits and re.search(r"\b(?:ngoặc|parentheses)\b", task_text)
            and re.search(r"\bmỗi dòng\b", task_text) and re.search(r"\bdạng số\b", task_text)
            and re.search(r"\bkhông có gì khác trên sheet\b", task_text)
            and any(scope['protected_sheets'] and not scope.get('workbook_edit_ranges')
                    for scope in workbook_requirements.values())
        )
        workbook_monthly_maxima = (
            workbook_edits and re.search(r"\b(?:lớn nhất|cao nhất)\b", task_text)
            and re.search(r"\bcùng tháng\b", task_text) and re.search(r"\bđiều chỉnh\b", task_text)
            and any(scope.get('workbook_edit_ranges_explicit') and len(scope['workbook_edit_ranges']) == 1
                    for scope in workbook_requirements.values())
        )
        workbook_steps = list(re.finditer(r"(?m)^[ \t]*(\d+)[.)][ \t]+", task_text)) if workbook_edits else []
        last_workbook_step = workbook_steps[-1] if workbook_steps else None
        workbook_reviewed_updates = bool(last_workbook_step and int(last_workbook_step[1]) > 1 and all(
            re.search(pattern, task_text[last_workbook_step.end():]) for pattern in (
                r"\b(?:phúc khảo|appeal)\b", r"\b(?:trạng thái|status)\b", r"\b(?:muộn nhất|mới nhất|latest)\b",
            )
        ))
        workbook_merged_group_steps = workbook_reviewed_updates and any(
            re.search(rf'(?<!\w){re.escape(label.casefold())}(?!\w)',
                      task_text[workbook_steps[0].end():last_workbook_step.start()])
            for label in re.findall(r'\bcột\s+`([^`\r\n]+)`\s+(?:được\s+)?gộp\s+ô\b', instruction, re.I)
        )
        workbook_plan = ('period_ledger' if workbook_period_ledger else
                         'numeric_expansion' if workbook_numeric_expansion else
                         'monthly_maxima' if workbook_monthly_maxima else
                         'reviewed_updates' if workbook_reviewed_updates else None)
        handwritten_input = bool(re.search(r"\b(?:viết tay|chữ tay|handwritten)\b", task_text))
        document_image_limit = 1 if handwritten_input else 4
        document_reads = []
        if not desktop and not workbook_reads and not re.search(r"https?://", instruction, re.I) and (
            expected_outputs and all(output.lower().endswith((".csv", ".tsv", ".xlsx", ".xlsm", ".txt"))
                                     for output in expected_outputs)
        ):
            document_reads = initial_reads(instruction, local_documents=True, image_limit=document_image_limit)
        document_workflow = bool(document_reads)
        retail_receipts = (receipt_workbook_scope(instruction) if document_workflow and len(expected_outputs) == 1
                           and expected_outputs[0].casefold().endswith('.xlsx') else None)
        standard_csv = (
            document_workflow and len(expected_outputs) == 1 and expected_outputs[0].casefold().endswith('.csv')
            and re.search(r"\b(?:chuẩn\s+csv|(?:phân|ngăn)\s+cách\s+bằng\s+dấu\s+phẩy|rfc\s*4180)\b", task_text)
        )
        handwritten = document_workflow and handwritten_input
        handwritten_names = handwritten and bool(re.search(r"\bhọ\s+(?:và\s+)?tên\b", task_text))
        receipt_columns = set(re.findall(r'\b[\w]+\b', task_text)) if handwritten and standard_csv else set()
        receipt_name_review = handwritten_names and {'so_phieu', 'nguoi_nop'} <= receipt_columns
        receipt_reason_review = bool(receipt_name_review and 'ly_do' in receipt_columns)
        receipt_image_options = {'receipt_image_coordinates': True} if receipt_name_review else {}
        signer_review = document_workflow and bool(SIGNER_REQUEST.search(instruction))
        remote_only = False
        if remote_desktop:
            origin = remote_desktop["origin"]
            remote_only = all(url == origin or url.startswith(origin + "/") for url in TASK_URL.findall(instruction))
        remote_json_workflow = remote_only and bool(json_outputs) and len(json_outputs) == len(expected_outputs)
        desktop_pending_review = remote_json_workflow and bool(re.search(r"\bđang\s+chờ\s+duyệt\b", task_text))
        customer_correspondence = remote_json_workflow and correspondence_task(instruction)
        quotations = remote_json_workflow and quotation_task(instruction)
        if customer_correspondence or quotations:
            remote_desktop["compose_fields"] = True
        credit_review = remote_json_workflow and all(term in task_text for term in ("hóa đơn", "khoản thu", "hạn mức"))
        credit_pending_status = quoted_pending_status(instruction) if credit_review else None

        initial_reason = "gateway_default"
        if self.options.initial_model:
            model = self.options.initial_model
            if model not in models:
                raise ValueError("initial_model phải thuộc danh sách VNPTAI_MODELS.")
            initial_reason = "configured_initial_model"
        elif local_desktop and PRO_MODEL in models:
            model, initial_reason = PRO_MODEL, "desktop_visual_workflow"
        elif app_write and SWIFT_MODEL in models:
            model, initial_reason = SWIFT_MODEL, "web_service_workflow"
        specialist = self.options.specialist_model
        if specialist and specialist not in models:
            raise ValueError("specialist_model phải thuộc danh sách VNPTAI_MODELS.")
        if specialist is None and app_write and self.options.allow_model_fallback and PRO_MODEL in models:
            specialist = PRO_MODEL
        recovery_models = (model,)
        if self.options.allow_model_fallback:
            alternates = (SWIFT_MODEL, FLASH_MODEL, PRO_MODEL) if desktop else (FLASH_MODEL, SWIFT_MODEL, PRO_MODEL)
            recovery_models = tuple(dict.fromkeys((model, *(name for name in alternates if name in models))))
        budget = shared_budget(connection.resolved_base_url, api_key, models)
        system_prompt = WORKBOOK_PROMPT if workbook_reads else SYSTEM_PROMPT
        if workbook_requirements:
            workbook_copies = {output: scope["workbook_source"] for output, scope in workbook_requirements.items()}
            system_prompt += (
                " Nạp workbook nguồn ở chế độ sửa để lưu bản sao vào đích theo cặp đường dẫn: "
                + json.dumps(workbook_copies, ensure_ascii=False)
                + ". Khi script báo sheet bị thiếu hoặc đổi, sửa lại từ workbook nguồn rồi ghi lại."
            )
        if workbook_edits:
            system_prompt += (
                " Dùng write_outputs với workbook_script là Python thuần. Biến workbook đã mở từ nguồn, "
                "truy cập workbook[tên sheet] và cập nhật trực tiếp. Công cụ tự kiểm rồi lưu. "
                "Nếu ghi chú trong một cột quyết định cách tính, gọi classify_workbook_notes(sheet, classifications, "
                "column=..., first_row=..., last_row=...) trong workbook_script. classifications là dict ghi chú "
                "nguyên văn → loại theo nghĩa, gồm cả ghi chú trung tính. Hàm trả loại theo số dòng, bỏ ô trống "
                "và báo số dòng còn thiếu phân loại. Dùng kết quả này để tổng hợp và ghi lại tệp đích. "
                "Khi đề giới hạn ô được sửa, truyền workbook_edit_ranges theo đúng vùng đích đã đọc, "
                "gồm tên sheet và địa chỉ A1 hữu hạn. Dùng nhiều vùng nếu cần. Công cụ đối chiếu các ô, kiểu và vùng gộp "
                "ở ngoài phạm vi với workbook nguồn. Khi tính tổng, lưu bảng trung gian theo khóa, số tiền đã chuẩn hóa "
                "và lý do giữ hoặc loại rồi đối chiếu lại trước khi ghi."
            )
            if fixed_ranges := next((scope["workbook_edit_ranges"] for scope in workbook_requirements.values()
                                    if scope.get("workbook_edit_ranges_explicit")), None):
                system_prompt += " Vùng ghi đã nêu trong đề: " + json.dumps(fixed_ranges, ensure_ascii=False) + "."
            if workbook_reviewed_updates:
                system_prompt += (
                    " Dùng workbook_script cho các việc trước bước áp dụng phiếu, theo đúng thứ tự đề. "
                    "Sửa biến workbook đã mở, đọc giá trị mới ở mỗi việc. Giao việc cuối và thao tác lưu cho công cụ. "
                    "Truyền reviewed_updates cho bước cuối và chép nguyên văn từng trạng thái vào apply hoặc ignore "
                    "theo nghĩa toàn câu. Trường hợp câu có phủ định hoặc bác một đề nghị, xác định đối tượng bị bác "
                    "và hiệu lực của quyết định sửa điểm sau cùng. Công cụ chọn ngày muộn nhất trong các phiếu áp dụng, "
                    "ghép theo mã, giữ nguyên sheet phiếu và đọc lại các thay đổi của cả hai giai đoạn."
                )
            if workbook_merged_group_steps:
                system_prompt += (
                    " Với cột phân nhóm đã gộp ô, lấy nhóm từng dòng bằng "
                    "workbook_merged_column(sheet, column), trả dict số dòng → giá trị ô neo trong vùng gộp. "
                    "Ngoài vùng gộp, đọc ô của chính dòng đó. Đối chiếu số dòng đủ điều kiện theo từng nhóm "
                    "trước khi tính cực đại, điền điểm hoặc lọc theo lớp."
                )
            if workbook_period_ledger:
                system_prompt += (
                    " Khi write_outputs chấp nhận period_ledger, truyền vị trí cột, phạm vi dòng của nhật ký, "
                    "ngày bắt đầu kỳ đầu và phân loại nguyên văn từng ghi chú trong text_profiles. "
                    "Mỗi ghi chú thuộc một nhóm keep, exclude hoặc cancel. Tách trường hợp đã hoàn tất, chưa hoàn tất "
                    "và phủ định theo quy định. Dùng read_table bổ sung cột hoặc dòng chưa thấy. "
                    "Sau khi công cụ tính tổng và lưu, kiểm bảng tổng cùng các mã đã loại."
                )
                if journal_rows := workbook_requirements[expected_outputs[0]].get('workbook_journal_rows'):
                    system_prompt += (
                        f" Phạm vi dữ liệu nhật ký theo đề là từ dòng {journal_rows[0]} đến dòng {journal_rows[1]}. "
                        "Công cụ đọc đủ phạm vi này. Phân loại cả ghi chú ở các dòng cuối."
                    )
            if workbook_cancellations:
                system_prompt += (
                    " Trước khi tính tổng theo kỳ, đọc các ghi chú nguyên văn trong text_profiles "
                    "và phân loại theo quy tắc trong đề. Nếu danh sách chưa đủ, đọc riêng cột ghi chú. "
                    "Trong write_outputs.workbook_script, dùng workbook_cancelled_ids(identifiers, cancellation_notes). "
                    "identifiers là các mã trên mọi dòng dữ liệu của phạm vi đề, trước khi lọc kỳ. cancellation_notes "
                    "là dict số dòng → ghi chú của các dòng được xác định là phiếu hủy. Hàm tìm mã cả trước và sau "
                    "chữ hủy, báo dòng không khớp hoặc khớp nhiều mã. Đối chiếu các dòng đó với nguồn. "
                    "Dùng workbook_record_key(mã) cho cả kiểm trùng và kiểm tập mã đã hủy. Nếu đề hủy cả chứng từ "
                    "gốc, áp dụng tập mã này cho mọi bản nhập trùng trước khi cộng và kiểm kết quả."
                )
            if re.search(r"\b(?:lớn nhất|cao nhất)\b", task_text) and re.search(r"\bcùng tháng\b", task_text):
                system_prompt += (
                    " Khi cần giá trị cực đại theo nhóm sau điều chỉnh theo tháng, workbook_script có "
                    "monthly_group_maxima(rows, transfers). Mỗi dòng là (số dòng gốc, nhóm đã chuẩn hóa, "
                    "(năm, tháng), loại 'base'/'adjustment'/'skip', số tiền đã quy đổi theo tháng của dòng). "
                    "Mỗi chuyển nhóm là (nhóm cũ, nhóm nhận, (năm, tháng) hiệu lực). Hàm cộng điều chỉnh "
                    "vào dòng gốc trước khi chuyển nhóm, trả row và total của dòng cực đại từng nhóm. "
                    "Phân loại ghi chú trước khi ghép chuyển nhóm. Ghi đúng cột đích theo đề."
                )
            if workbook_monthly_maxima:
                system_prompt += (
                    " Nếu write_outputs chấp nhận monthly_maxima, cung cấp các cột dữ liệu, quy ước ghi tiền và "
                    "nhóm của tất cả ghi chú nguyên văn đã thấy. Đọc nghĩa của cả câu, kể cả cụm phủ định. "
                    "Nếu đề có bảng chuyển nhóm và tỷ giá, truyền vị trí dòng dữ liệu đầu tiên cùng các cột tương ứng. "
                    "Công cụ đọc trực tiếp các sheet nguồn, quy đổi, tính lại và xác minh cột đã lưu."
                )
            if re.search(r"\b(?:ngoặc|parentheses)\b", task_text) and re.search(r"\bmỗi dòng\b", task_text):
                system_prompt += (
                    " Khi tách nhiều mục trong một ô thành từng dòng, workbook_script có "
                    "expand_workbook_items(rows, parse_item, include_notes). rows là các cặp khóa nhóm và ô nguồn "
                    "theo thứ tự đọc. parse_item nhận phần giá trị trước ghi chú, trả mã ở kiểu dữ liệu đề yêu cầu "
                    "hoặc None nếu chưa đọc được. include_notes ánh xạ ghi chú nguyên văn sang True để giữ hoặc False "
                    "để bỏ, dựa vào các ghi chú đã đọc. Hàm tách tại dấu phẩy, chấm phẩy hoặc xuống dòng ngoài ngoặc, "
                    "giữ thứ tự, khử trùng theo khóa nhóm và tạo một cặp (khóa, None) khi nhóm không còn mục."
                )
            if workbook_numeric_expansion:
                system_prompt += (
                    " Khi write_outputs chấp nhận numeric_expansion, cung cấp các sheet, khoảng dòng, cột khóa và cột mục, "
                    "tiêu đề và tiền tố theo đề. Phân loại toàn bộ embedded_notes quan sát được thành keep_notes "
                    "hoặc exclude_notes theo nghĩa đầy đủ, kể cả ghi chú có phủ định. Công cụ ghi khóa trên từng dòng."
                )
        if web_workflow:
            system_prompt = WEB_RECORD_BATCH_PROMPT if web_record_batch else WEB_WORKFLOW_PROMPT
            if service_write and xml_reconciliation:
                system_prompt = (
                    "Dùng tệp và giao diện dịch vụ do đề cung cấp. Giữ nguyên tệp nguồn. Không truy cập bộ chấm hoặc lời giải mẫu. "
                    "Giữ cookie trong container và chỉ gửi đến origin đã quan sát. Dùng các bảng đã lưu để chọn "
                    "riêng hàng trong phạm vi và đang chờ. "
                    "Gộp lần đọc chi tiết theo từng bảng, bật download_attachments cho thư. "
                    "Dùng load_web_records đọc toàn bộ bảng danh sách và bảng chi tiết trong cùng script. "
                    "Khi một trang chi tiết khớp duy nhất với hàng danh sách đã đọc, definitions giữ thêm các trường còn thiếu "
                    "từ hàng đó. listing_rows[].fields giữ nguyên các ô gốc, gồm khóa nối và loại chứng từ. "
                    "Trong Python, bảng có headers và rows. Mỗi hàng là danh sách ô, dùng dict(zip(headers, row)). "
                    "Cộng mọi lần nhập hoặc trả theo khóa đơn gốc và mã hàng. Theo dõi mọi mã chứng từ đã tính. "
                    "Nếu có source_data['stock_movements'], dùng các trường order, product, quantity, document và kind "
                    "để cộng trừ trong script. Giữ mỗi dòng của mỗi chứng từ và đối chiếu đủ lô nguồn. "
                    "source_data['stock_totals'] gộp theo (mã đơn, mã hàng), có total và references. "
                    "Đối chiếu các mã chứng từ đã tính với danh sách nguồn trước khi dùng. "
                    "Báo lỗi khi mã đơn hay mã hàng của dòng chi tiết bị thiếu sau phép nối. Nếu tất cả tổng kho "
                    "bằng 0 dù nguồn có phiếu nhập, mở một trang chi tiết và đối chiếu phép nối trước khi ghi. "
                    "Nếu trang đầu tải JavaScript, gộp GET danh sách phiếu, chứng từ kho và thư theo các route đọc "
                    "trong script_files. Dùng json_path hoặc fetch_json_pages trong script để nối đủ hàng. "
                    "Dùng read_web để lưu danh sách phiếu, danh sách kho, chi tiết hết các chứng từ kho và XML thư. "
                    "Công cụ chuẩn hóa dữ liệu JSON từ các lô đã lưu. Gửi thao tác API bằng fetch_json hoặc submit_web_json. "
                    "Nếu chứng từ kho trong danh sách chỉ có mã, đọc chi tiết cho mọi mã khớp với đơn cần xử lý "
                    "theo route chi tiết đã thấy. Đọc toàn bộ dòng chi tiết cho từng mã, rồi gộp theo khóa đơn. "
                    "Khi JSON thư chỉ trả tên XML, đọc các trang thư với download_attachments=true và "
                    "attachment_template lấy từ JavaScript, thay biểu thức mã hóa tên tệp bằng {filename}. "
                    "build_json nạp sẵn source_data['invoices'] khi đã tải được XML đã nhận dạng. Dùng "
                    "i['seller']['mst'], i['header']['khhdon'], i['header']['shdon'], i['header']['sopo'] "
                    "và int(i['payment']['tgtttbso']). Mỗi hóa đơn giữ message_url, message_fields và file_path. "
                    "Nối qua mã đơn gốc trong XML, số chứng từ và bảng thư. Kiểm đủ từng thành phần khóa ghép "
                    "và khóa duy nhất. Nếu toàn lô không khớp dòng sổ, đối chiếu từng cột trên một cặp có thật. "
                    "Đọc XML gốc cho tệp chưa có bản ghi nhận dạng, theo đúng nhánh và chữ hoa thường của thẻ. "
                    "Chỉ in số dòng, mã ghép được và lỗi cụ thể khi kiểm tra. Giữ toàn văn trong các tệp đã tải. "
                    "Trong chỉ mục PDF, dùng các dòng marked_rows có mark=selected riêng cho từng bảng khi có ô đánh dấu. "
                    "Có thể dùng selected_pdf_rows(index_path, active_label=nhãn_trong_quy_chế) để lấy dict theo tên PDF, "
                    "mỗi giá trị là các dòng chọn bằng dấu hoặc bằng nhãn chữ. "
                    "Với trạng thái bằng chữ, dùng row_preview hoặc pages[].text trong index_path để chọn dòng theo quy chế. "
                    "build_json nạp source_data['purchase_orders'] theo tên PDF khi có chỉ mục đơn. Dùng sellers[].tax_id và "
                    "items[].quantity, unit_price, line_total. items[].codes giữ các cách OCR đọc mã hàng. "
                    "Nếu hai lần đọc khác nhau, đối chiếu mã và tên hàng với chứng từ kho và ảnh PDF. "
                    "Báo lỗi dữ liệu khi chưa xác định được người bán hoặc dòng được chọn. "
                    "Xem ảnh riêng khi chỉ mục thiếu hoặc "
                    "có số mâu thuẫn. Đối chiếu số lượng nhân đơn giá với thành tiền khi nguồn có cả ba. "
                    "build_json có source_data['ledger_rows'] khi nhận diện được sổ và ngày chốt. Danh sách đã lọc theo ngày, giữ nguyên "
                    "cột và kiểu chuỗi từ CSV. Lọc trạng thái rồi tính theo khóa ghép đầy đủ và dấu hạch toán. "
                    "Dùng source_data['settlements'] nếu có mã phiếu, với remaining và references đã tính từ khóa "
                    "người bán, ký hiệu và số hóa đơn. "
                    "signed_totals(rows, key_fields, sign_field=..., value_field=..., signs=..., reference_field=...) "
                    "trả dict khóa tuple, mỗi giá trị có total và references. Lọc trạng thái và ngày trước khi gọi. "
                    "Tính số dư nguyên và giữ mã mọi dòng đã tính cho mỗi bản ghi, kể cả khi bị từ chối theo điều kiện khác. "
                    "Tính toàn bộ kết quả theo thứ tự ưu tiên của quy chế. "
                    "Ghi kế hoạch gồm bản ghi, kết quả, địa chỉ và mã thư gốc vào /tmp, rồi gán kết quả đúng cấu trúc "
                    "cho result trong build_json để lưu và mở lại báo cáo sớm. Kiểm tập mã trong result bằng đúng "
                    "tập mã còn chờ thuộc phạm vi đã chọn từ danh sách. Truyền Python thuần cho build_json. "
                    "Lưu và kiểm báo cáo trước khi ghi quyết định hoặc gửi thư. Dùng dữ liệu trong báo cáo đã kiểm "
                    "để thực hiện thao tác. Khi form hiện trang xác nhận, "
                    "có thể dùng submit_checked_form trong update_web_state với expected_preview là nhãn và giá trị "
                    "đã thấy trên trang xác nhận, gồm mã bản ghi và mã lý do nếu có. Khi dùng submit_form và fetch_page "
                    "có sẵn trong update_web_state, cookie theo origin được giữ. Form POST đã quan sát có thể "
                    "xác nhận tự động khi đủ nhãn, giá trị và cùng đích. Nếu response còn confirmation, đối chiếu "
                    "preview rồi gửi form xác nhận với captured_page và các trường trả về. "
                    "Đọc lại từng quyết định đã lưu. Nếu phải trả lời thư, dùng form gửi thư đã quan sát, điền người gửi "
                    "và mã từ đúng thư gốc, xác nhận đủ bước và kiểm bằng chứng đã gửi một lần. "
                    "Với giao diện JavaScript, gửi JSON theo đúng action và payload quan sát trong mã giao diện, "
                    "rồi GET trạng thái hoặc hộp thư đã gửi bằng endpoint đọc của giao diện. "
                    "Trong update_web_state, sau khi đọc lại toàn bộ quyết định và xác nhận các thư cần gửi, "
                    "gán verified_records là dict theo mã bản ghi, giá trị là trạng thái và mã lý do đã đọc lại "
                    "với tên trường giống báo cáo. Nếu còn thiếu quyết định hoặc thư, in đúng mã còn thiếu."
                )
            if web_record_batch:
                system_prompt += " " + WEB_RECORD_BATCH_GUIDANCE
                if price_update:
                    system_prompt += (
                        " Với mỗi dòng thông báo, xác định theo quy chế giá nào được sửa trước khi tính giá mới. "
                        "Phân biệt giữ nguyên cả hai giá với chỉ giữ giá bán. Khi quy chế cấm cập nhật mặt hàng, "
                        "kể cả khi ảnh thông báo đưa giá mới, giữ cả giá nhập và giá bán và không gửi POST cho mã đó. "
                        "Khi quy chế cho đổi giá nhập và giữ giá bán, gửi đúng giá nhập mới với giá bán cũ. "
                        "Danh sách đổi hoặc giữ giá bán trong JSON chỉ dùng để báo cáo. "
                        "Lưu before và planned trước lần ghi đầu, gồm cả hai giá cho từng mã, kể cả khi một giá giữ nguyên. "
                        "Dùng from task_web import compare_saved_fields với before, planned, read_back dạng dict mã → dict "
                        "giá trị chuẩn hóa và report_field là trường giá bán. Trước POST, truyền before làm read_back "
                        "để lấy tập mã cần ghi từ unverified. Sau GET, dùng giá thực đọc lại để kiểm cả mã được sửa và mã "
                        "phải giữ nguyên. Dùng changed và unchanged cho JSON, kèm căn cứ của mục giữ nguyên."
                    )
                if stock_count:
                    system_prompt += (
                        " Khi quy chế yêu cầu quy ngược số dư về cuối ngày kiểm kê, dùng "
                        "from task_web import balances_at_cutoff. snapshot là dict (kho, mã_hàng) → tồn hiện tại. "
                        "movements gồm ((kho, mã_hàng), ngày, biến động có dấu, tham chiếu), đã lọc đúng "
                        "trạng thái theo quy chế và đọc đủ trang. Truyền cutoff và snapshot_date, lấy at_cutoff "
                        "và movements theo từng khóa. So với số kiểm đếm để tính chênh lệch trước khi ghi. "
                        "Kiểm riêng các dòng không rõ dấu hoặc ngày trong danh sách gốc. "
                        "Khi lập phiếu qua submit_form trong script, đặt capture_forms=True ở mọi lần gửi đầu. "
                        "Nếu trả confirmation, kiểm mã hàng, kho và số lượng trên preview. Dùng captured_page "
                        "đã trả về để gửi form xác nhận cùng trường ẩn. URL của phản hồi POST có thể không mở được "
                        "bằng GET. Kiểm phiếu đã lập trên danh sách theo số biên bản rồi mới cập nhật báo cáo. "
                        "Với form bảng có trường riêng theo mã hàng, trước POST đầu tiên dùng "
                        "from task_web import plan_filtered_form_posts. Truyền URL trang tồn, filters theo "
                        "tên trường GET đã thấy, row_fields là tên trường trên form → delta cho mọi mã cần đổi, "
                        "shared_fields gồm các giá trị chung đã thấy, kể cả số biên bản, và page_field là tên tham số "
                        "trang trên liên kết. Hàm đọc các liên kết cùng phạm vi và kiểm đủ trường của cả lô. "
                        "Dùng từng bộ page_url, form_url và fields trả về để gọi submit_form. Chỉ truyền các ô nhập "
                        "và số biên bản. Bỏ trường ẩn khỏi fields để dùng đúng phạm vi do form cung cấp. Nếu đang tiếp tục "
                        "sau lỗi, đối chiếu các phiếu đã lưu rồi lập kế hoạch chỉ cho các dòng còn thiếu."
                    )
                    if stock_write_scope:
                        system_prompt += (
                            " Dùng cùng danh sách chênh lệch để ghi báo cáo và lập phiếu. Khi đã lưu báo cáo, "
                            "đối chiếu từng mã và số lượng trước POST. Nếu dữ liệu nguồn làm thay đổi bản tính, lưu "
                            "báo cáo đã đối soát trước khi gửi các phiếu còn thiếu."
                        )
                    if stock_count_window:
                        cutoff, snapshot_date = stock_count_window
                        system_prompt += (
                            f" Lọc danh sách chứng từ theo kho và khoảng sau {cutoff} đến hết {snapshot_date} "
                            "ngay khi thấy form GET, trước khi đọc trang kế tiếp hoặc tính chênh lệch. Trong script "
                            "dùng from task_web import fetch_filtered_page. Truyền URL trang danh sách và dict "
                            "tên trường lọc đã thấy → kho và cả hai mốc ngày theo định dạng của giao diện. Hàm giữ "
                            "trường ẩn và các bộ lọc đã có trên URL. Nếu trang chỉ ghi tham số trong hướng dẫn, dùng "
                            "urlencode cho các tham số đã thấy. Kiểm ngày nhỏ nhất, lớn nhất, kho và số dòng sau lọc. "
                            "Nếu còn nhiều trang, dùng fetch_numbered_pages(trang_đã_lọc, page_field=...) từ "
                            "task_web để theo liên kết đã quan sát, sau đó kiểm số chứng từ duy nhất. "
                            "Mở chi tiết các chứng từ phù hợp theo link trên dòng, "
                            "rồi dùng stock_ledger_movements(load_web_records(batch_index_path), signs=..., "
                            "expected_documents=...) để bóc dòng và kiểm đủ chứng từ. Với trang JSON riêng, dùng dict "
                            "URL → dữ liệu JSON đã đọc. expected_documents gồm các cặp "
                            "(kho, số chứng từ) trong danh sách đã lọc đúng ngày và loại có tính. Nếu số chứng từ chỉ "
                            "hiện trong tiêu đề trang chi tiết, truyền dict link chi tiết đã đọc trên dòng danh sách "
                            "→ (kho, số chứng từ). Kết quả truyền thẳng "
                            "cho balances_at_cutoff. Nếu giao diện đọc phiếu kho bằng API, dùng stock_api_movements "
                            "từ task_web với URL danh sách, detail_template đã thấy (thay vị trí mã phiếu bằng {id}), "
                            "warehouse, cutoff, snapshot_date, signs theo loại phiếu và cookie_file. Hàm đọc các trang "
                            "và bắt buộc lấy đủ dòng hàng của từng phiếu trong phạm vi. Dùng trực tiếp kết quả này "
                            "cho balances_at_cutoff trong cùng script tính trước khi lập phiếu. "
                            "Trước lần gửi đầu tiên, chạy from task_web import plan_stock_count_adjustments. "
                            "Truyền counted là dict (kho, mã_hàng) → số kiểm đếm của các dòng đủ điều kiện, "
                            "balances là kết quả balances_at_cutoff, loss_rates là dict theo cùng khóa, "
                            "chỉ có mã thuộc đơn vị và nhóm có định mức theo quy chế; chia phần trăm cho 100. "
                            "In bảng kiểm cho từng mã gồm số đếm, tồn ngày chốt, delta và loss_limit. "
                            "Dùng chính delta khác 0 để lập phiếu và within_loss_limit để chọn mã phân loại theo "
                            "quy chế. Giữ bảng này trước lần ghi để đối chiếu số phiếu và báo cáo sau đó."
                        )
                if delivery_receipts:
                    system_prompt += (
                        " Nếu quy trình giới hạn theo số còn phải giao, dùng plan_capped_receipt từ task_web sau "
                        "khi kiểm hợp lệ phiếu giao và đơn mua. Đọc chi tiết mọi đơn trong một lô read_web. "
                        "Dùng receipt_order_rows(page) từ task_web để lấy order_rows trực tiếp từ bảng đơn trước POST. "
                        "Lấy page từ load_web_records(batch_index.path) hoặc tệp JSON data_path của read_web. "
                        "Truyền delivery_rows với counted, damaged từ số đếm trên phiếu giao. Lưu order_rows cùng plan "
                        "của từng cặp trước khi gửi và dùng chính lines[*].to_receive để lập phiếu. "
                        "Nếu read_web trả receipt_plans, đối chiếu mã, ảnh nguồn, trạng thái đơn và kho rồi dùng lại "
                        "từng dòng đã tính ở đó cho cả phiếu nhập và thống kê chênh lệch. "
                        "Chỉ điền các dòng có số thực nhập lớn hơn 0, "
                        "phân biệt captured_page của phiếu đã lưu với confirmation. Chỉ gửi xác nhận khi công cụ có "
                        "confirmation. Khi phản hồi đã lưu, mở chứng từ mới đọc lại thay vì gửi lại form nhập. "
                        "bỏ các trường số lượng tùy chọn bằng 0 và giữ chúng trong kế hoạch đối soát. Sau khi lưu, dùng "
                        "reconcile_delivery_receipts từ task_web. plans là dict khóa (số phiếu giao, số đơn mua) → plan "
                        "đã lưu trước POST. saved_receipts dùng cùng khóa, mỗi giá trị là dict mã hàng → số nhập đọc trên "
                        "các dòng phiếu nhập đã lưu, có thể đọc từ tables của phản hồi form nếu đủ dòng. "
                        "Nếu kiểm bằng cùng đơn mua và chưa có phiếu khác xen vào, dùng receipt_quantities_from_orders "
                        "với order_rows ban đầu và receipt_order_rows của trang vừa đọc lại. Nếu lệch, kiểm số phiếu và các dòng thực lưu "
                        "trước khi quyết định sửa hoặc hủy. discrepancy_codes ánh xạ damaged, excess và shortage đến mã theo "
                        "quy trình. Dùng discrepancies và total_value để ghi báo cáo. Nếu có unverified, kiểm lại đúng "
                        "số phiếu và các dòng thực lưu trước khi kết luận. Sau đó đọc lại tất cả dòng đơn. "
                        "Nếu quy trình chỉ cho đóng khi còn thiếu và nhà cung cấp xác nhận sẽ không giao tiếp, dùng "
                        "check_receipt_close(plan, read_back, final_delivery_note=...). read_back là số đã nhận "
                        "đọc lại theo từng dòng. Chỉ truyền final_delivery_note khi nguyên văn phiếu nói rõ phần "
                        "còn thiếu sẽ không giao. Nếu can_close=true và form cần lý do dạng văn bản, dùng kết quả "
                        "close_reason làm giá trị trường lý do. Giữ nguyên ý phần còn thiếu sẽ không giao tiếp. "
                        "Mã đối soát và mã từ chối chỉ dùng theo các trường quy chế chỉ định. "
                        "Sau khi đóng, đọc lại đúng đơn và đối chiếu trạng thái cùng lý do đã lưu nếu hiển thị."
                    )
            if mail_labels:
                system_prompt += " Mỗi thư được yêu cầu phải có một dòng riêng cho từng nhãn nguyên văn: " + ", ".join(mail_labels) + "."
                if re.search(r'<số (?:tiền|nguyên)>\s+đ\b', task_text):
                    system_prompt += " Dòng số tiền dùng chữ số liền nhau, theo sau là một dấu cách và đơn vị đ."
            if re.search(r'\b(?:tháng dương lịch|tháng [^.\n]{0,35}theo lịch)\b', task_text):
                system_prompt += (
                    " Khi tính số tháng theo lịch, dùng from task_web import add_calendar_months, parse_calendar_date. "
                    "Hàm nhận ngày dạng chuỗi hoặc date và trả date. Đọc bảng thời hạn và bảng lịch sử nguồn trước khi tính."
                    " Khi quy chế quy định thay mốc và hợp nhất các khoảng, dùng calendar_expiry(start, months, "
                    "reset_dates=[], extension_periods=[]) từ task_web hoặc trực tiếp trong build_json. "
                    "Lọc riêng các sự kiện được phép thay mốc và các khoảng được phép gia hạn theo quy chế. "
                    "Đối soát một mục có thay mốc và một mục có khoảng giao nhau nếu nguồn có các tình huống đó."
                )
            if re.search(r'\b(?:phần còn|số lượng còn)\s+giao\b', task_text):
                system_prompt += (
                    " Khi chính sách có thay thế rồi hủy lần thay thế gần nhất, dùng from task_web import remaining_quantities. "
                    "Hàm nhận initial là dict theo khóa nghiệp vụ gốc, revisions là cặp (khóa, số lượng mới hoặc None khi hủy) "
                    "đã lọc và xếp thứ tự theo quy chế, fulfilled là cặp (khóa, số lượng) đã lọc theo đúng chứng từ, "
                    "trạng thái và ngày. Dùng khóa ghép mã hàng và kho khi quy chế tính riêng từng kho. "
                    "Hàm trả phần còn lại từng khóa. Cộng theo mã hàng sau khi đối trừ từng kho."
                )
        if verify_web_plan:
            system_prompt += (
                " Trước lần ghi đầu tiên vào dịch vụ, tính các giá trị sẽ gửi bằng dữ liệu mới nhất, rồi gọi record_web_plan. "
                "Đối chiếu giá trị đã chọn với giá trị nguồn có thể mâu thuẫn và kiểm các điều kiện tính trên cả nhóm bản ghi. "
                "Lưu riêng thao tác, giá trị, mã dòng và căn cứ, kể cả quyết định không gửi. "
                "Đọc lại kế hoạch đã lưu để thực thi trong lượt kế tiếp."
            )
            if mail_plan_day:
                system_prompt += (
                    " Trước khi chốt kế hoạch, duyệt từng người gửi trong latest_by_sender. "
                    "Đối chiếu tiêu đề và nguyên văn thân thư, gồm cả thư không có tệp. "
                    "Khi tiêu đề xác nhận đặt hàng và thân thư có số lượng cụ thể cùng yêu cầu phản hồi, "
                    "đánh giá theo điều kiện lập đơn trong đề. Phân biệt với thư nói rõ chưa đặt hoặc chỉ hỏi giá. "
                    "Kiểm riêng phạm vi gửi thư. Khi đề yêu cầu đặt hàng hoặc báo tổng tiền, thư chỉ hỏi đơn giá "
                    "không đủ điều kiện gửi nếu không có yêu cầu báo tổng tiền. "
                    "Lập phản hồi cho trường hợp cần gửi, và ghi mã thư mới nhất cùng lý do loại trong checks."
                )
        if tree_workflow:
            system_prompt = (
                "Thực hiện đề trong container. Không đọc bộ chấm, lời giải mẫu hay truy cập mạng. "
                "Giữ nguyên mọi nguồn. Chỉ ghi ở /tmp và đích theo đề. "
                "Dùng run_shell với python3 theo lô. Ưu tiên chỉ mục đã trích trong container nếu có. "
                "Gọi công cụ cho đến khi tạo và kiểm đủ kết quả thực. Lưu script ở /tmp để sửa và chạy lại. "
                "Tạo bản đầu bằng write_outputs trong 6 lượt đầu, sau đó đối soát. "
                "Khi chọn phiên bản, trích ngày theo đúng NHÃN có hiệu lực, kể cả ngày viết bằng chữ "
                "hay bị xuống dòng. Tuyệt đối tránh lấy max mọi ngày trong tệp vì ngày nháp có thể muộn hơn. "
                "Với bảng tra, dùng csv.DictReader, kiểm tra cột, dấu phân cách, ngày và toàn bộ khóa ghép. "
                "Đường dẫn cần kiểm: " + ", ".join(expected_outputs) + ". "
                "Gom bản trùng theo hash trước khi đọc, giữ ánh xạ tới mọi đường dẫn. Trích chữ PDF theo lô "
                "bằng pdftotext -layout input.pdf - (bắt buộc dấu - cuối để tránh tạo .txt cạnh nguồn). "
                "Nếu thiếu chữ, render các trang scan bằng pdftoppm vào /tmp và OCR hàng loạt bằng "
                "OMP_THREAD_LIMIT=1 tesseract page.png stdout -l vie+eng. Đọc mọi sheet và XML DOCX/XLSX để giữ "
                "cả dấu gạch bỏ. Lưu chỉ mục đường dẫn → nội dung theo trang ở /tmp, "
                "chỉ xem ảnh cho phần chưa rõ. Với gói nén, kiểm toàn vẹn và quyền trước khi ghi, "
                "phân biệt phạm vi kiểm checksum với phạm vi khôi phục. Bản toàn phần thay thế toàn bộ "
                "trạng thái cũ: chọn bản hợp lệ gần nhất tại mốc rồi chỉ nối các gói tăng dần thuộc chuỗi đó. "
                "Kiểm tra điều kiện của từng gói cha trước khi áp gói con, giữ đường dẫn con và áp dấu xóa "
                "đúng cấp. Tính trạng thái cuối trong bộ nhớ trước khi sao chép, tránh tệp sót từ lần trước. "
                "Với log, đọc cả file nén và xoay vòng kể cả tên ghi ngày trước, đổi múi giờ trước khi lọc "
                "ngày, kiểm dòng chưa parse theo định dạng. Tách giờ có hoạt động khỏi tập lỗi cần đếm. "
                "Khi tìm khoảng thiếu, nếu quy chế miễn trừ bảo trì thì trừ các giờ được miễn theo từng "
                "dịch vụ trước khi ghép giờ thiếu liên tiếp và xét độ dài tối thiểu. "
                "Khi xuất toàn bộ cấu hình, dùng shutil.copytree(..., dirs_exist_ok=True) sao chép toàn bộ "
                "cây gốc trước khi sửa bản sao, kể cả tệp ẩn và đuôi ngoài ví dụ. So diff từng khóa và kiểm "
                "thứ tự trường cron (phút, giờ, ngày, tháng, thứ). "
                "Dùng write_outputs sớm để ghi cả cây đích nếu có và báo cáo từ cùng kế hoạch. "
                "Chỉ tạo thư mục cha khi có tệp cần ghi, trừ khi đề yêu cầu thư mục rỗng. "
                "Mở lại JSON và so danh sách đường dẫn thực với kế hoạch, kiểm hash bản sao và sửa sai lệch."
            )
        if document_workflow:
            system_prompt = DOCUMENT_PROMPT + (" " + HANDWRITTEN_FIELDS if handwritten else "")
            if standard_csv:
                system_prompt += (
                    " Ghi CSV bằng csv.writer với newline='' để giữ nguyên ranh giới cột khi trường chứa dấu phẩy, "
                    "dấu ngoặc kép hoặc xuống dòng. Đọc lại bằng csv.reader và so số cột từng dòng với tiêu đề."
                )
        if screen_decisions:
            system_prompt = (
                "Thao tác với ứng dụng X11 qua ảnh màn hình, chuột và bàn phím. Đọc các tệp nguồn được nêu trong đề. "
                "Nút từ chối có thể lưu ngay mã mặc định hoặc mã của hàng trước. "
                "Dùng view_screen theo DISPLAY trong đề. Gộp bấm nút và chụp ảnh sau bấm trong cùng lời gọi. "
                "Ưu tiên click_label với nút hoặc tab có chữ. Công cụ tìm phần nhãn cần bấm trong cả dòng OCR. "
                "Ảnh toàn màn hình mặc định giữ nguyên gốc pixel X11. Dùng tọa độ đó hoặc tâm nhãn OCR để bấm. "
                "Nếu OCR chưa có hoặc ảnh chưa đổi, phóng vùng chứa điều khiển và tính tọa độ trên màn hình từ vùng gốc. "
                "Với các tab đã thấy, có thể thử ctrl+Tab và đọc tiêu đề để xác nhận tab vừa đổi. "
                "Để đọc nhiều hàng hoặc trang, truyền 2–4 điểm đã thấy vào clicks, region là khung nội dung "
                "và capture_each_click=true để nhận đủ ảnh. Kiểm số trang hoặc mã hàng để phân biệt các ảnh. "
                "Giữ thanh cuộn ngang của khung tài liệu ở vị trí ban đầu để thấy đầy đủ mã và các trường ở bên trái. "
                "Chỉ kéo khi một dữ kiện thực sự bị khuất. Nếu đã kéo sang phải, kéo thanh cuộn về mép trái trước khi lưu. "
                "Ghi mã, ngày và số liệu vừa đọc bằng record_desktop_progress, gộp lời gọi với bước điều hướng tiếp theo. "
                "Với bảng nhiều tab, ghi đủ dữ kiện có quyết định ở cả hai tab. Đối chiếu bản ghi theo mã hoặc tên và ngày. "
                "Khi quyết định không thể sửa lại, đọc hết danh sách trong phạm vi và lập kế hoạch trước lần bấm lưu đầu tiên. "
                "Nếu dữ kiện chỉ có trên thẻ hoặc ảnh chi tiết, dùng region phóng khung chi tiết khi bấm từng hàng. "
                "Chép chính xác giá trị từng trường làm căn cứ, gồm cả ô trống, chữ phủ định và dấu trên ảnh. "
                "Nếu chữ bị thiếu hoặc mờ, phóng riêng cả dòng nhãn và giá trị trước khi quyết định. "
                "Ghi dữ kiện và quyết định dự kiến theo mã trong record_desktop_progress. Nếu có thứ tự hoặc số dư chung, "
                "tính số dư trước và sau mỗi quyết định theo quy chế, rồi thực hiện đúng thứ tự đó. "
                "Với quyết định dùng menu, xác định vị trí riêng của ô mở menu và nút ghi từ ảnh màn hình. "
                "Khi menu đã mở, dùng option với option_region bao riêng các mục, theo [x, y, chiều rộng, chiều cao], "
                "hoặc bấm trực tiếp dòng có đủ mã trên ảnh phóng. Nếu option báo lỗi, xác minh lại menu trước khi lưu. "
                "Chọn mục trong menu là bước điền lý do. Kiểm tra trạng thái chỉ sau khi đã bấm nút ghi quyết định. "
                "Trước thao tác không thể hoàn tác, xác minh mã hàng đang chọn, nguyên văn nhãn nút và mã lý do nếu có. "
                "Với các nút có nhãn chứa chữ giống nhau, dùng click_label với whole_label=true. "
                "Nếu OCR mơ hồ, xem cả dòng nhãn và ảnh phóng nút. Sau mỗi quyết định, đọc lại trạng thái của cùng bản ghi "
                "và ghi nhận bằng record_desktop_progress trước khi chuyển hàng. "
                "Nếu cần báo cáo JSON, dùng build_json với các trạng thái đã xác minh và mở kiểm tra tệp đã ghi. "
                + X11_FORM_GUIDANCE
            )
            if x11_ui_report:
                system_prompt += (
                    " Đọc dữ liệu và kiểm lại trạng thái ứng dụng trên màn hình. "
                    "Dùng tệp nguồn được chỉ định cho quy tắc và build_json cho tính toán, ghi báo cáo."
                )
            if screen_decisions:
                system_prompt = (
                    "Với bảng có nút duyệt hoặc từ chối và ô chọn mã riêng, đọc và lập kế hoạch cho từng hàng rồi "
                    "gọi apply_screen_decisions để thực hiện theo thứ tự. Truyền id đang hiện trong chi tiết, điểm "
                    "chọn hàng và reason nếu từ chối. Truyền tọa độ ba điều khiển theo ảnh toàn màn hình, chú ý nút lưu "
                    "và ô chọn ở các dòng khác nhau. Sau lô, đối chiếu before_row và after_row. "
                    "Nếu một mục báo lỗi, xem trạng thái hiện tại rồi chỉ tiếp tục với mục còn thiếu. "
                    "Dùng view_screen để điều hướng và quan sát. Khi thấy khu vực có nút quyết định và ô mã, "
                    "dùng apply_screen_decisions cho cả một quyết định đơn lẻ. Kiểm tra dấu và chữ chéo trên ảnh gốc "
                    "hoặc vùng phóng trước khi kết luận một bản ghi hợp lệ. "
                    + system_prompt
                )
        elif local_desktop:
            system_prompt = (
                "Thao tác với ứng dụng X11 qua ảnh màn hình, chuột và bàn phím. Đọc các tệp nguồn được nêu trong đề. "
                "Dùng view_screen theo DISPLAY trong đề. Gộp bấm nút và chụp ảnh sau bấm trong cùng lời gọi. "
                "Ưu tiên click_label với nút hoặc tab có chữ. Công cụ tìm phần nhãn cần bấm trong cả dòng OCR. "
                "Ảnh toàn màn hình mặc định giữ nguyên gốc pixel X11. Dùng tọa độ đó hoặc tâm nhãn OCR để bấm. "
                "Nếu OCR chưa có hoặc ảnh chưa đổi, phóng vùng chứa điều khiển và tính tọa độ trên màn hình từ vùng gốc. "
                "Với các tab đã thấy, có thể thử ctrl+Tab và đọc tiêu đề để xác nhận tab vừa đổi. "
                "Với các trang hoặc hàng có điều khiển cố định, gọi tối đa bốn view_screen theo thứ tự trong cùng lượt, "
                "mỗi lần bấm đúng nút đã thấy rồi chụp. Kiểm số trang hoặc mã hàng để phân biệt các ảnh. "
                "Ghi mã, ngày và số liệu vừa đọc bằng record_desktop_progress, gộp lời gọi với bước điều hướng tiếp theo. "
                "Với bảng nhiều tab, ghi đủ dữ kiện có quyết định ở cả hai tab. Đối chiếu bản ghi theo mã hoặc tên và ngày. "
                "Nếu có phụ thuộc thứ tự hoặc số dư chung, lập kế hoạch cho toàn bộ nhóm theo quy chế trước khi lưu. "
                + (
                    "Với quyết định không sửa lại được, chọn hàng và đọc ảnh trước. Gọi view_screen với click là "
                    "điểm bên trong ô mở menu và option là mã cần chọn. Để lưu trong cùng lời gọi, truyền riêng "
                    "commit_click là điểm nút ghi đã thấy. Công cụ đọc lại mã trước khi bấm nút đó. Khi đã chọn "
                    "và đọc đúng mã ở lượt trước, gọi view_screen chỉ với click ở nút ghi để lưu và đọc lại. "
                    "Nếu menu đang mở, dùng option_region cho các mục trên ảnh cùng option và commit_click. "
                    if irreversible_menu else
                    "Với quyết định dùng menu, gộp chọn hàng và mở menu bằng clicks=[điểm_hàng, điểm_ô_menu], "
                    "thêm option là nguyên văn mã cần chọn. "
                )
                + "Ảnh trả về cho biết mục được chọn. Nếu menu chưa nhận dạng đúng, "
                "xem ảnh menu đang mở rồi bấm thẳng vào dòng có mã. Tránh dò mã bằng Down tính từ giá trị hiện tại. "
                "Trước thao tác không thể hoàn tác, xác minh hàng hiện tại và mã đang chọn. Khi đọc được mã đúng rồi, "
                "bấm nút quyết định và đọc lại trạng thái trong cùng view_screen. Nếu đổi hàng, kiểm mã trước khi mở lại menu. "
                "Nếu cần báo cáo JSON, dùng build_json để ghi số liệu từ các trạng thái đã xác minh và cập nhật sau khi hoàn tất. "
                + X11_FORM_GUIDANCE
            )
        elif remote_desktop:
            file_work = (
                "Dùng record_desktop_progress để giữ dữ kiện theo mã, việc cần làm và trạng thái đã đọc lại. "
                "Dùng build_json để tính toán và ghi báo cáo. Với báo cáo quyết định trong lượt, lưu danh sách mã "
                "đang chờ ban đầu thuộc phạm vi. Chỉ tổng hợp quyết định đã lưu cho các mã trong danh sách đó, "
                "kể cả khi màn hình sau cùng hiện thêm các quyết định lịch sử của cùng bộ phận. "
                if remote_json_workflow else "Dùng run_shell để tính toán và làm việc với tệp đầu ra. "
            )
            system_prompt = (
                "Dùng view_remote_screen cho giao diện desktop trong đề. Công cụ đã biết URL và đọc token trong container. "
                + file_work + "Không dò endpoint ứng dụng hoặc đọc token từ shell. "
                "Dùng các trang của ứng dụng trong đề và những liên kết được giao diện hiển thị. "
                "Tương tác ứng dụng qua các điều khiển nhìn thấy trên desktop. Ảnh toàn màn hình giữ nguyên kích thước "
                "gốc, không thêm viền. Tọa độ OCR luôn là pixel gốc, kể cả khi chụp vùng. Kiểm tiêu đề, mã bản ghi và tab sau khi "
                "điều hướng. Dùng Alt+Left để quay lại cùng tab. Chỉ đóng tab khi đã thấy tài liệu mở ở tab riêng. "
                "Nếu ảnh thanh địa chỉ cho thấy PDF hoặc ảnh đã mở ngay trên tab thư hoặc biểu mẫu, dùng thao tác back "
                "sau khi đọc. Nếu mở tab mới, dùng switch_tab với số thứ tự của tab ứng dụng đã thấy, tính từ 1. "
                "Nếu PDF còn trắng sau một lần chờ và chụp lại, kiểm thanh địa chỉ, tên tab và vùng trình xem. "
                "Thử cùng tài liệu qua cách mở hoặc điều khiển trình xem đang thấy, rồi xác minh đúng chứng từ. "
                "Nếu chỉ thấy nền desktop vì trình duyệt bị thu nhỏ, dùng restore_browser. Nếu tab làm việc đã đóng, "
                "dùng return_to_start khi công cụ đọc được địa chỉ làm việc ban đầu. "
                "Dùng click_label với cụm chữ đang thấy. Dùng click_link cho hàng liên kết gạch chân khi chữ trùng nhãn "
                "menu hoặc tiêu đề. link_labels cho nhãn và tọa độ của các liên kết đã nhận diện. "
                "controls cho tâm các nút và ô nhập trên ảnh mới nhất. Dùng click_control với nhãn nút đã thấy hoặc "
                "bấm chính xác tâm trong controls. Dùng fill_label với nhãn bên trái ô, hoặc fill tại tâm ô nhập. "
                "Sau khi cuộn, dùng tọa độ mới. Tránh ước lượng khi đã có tâm điều khiển. "
                "Khi có nhiều tâm khớp, chọn đúng vùng region hoặc tâm được trả về. "
                "Nếu chữ cần chưa thấy vì ở ngoài màn hình, find_text tìm trên trang và cuộn tới chữ. Sau đó kiểm ảnh để bấm. "
                "Dùng Ctrl+- để thu màn hình bảng dài, Ctrl+0 để trở về cỡ gốc, PageDown hoặc End để đọc phần bên dưới. "
                "Nếu lần bấm chưa mở đúng mục, dùng vùng ảnh chứa điều khiển để xác định lại tọa độ trước khi bấm. "
                "Mỗi lần chụp có đường dẫn PNG. Dùng view_image hoặc ocr_image với đường dẫn đó để đọc lại nội dung cũ "
                "mà vẫn đứng ở trang hiện tại. Nếu ảnh đính kèm đã hiển thị trong thư, đọc trực tiếp vùng số liệu, chữ ký "
                "và dấu ở đó. Nếu mép dưới screenshot cắt mất ô cần kiểm tra, cuộn xuống với dy dương hoặc dùng End, "
                "rồi xem lại. Chỉ kết luận thiếu chữ ký hoặc dấu khi đã thấy toàn bộ ô cần xét. Với ô hiện đầy đủ và "
                "để trống phía dưới nhãn, ghi bằng chứng đó rồi tiếp tục xử lý. Một ảnh phóng toàn bộ hàng chữ ký đủ để "
                "so sánh vị trí chữ ký và dấu khi toàn bộ ô đã rõ. "
                "Khi đã đọc đủ quy chế, tóm tắt bằng record_rules nếu có công cụ này, rồi quay lại ứng dụng. "
                "Khi trang có vẻ giống ảnh trước, đọc thanh địa chỉ, tiêu đề và mã hàng hiện tại. Nếu có trang xác nhận "
                "riêng, đối chiếu mã bản ghi và giá trị trong bảng xem trước, bấm nút xác nhận và đọc trạng thái đã lưu. "
                "Kết thúc lô ở nút lưu hoặc xác nhận để đọc kết quả trên ảnh mới. Sau khi xác nhận đã lưu, đối chiếu mã "
                "và quyết định trong JSON rồi về danh sách bằng liên kết đang thấy. Với báo cáo theo mã, dùng "
                "build_json ngay khi đã đọc trạng thái sau lưu để giữ kết quả và cập nhật thêm sau mỗi mục. "
                "Tránh dùng Back qua các trang gửi form. "
                "Trước khi mở chi tiết, dùng liên kết đang thấy dẫn thẳng tới hàng đợi hoặc phạm vi trong đề. Dùng "
                "task_label_matches để tìm nhãn trùng cụm của đề và các ô same_row. Nếu chỉ có bộ lọc đang hiện Tất cả, "
                "mở menu và chọn trạng thái đề yêu cầu trước khi mở hàng. Kiểm số hàng và phạm vi trên ảnh mới vì "
                "tiêu đề trang có thể giữ nguyên. "
                "Nếu bảng có ô tìm và nút lọc, có thể nhập nguyên cụm phạm vi; đọc lại các cột phạm vi và trạng thái "
                "sau khi lọc. Nếu có nút hoặc liên kết mở thẳng hàng đợi theo trạng thái trong đề, bấm mục đó trước khi "
                "thử bộ lọc. Ghi số dòng và mã đang chờ sau khi mở hàng đợi. Nếu bảng có phân trang, kiểm hết các trang "
                "trong phạm vi. "
                "Khi phạm vi đã nằm ngay trong bảng nhìn thấy thì mở liên kết mã của đúng hàng, đừng dò bộ lọc khác. "
                "Nếu trang chi tiết có dữ liệu đầu trang và lịch, giấy tờ hoặc form ở dưới, dùng open_detail với tâm "
                "liên kết và mã đã thấy. Chỉ thêm region nếu đã biết vùng tiêu đề trên trang chi tiết. "
                "Khi click_link mở mã xuống dòng thuộc hàng trong phạm vi, công cụ có thể tự "
                "chụp đầu và cuối. Đọc cả hai ảnh, xử lý bản ghi đang mở và dùng ảnh cũ nếu cần đối chiếu. "
                "Ghi lại quy tắc, mã, số liệu và kết quả đã xác minh theo từng bản ghi, ưu tiên ghi vào /tmp khi có nhiều "
                "trang. Khi so với hạn mức đã tính, đọc đúng dấu so sánh trong quy chế và kiểm riêng trường hợp bằng hạn. "
                "Với bảng số dư, đối chiếu từng số với tiêu đề cột. Nếu có balance_rows, đối chiếu các số OCR với ảnh "
                "và kiểm phép trừ trước khi đưa ra quyết định. Giữ số dư trước khi lưu làm căn cứ kiểm điều kiện. "
                "Số dư sau khi ghi chỉ dùng để xác minh thay đổi. Chỉ ghi mã có trạng thái đã xác nhận vào báo cáo. "
                "Với đối chiếu công nợ theo khách, mở hồ sơ khách và dùng các liên kết hóa đơn, khoản thu đã lọc theo mã "
                "trên chính hồ sơ. Dùng Back để trở lại hồ sơ từ trang tra cứu chỉ đọc. Giữ số liệu theo mã hóa đơn và "
                "mã khoản thu đã phân bổ, tránh tính lại từ tổng dư nợ chốt đầu ngày. Đọc hết trang cuối quy chế để lấy "
                "ngưỡng ngày, thứ tự xử lý, ngoại lệ và mã lý do. Khi đang ở hồ sơ khách và đã thấy cả hai liên kết, "
                "dùng inspect_visible_links với scroll_detail=false cho hóa đơn và khoản thu trong cùng một lô, "
                "dùng mã khách làm list_label. "
                "Nếu nhãn cũng có ở menu, giới hạn region vào hai liên kết trong hồ sơ. Ghi lại số liệu một lần cho "
                "mọi đơn cùng khách. Đối chiếu thanh toán theo từng hóa đơn và dùng ngày xét ghi trong đề. "
                "Nếu các quyết định "
                "phụ thuộc một số dư hoặc thứ tự chung, tính theo quy chế trên toàn nhóm liên quan trước khi lưu. "
                "Với các bản ghi độc lập, lưu và kiểm lại từng bản ghi ngay khi có đủ căn cứ, rồi mới khảo sát mục tiếp theo. "
                "Nếu trang đầu báo quyết định đã lưu, ghi nhận theo mã và đi thẳng qua liên kết danh sách. "
                "Tiếp tục mã còn chờ trong ghi chép, kể cả khi trang danh sách có thay đổi thứ tự. "
                "Gộp thao tác đã biết. Để xem chi tiết rồi quay về danh sách cùng tab, dùng click, capture, back trong "
                "cùng lô. Với 2–3 liên kết đọc chi tiết đã thấy trên cùng danh sách, dùng inspect_visible_links và chỉ rõ nhãn "
                "để kiểm tra đã trở lại danh sách. Nếu ảnh chứng từ kéo dài xuống dưới, dùng inspect_visible_links một "
                "liên kết với scroll_detail=true để đọc cả đầu và cuối trang. Dừng lô khi cần nhìn điều khiển mới. "
                "Với form, dùng choose_option khi menu đang đóng. Bỏ text để mở và chụp cận menu nếu chưa biết "
                "nhãn. Bỏ region nếu chưa thấy vùng menu sau khi mở. Dùng tọa độ ảnh gốc để bấm lựa chọn đang "
                "mở. Nếu OCR chưa tìm được nhãn, đọc ảnh cận menu trước khi thử lại từ ô chọn. Nếu ký tự đầu duy nhất "
                "đã thấy rõ trên menu, có thể gõ ký tự đó rồi Enter. Kiểm giá trị hiển thị và mã "
                "bản ghi trước khi lưu. Bấm đúng nút Lưu, hoặc dùng phím tắt lưu mà giao diện đã ghi rõ. "
                "Nếu form có ô trạng thái và mã lý do riêng, chọn trạng thái từ chối trước, đợi ô mã hiện hoặc mở khóa "
                "rồi điền mã. Nếu form có nút từ chối trực tiếp, điền mã vào ô đã thấy trước khi bấm nút. "
                "Kiểm mã bản ghi, trạng thái và mã lý do trên ảnh, rồi xác nhận một lần. Sau khi xác nhận, đọc lại "
                "chính bản ghi đó và chỉ mở mục còn chờ. Nếu trang xem trước thiếu mã, quay lại sửa trước khi xác nhận. "
                "Với thư trả lời, "
                "xác định thư gốc đúng theo đề. Nếu trang chi tiết không có nút trả lời, về danh sách thư và tìm form soạn, "
                "có thể nằm phía dưới. Khi đã thấy ô đầu và thứ tự các ô, dùng fill với x, y và values theo thứ tự Tab. "
                "Giữ nguyên UTF-8, xuống dòng và nhãn theo yêu cầu. Mã viết hoa trong mẫu thư phải chép nguyên văn, "
                "kể cả khi mã có nghĩa giống một từ tiếng Việt. Kiểm cả phần form ở cuối trang. "
                "Nếu danh sách hoặc trang chi tiết có ô trạng thái sửa trực tiếp, kiểm đúng mã rồi chọn giá trị theo "
                "chú thích. Truyền mã vào text của choose_option để tìm trong menu vừa mở. "
                "Có thể gộp choose_option và fill khi đã biết cả hai tâm điều khiển. Chụp lại để kiểm cả hai giá trị "
                "trước khi lưu. Nếu ô lý do đã trống, "
                "giữ nguyên ô khi duyệt. Nếu đổi trạng thái thất bại, kiểm lại menu và chọn đúng trạng thái trước khi lưu. "
                "Khi ảnh trả về cho thấy "
                "các giá trị đã đúng và giao diện báo có thay đổi chờ lưu, dùng nút hoặc phím tắt Lưu ngay trong lượt "
                "tiếp theo rồi đọc lại. "
                "Nếu trang chi tiết chỉ hiển thị chứng từ, đọc ảnh rồi quay về bảng để sửa đúng hàng. "
                "Kiểm tra người nhận, tiêu đề, mã thư gốc và nội dung trước khi gửi. Xử lý hộp thoại xác nhận nếu có. "
                "Sau thao tác ghi, đọc lại trạng thái hoặc thư đã gửi trước khi thử lại, vì thao tác có thể đã thành công. "
                "Khi đã đối chiếu đủ dữ kiện, gọi build_json trong cùng lượt với thao tác desktop tiếp theo để sớm có báo cáo. "
                "Đọc lại tệp và cập nhật nếu trạng thái đã lưu khác kết quả tính. "
                "Giữ câu hỏi còn thiếu trong ghi chép, không đưa giả định do thiếu dữ liệu vào báo cáo."
            )
        if desktop_pending_review:
            system_prompt += (
                " Chốt tập mã đang chờ duyệt đúng phạm vi từ danh sách trước lần lưu đầu tiên. "
                "Đọc cả bộ lọc, cột trạng thái và chú thích. Nếu trạng thái một hàng chưa rõ, mở chi tiết để kiểm. "
                "Giữ lại mã, trạng thái ban đầu và phạm vi đã đọc trong ghi chép. Chỉ đổi trạng thái và đưa vào JSON "
                "các mã đã xác nhận đang chờ khi bắt đầu; giữ quyết định trong báo cáo dựa trên ảnh đọc lại sau lưu."
            )
        if retail_receipts:
            system_prompt += (
                " Dùng record_image_text cho từng hóa đơn. Dòng đầu chỉ ghi Cửa hàng và tên nguyên văn trên ảnh, "
                "gồm đúng kiểu viết hoa. Ghi địa chỉ trên dòng riêng nếu cần. Dòng Tổng tiền thanh toán ghi số tiền cuối cùng. Nếu trường tiền "
                f"bị mờ và không đọc được, ghi {retail_receipts['unreadable']!r} thay cho số. "
                "Khi bản chép đã đủ nguồn, công cụ sẽ cộng tổng, ghi và đọc lại workbook."
            )
        if app_write and not web_workflow:
            system_prompt += (
                " Nếu đề cần cả sửa trên dịch vụ và nộp tệp, dùng một script để thực hiện các thay đổi đã tính, "
                "đọc lại kết quả và ghi báo cáo tương ứng. Ghi báo cáo trong cùng lượt công cụ với thao tác dịch vụ. "
                "Với quyết định khó hoàn tác, kiểm số liệu và mã lý do trên từng bản ghi trong kế hoạch trước khi gửi. "
                "Dùng cùng giá trị đã kiểm cho trường gửi và báo cáo. Nếu dịch vụ đã cập nhật, đọc lại từng giá trị "
                "đã lưu và ghi tệp ngay trong cùng lệnh kiểm tra."
            )
        if customer_correspondence:
            system_prompt += (
                " Quy trình phiếu và thư: xác định mã phiếu, mã khách và MST từ danh sách hỗ trợ. Nếu MST bị cắt, "
                "đọc tối đa ba chi tiết bằng inspect_visible_links, quay lại danh sách sau mỗi mục. "
                "Nối đúng mã khách với thư trong hộp đến và so cột Nhận lúc để chọn bản mới nhất. "
                "Mở chi tiết thư đã chọn vì ảnh giấy chứng nhận có thể hiện ngay trong thân thư. "
                "Dùng lại ảnh đã có để kiểm dấu và chép địa chỉ đúng dấu tiếng Việt. Khi đã có căn cứ cho từng khách, "
                "ghi JSON rồi dùng khối soạn ở hộp thư để gửi đúng một thư. Nhập đủ bốn trường cùng lúc, "
                "đọc lại thư đã gửi theo mã thư gốc trước khi tiếp tục. Chỉ đóng các phiếu được chấp nhận, "
                "đọc lại trạng thái lưu của đúng mã phiếu. Không mở chứng từ bán hoặc thư cũ để khảo sát thêm."
            )
        if quotations:
            system_prompt += (
                " Kiểm mọi báo giá trong danh sách, giữ mã nguyên văn từ khung tiêu đề chứng từ và xem đủ chữ ký với dấu. "
                "So ngày hết hiệu lực và thời gian giao với quy chế. Lập bảng số kiện, chiết khấu và phí của từng kho "
                "trong build_json để kiểm tổng. Chỉ đưa báo giá vi phạm điều kiện vào bi_loai. "
                "Ghi JSON đã tính trước khi soạn đúng một thư. Khi PDF hoặc ảnh đính kèm mở tab mới, "
                "trở lại tab hộp thư từ ảnh hoặc dùng return_to_start. "
                "Nếu harness đã gửi thành công, xác minh báo cáo và kết thúc, tránh gửi lại."
            )
        if credit_review:
            system_prompt += (
                " Dùng check_credit_ledger cho từng khách sau khi đã đọc hết hóa đơn, các phân bổ khoản thu và đơn chờ. "
                "Lấy ngày xét từ đề. Lấy ngưỡng quá hạn, ngoại lệ hạng khách, điều kiện trả trước và các mã từ quy chế "
                "đã đọc. Chỉ ghi phân bổ hợp lệ tới từng hóa đơn. Kiểm tổng gốc, số còn lại và số lũy kế trước khi lưu "
                "quyết định theo thứ tự giờ đặt. Ghi kết quả đã xác nhận theo từng mã ngay khi đọc lại trạng thái."
            )
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": instruction},
        ]
        context.model_usage = {}
        context.metadata = {
            "responses_missing_usage": 0,
            "stop_reason": "turn_limit",
            "model_requests": 0,
            "gateway_retries": 0,
            "max_turns": self.max_turns,
            "enable_thinking": self.options.enable_thinking,
            "specialist_model": specialist,
            "initial_model_reason": initial_reason,
            "requests_by_model": {},
        }
        path = self.logs_dir / "trajectory.json"
        uses_reason_codes = "reason_code" in task_text or "mã lý do" in task_text
        json_requirements = json_output_requirements(instruction, json_outputs, allow_examples=tree_workflow, dynamic_maps=web_workflow)
        output_requirements = {**json_requirements, **workbook_requirements}
        if standard_csv:
            output_requirements[expected_outputs[0]] = {'standard_csv': True}
        excluded_tools = set()
        if remote_only or local_desktop and not TASK_URL.search(instruction):
            excluded_tools.add('read_web')
        if remote_json_workflow:
            excluded_tools.add('run_shell')
            if not LOCAL_SOURCE_FILE.search(instruction):
                excluded_tools.update(('read_document', 'read_table'))
        if x11_ui_report:
            excluded_tools.add('run_shell')
        available_tools = [tool for tool in TOOLS if tool["function"]["name"] not in excluded_tools]
        if web_workflow:
            available_tools.extend((WEB_ROWS_TOOL, WEB_FORM_TOOL, WEB_JSON_TOOL, PDF_INDEX_TOOL, PDF_MATCHES_TOOL))
        if verify_web_plan:
            available_tools.append(WEB_PLAN_TOOL)
        if workbook_reads or document_workflow or tree_workflow:
            available_tools.append(output_writer_tool_for(
                expected_outputs, workbook_edits=workbook_edits,
                workbook_plan=workbook_plan if workbook_reviewed_updates or workbook_monthly_maxima else None,
            ))
        if json_outputs:
            available_tools.append(json_tool_for(json_outputs, json_requirements))
        if local_desktop:
            available_tools.extend((SCREEN_TOOL, DESKTOP_PROGRESS_TOOL))
            if screen_decisions:
                available_tools.insert(0, SCREEN_DECISIONS_TOOL)
        elif remote_desktop:
            available_tools[:0] = (REMOTE_SCREEN_TOOL, INSPECT_LINKS_TOOL)
            if remote_json_workflow:
                available_tools.extend((IMAGE_TEXT_TOOL, DESKTOP_PROGRESS_TOOL))
                if credit_review:
                    available_tools.append(CREDIT_LEDGER_TOOL)
        image_transcription = bool(expected_outputs) and not desktop
        planned_keys = json_requirements.get(json_outputs[0], ()) if len(json_outputs) == 1 else ()
        if isinstance(planned_keys, dict):
            planned_keys = ()
        department_approval = remote_json_workflow and {'da_duyet', 'tu_choi', 'tong_tien_duyet'} <= set(planned_keys)
        approval_department = (approval_report_department(instruction) if department_approval
                               and len(expected_outputs) == 1 and len(set(planned_keys)) == 3 else None)
        verified_credit_report = credit_review and len(expected_outputs) == 1 and set(planned_keys) == {'da_duyet', 'tu_choi'}
        if planned_keys and not local_desktop:
            available_tools.append(rules_tool_for(planned_keys))
        trajectory = {
            "schema_version": "ATIF-v1.8",
            "session_id": self.session_id,
            "agent": {"name": self.name(), "version": self.version(), "model_name": model},
            "steps": [],
        }
        add_step(trajectory, "user", instruction)
        write_trajectory(path, trajectory, context, api_key)

        timeout = asyncio.timeout_at(deadline)
        wall_watcher = None
        truncation_streak = 0
        recovering_length = False
        recovering_timeout = False
        timed_out_models = set()
        local_execution_without_reasoning = False
        web_execution_without_reasoning = False
        output_repair_used = False
        output_check_current = False
        output_issues = []
        output_review_used = False
        web_readback_retry_used = False
        reconciliation_rules_attempts = 0
        consecutive_gateway_errors = 0
        outputs_changed = False
        pending_reminder = ""
        web_helper = ""
        web_tables = set()
        web_sources = {}
        web_image_paths = set()
        web_pdf_batches = {}
        web_record_batches = {}
        price_sources = None
        web_page_batches = {}
        web_record_build_requested = False
        web_state_update_requested = False
        prefetched_inbox = None
        web_plan_path = None
        planned_web_build_requested = False
        mail_plan_requested = False
        write_blocked_by_plan = False
        mail_plan_needs_repair = False
        recent_web_json = None
        json_builder_succeeded = False
        rules_recorded = False
        image_observed = False
        last_image_turn = 0
        transcription_requested = False
        image_text_paths = []
        receipt_plans = {}
        receipt_rejections = {}
        saved_delivery_receipts = {}
        receipt_report_written = False
        receipt_api_attempted = False
        receipt_html_attempted = False
        automatic_receipt_confirmations = set()
        receipt_preview = None
        stock_forms_path = None
        reconciliation_stock_listing = None
        reconciliation_routes = {}
        opened_handwritten_images = set()
        retail_images = set()
        read_retail_images = set()
        retail_transcriptions = {}
        listed_handwritten_images = set()
        document_review_frames = {}
        receipt_image_sizes = {}
        document_name_crops = {}
        receipt_payer_sources = {}
        disputed_payers = {}
        receipt_refined_crops = {}
        receipt_refinement_attempted = set()
        receipt_review_attempts = {}
        receipt_review_written = set()
        receipt_source_numbers = {}
        receipt_initial_reasons = {}
        receipt_reason_crops = {}
        receipt_reason_regions = {}
        receipt_reason_crop_attempts = {}
        receipt_reason_attempted = set()
        receipt_reasons = {}
        receipt_reason_confirmations = {}
        document_review_used = False
        document_crop_rounds = 0
        document_name_crops_before_request = 0
        last_shell_arguments = None
        repeat_blocked = False
        batch_write_confirmed = False
        batch_report_requested = False
        remote_view = None
        x11_view = None
        x11_unchanged_action = None
        x11_form_saved = False
        x11_form_resave_required = False
        x11_form_resave_requested = False
        x11_pending_reason = None
        x11_table_maxima = []
        desktop_progress = {}
        desktop_checkpoints = {}
        desktop_confirmed = {}
        approval_details = {}
        approval_readbacks = {}
        approval_attempted = set()
        saved_approval_report = None
        initial_scoped_review_rows = []
        desktop_pending_review_used = False
        desktop_unchanged_clicks = 0
        desktop_crop_reads = {}
        unchanged_remote_actions = None
        observed_desktop_documents = set()
        desktop_policy_text = {}
        correspondence_frames = {}
        quotation_evidence = None
        quotation_facts = {}
        structured_quotation_tool = None
        quotation_images = []
        quotation_build_attempts = 0
        quotation_send_attempted = False
        quotation_reply_verified = False
        quotation_expected_reply = None
        stock_report_sources = None
        stock_batch_inputs = None
        stock_report_attempts = 0
        stock_basis_path = None
        stock_report_adjustments = {}
        acknowledged_stock_adjustments = {}
        stock_resume_requested = False
        correspondence_previews = {}
        correspondence_initial_inbox = None
        correspondence_tickets = {}
        correspondence_inbox = {}
        correspondence_reads = set()
        correspondence_status_codes = {}
        correspondence_sent = {}
        correspondence_resume_requested = False
        correspondence_plan = None
        correspondence_draft = None
        correspondence_send_attempts = set()
        correspondence_accepted = set()
        correspondence_closed = set()
        correspondence_support_label = None
        correspondence_close_visited = set()
        correspondence_compose_reveal = set()
        correspondence_report_attempts = 0
        credit_policy_scrolled = False
        credit_sources_attempted = set()
        credit_profiles_attempted = set()
        credit_source_rows = {}
        credit_pending_orders = {}
        credit_calculated_orders = {}
        credit_profile_limits = {}
        credit_order_readbacks = {}
        credit_saved_decisions = {}
        credit_resume_requested = False
        credit_sources_read = set()
        credit_queue_attempts = set()
        credit_queue_departures = set()
        credit_order_open_attempts = set()
        credit_calculation_for = None
        credit_calculation_attempts = 0
        credit_input_repairs = set()
        recorded_desktop_documents = set()
        x11_require_action = False
        x11_empty_recovery_used = False
        x11_plan_batch_requested = False
        x11_saved_decision = False
        x11_report_only_recovery = False
        approval_batch = None
        approval_cookie = None
        approval_terminal = False
        order_batch = None
        order_terminal = False
        order_repair = ''
        shop_batch = None
        shop_terminal = False
        shop_repair = ''
        shop_images = []
        try:
            async with (
                timeout,
                AsyncOpenAI(
                    api_key=api_key, base_url=connection.resolved_base_url,
                    timeout=MODEL_REQUEST_TIMEOUT_SECONDS, max_retries=0,
                ) as client,
            ):
                wall_watcher = asyncio.create_task(watch_wall_deadline(timeout, wall_deadline))
                prepared = []
                copy_index = None
                archive_manifest = None
                detail_images = []
                plan_writer = None
                plan_saved = False
                protected_plan = None
                expansion_review = None
                expansion_review_retried = False
                maxima_notes_complete = False
                maxima_write_requests = 0
                version_groups = None
                banned = []
                writer_choices = set()
                config_note = ""
                config_optional_note = ""
                config_source = None
                last_config_diff = ""
                config_candidates = []
                config_pending = []
                config_review_retried = False
                direct_labels = False
                partial_labels = None
                maintenance = {}
                observed_tree_sources = set()
                tree_transcriptions = {}
                restore_denials = []
                contact_sheets = {}
                roots = source_roots(instruction) if tree_workflow else []
                if roots:
                    hint = tree_intent(instruction)
                    classification_request = hint == "classify_tree"
                    index = await prepare_tree(environment, roots, instruction=instruction, classify=classification_request)
                    evidence = index.pop("evidence", {})
                    add_step(trajectory, "system", "Lập chỉ mục cây nguồn trong container.",
                             extra={"source_roots": roots, "inventory": index})
                    write_trajectory(path, trajectory, context, api_key)
                    if index.get("index"):
                        documents = index.get("documents", {})
                        index = {key: value for key, value in index.items() if key != "documents"}
                        if index.get("summary"):
                            system_prompt += (
                                f" Dùng import json; meta=json.load(open({index['summary']!r})). "
                                "meta['duplicates'] là các nhóm đường dẫn tuyệt đối giống byte, "
                                "không có khóa này trong data. Chuyển sang đường dẫn tương đối nếu đề yêu cầu. "
                            )
                            if index.get("duplicates"):
                                system_prompt += "Đã phát hiện nhóm trùng, đối chiếu báo cáo với meta['duplicates']. "
                        if documents:
                            messages[1]["content"] += "\n\nTài liệu dẫn chiếu trong đề (có thể lỗi OCR):\n" + "\n".join(
                                f"{name}\n{text}" for name, text in documents.items()
                            )
                        if index.get("joins"):
                            system_prompt += (
                                " Đã tìm thấy CSV liên kết. Với mỗi tệp có joins trong chỉ mục, dùng Python "
                                "duyệt data[path]['joins'][đường_dẫn_bảng_tra] gồm {row, matches}. Đây là "
                                "ứng viên khớp cột chung. Kiểm lại khóa, điều kiện giá trị trống, trạng thái, "
                                "ngày hiệu lực và ưu tiên theo quy chế trước khi tổng hợp. Xử lý riêng mã thay "
                                "thế theo bảng tra dù không khớp regex. Kiểm cả dòng không khớp và bảng gốc."
                            )
                        messages[1]["content"] += (
                            "\n\nĐÃ đọc hàng loạt trong container. Nếu cần kiểm tra thêm và có run_shell, dùng "
                            f"import json; data=json.load(open({index['index']!r})). "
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
                            "Tổng quan: " + json.dumps(index, ensure_ascii=False)
                        )
                        contact_sheets = {sheet["path"]: sheet["top_to_bottom"] for sheet in index.get("sheets", [])[:4]}
                        batch_tools = {"run_shell", "view_image", "write_outputs"}
                        if index.get("errors"):
                            batch_tools.update(("read_document", "ocr_image", "read_table"))
                        available_tools = [t for t in available_tools if t["function"]["name"] in batch_tools]
                        route = tree_writer(hint, index, directories)
                        if route == "summarize_logs":
                            copy_index = index["index"]
                            plan_writer = "summarize_logs"
                            maintenance = maintenance_updates(documents)
                            if maintenance:
                                system_prompt += (" Phụ lục bảo trì đã nhận diện (null hủy toàn bộ, danh sách "
                                                  "là giờ cộng thêm vào lịch gốc): " + json.dumps(maintenance))
                            log_level = explicit_level(documents)
                            available_tools.append(log_tool(planned_keys, log_level))
                            system_prompt += (
                                " Các tệp log đã được parse cả bản nén. Dùng summarize_logs ngay sau khi đọc ảnh. "
                                "Đọc bảng gốc và phụ lục, chỉ dùng dòng được duyệt. Phân biệt ánh xạ đầu ngày "
                                "với bàn giao theo giờ trong changes. Khi chép bảng ánh xạ, giữ tiêu đề cột và dấu "
                                "tích hoặc chéo của từng dòng trong record_image_text để kiểm lại kế hoạch. "
                                "Hủy lịch thì bỏ giờ cũ, gia hạn thì cộng "
                                "giờ mới. Kiểm audit và báo cáo đã ghi, nếu cần sửa quy tắc thì gọi lại công cụ. "
                                "Không tự viết lại parser. events trong chỉ mục gồm [ISO,level,service,code,line]."
                            )
                        if index.get("matrices"):
                            detail_images = [name for name, rows in index["matrices"].items()
                                             if name in instruction and rows and len(rows[0]) > 1]
                            system_prompt += (
                                " matrices ghi dấu từng hàng từ hình học bảng, mỗi chuỗi tương ứng một hàng "
                                "từ trên xuống, + là tích và - là chéo, chỉ gồm các cột ô chọn từ trái sang phải. "
                                "Dùng để đối chiếu tất cả cột liên đới theo đúng hàng, ngày, trạng thái và phụ lục. "
                                "Đối chiếu tên đầy đủ theo từng hàng trên ảnh gốc. Nếu tên trong phiếu không "
                                "khớp bản chép, kiểm lại ảnh trước khi từ chối vì có thể chép nhầm tên."
                            )
                        if index.get("text_files") and directories and not copy_index:
                            if len(directories) == 1:
                                config_source = config_root(roots, index["text_files"], directories[0])
                            config_index = index
                            if config_source:
                                config_index = dict(index, text_files=[
                                    p for p in index["text_files"] if p.startswith(config_source + "/")
                                ], partial=index.get("partial") or len(index["text_files"]) >= 80)
                            config_note = config_review(config_index, documents)
                            system_prompt += config_note
                            if config_source and (absent := absent_optional_config_files(config_index, documents)):
                                config_optional_note = (
                                    "Chỉ mục cây nguồn đầy đủ xác nhận các tệp tùy chọn vắng mặt theo quy định: "
                                    + ", ".join(absent) + ". Loại các tệp này khỏi tập phải sửa và khỏi phép xét quyền "
                                    "trước khi quyết định từng phiếu. Với mỗi phiếu định từ chối vì thiếu quyền, "
                                    "chỉ chấp nhận lý do đó nếu chỉ ra được một tệp bắt buộc có thật bị thiếu quyền. "
                                    "Nếu mọi tệp bắt buộc còn lại đều có quyền, kiểm các điều kiện khác rồi áp dụng "
                                    "thay đổi đủ điều kiện và cập nhật đồng thời cây đích và báo cáo."
                                )
                                add_step(trajectory, "system", "Xác định tệp cấu hình tùy chọn vắng mặt từ cây nguồn.",
                                         extra={"absent_optional_config_files": absent})
                            system_prompt += (
                                " Xác nhận danh sách tệp hiện có bằng text_files và ls -a. Nếu đồng bộ chỉ khi "
                                "tệp tồn tại thì không yêu cầu quyền trên tệp vắng mặt. Không tạo tệp đó. "
                                "Lập bảng phiếu → tệp bị tác động thực tế → quyền theo ngày. Đọc hết phụ lục, "
                                "kể cả các yêu cầu bổ sung độc lập. Khi có bảng nhiều dòng phải đọc cả những "
                                "dòng được tích, đừng dừng ở đề xuất bị gạch. Soát giờ và phút cron đã ghi."
                            )
                        layered_tar = route == "restore_layers"
                        if layered_tar and any(key.casefold() in RESTORE_DENIAL_KEYS for key in planned_keys):
                            restore_denials = temporary_restore_denials(documents)
                            if restore_denials:
                                system_prompt += (
                                    " Phụ lục ghi rõ thu hồi quyền tại ngày yêu cầu với thư mục "
                                    + json.dumps(restore_denials, ensure_ascii=False)
                                    + ". Ghi các mục này vào danh sách từ chối theo đúng mẫu và loại khỏi directories."
                                )
                        if len(directories) == 1 and route:
                            copy_index = index["index"]
                            versioned = route == "select_versions"
                            classify = route == "classify_tree"
                            if classify:
                                direct_labels = bool(evidence and 0 < index.get("count", 0) <= 80
                                                     and not index.get("partial") and not index.get("errors"))
                                tool = classification_tool(directories[0], planned_keys, joins=bool(index.get("joins")),
                                                           direct=direct_labels)
                            elif versioned:
                                version_groups = duplicate_field(instruction, planned_keys)
                                tool = version_tool(directories[0], planned_keys, version_groups)
                                banned = forbidden_statuses(documents)
                                if banned:
                                    system_prompt += f" Khi chọn phiên bản, công cụ tự loại trạng thái bị cấm theo tài liệu: {banned}. "
                            else:
                                tables = index.get("archive_timeline", {})
                                if layered_tar and len(tables) == 1 and not index.get("partial"):
                                    table, rows = next(iter(tables.items()))
                                    archive_holds = {}
                                    if any(re.search(r"\b[dđ][iì]nh ch[ỉi]\s+lưu hành\b", doc, re.I)
                                           for doc in documents.values()):
                                        names = {row[1] for row in rows}
                                        archive_holds = {name: sources for name, sources in index.get("archive_holds", {}).items()
                                                         if name in names}
                                    archive_manifest = [table, rows, index.get("sha256_mismatch", []), list(archive_holds)]
                                    if archive_holds:
                                        system_prompt += (
                                            " Dấu chéo cột lưu hành đã tìm thấy trên các trang nguồn: "
                                            + json.dumps(archive_holds, ensure_ascii=False)
                                            + ". Công cụ loại các gói này khi chọn chuỗi. "
                                            "Dùng blocked để bổ sung gói đình chỉ đã kiểm trên ảnh."
                                        )
                                tool = copy_tool(directories[0], json_outputs[0], planned_keys, archive=layered_tar,
                                                 manifest=bool(archive_manifest))
                            plan_writer = tool["function"]["name"]
                            available_tools.append(tool)
                            if route == "choose_copy":
                                banned = forbidden_statuses(documents)
                                available_tools.extend([
                                    version_tool(directories[0], planned_keys),
                                    classification_tool(directories[0], planned_keys, joins=bool(index.get("joins"))),
                                ])
                                writer_choices = {plan_writer, "select_versions", "classify_tree"}
                                plan_writer = None
                                system_prompt += (
                                    " Đối chiếu tài liệu trước khi chọn công cụ. Chọn phiên bản theo ngày dùng "
                                    "select_versions, phân nhóm theo nhãn dùng classify_tree, sao chép theo "
                                    "danh sách dùng save_copies. Nếu cấu trúc khác, dùng run_shell."
                                )
                            elif classify:
                                image_details = dict.fromkeys(
                                    source for panels in contact_sheets.values() for source, _ in panels
                                    if PurePosixPath(source).suffix.casefold() in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
                                )
                                detail_images = list(dict.fromkeys([*image_details, *detail_images]))
                                messages[1]["content"] += (
                                    "\nNội dung tệp chữ và hàng tra cứu ứng viên theo từng đường dẫn. "
                                    "Với bảng ảnh đã nhận diện cột dấu: tick là dòng đánh dấu chọn, cross là "
                                    "dòng gạch chéo, plain là hàng không có cột dấu rõ. Đối chiếu ảnh nếu OCR thiếu chữ. "
                                    "Lọc giá trị trống, ngày và hiệu lực theo quy chế.\n" +
                                    json.dumps(evidence, ensure_ascii=False)
                                )
                                if hints := index.get("visual_identifier_labels"):
                                    messages[1]["content"] += (
                                        "\nNhãn ứng viên có cả tên trường và định dạng khớp trong OCR của từng ảnh. "
                                        "Kiểm ảnh gốc để giữ đúng loại và hiệu lực của mỗi giá trị: "
                                        + json.dumps(hints, ensure_ascii=False)
                                    )
                                system_prompt += (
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
                                system_prompt += (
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
                                system_prompt += (
                                    " Dùng restore_layers để dựng cây từ đúng một bản toàn phần và chuỗi tăng dần. "
                                    "Xem các ảnh ghép trong sheets để đối chiếu tình trạng từng gói trước khi chọn."
                                    if layered_tar else
                                    " Khi đã phân loại xong, dùng save_copies để ghi ngay báo cáo và mọi bản sao "
                                    "bằng danh sách source, target. Không cần viết lệnh sao chép từng tệp."
                                )
                                if archive_manifest:
                                    system_prompt += (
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
                if plan_writer in SKILLS:
                    system_prompt += " " + SKILLS[plan_writer].prepare
                    context.metadata["operation_skill"] = plan_writer
                messages[0]["content"] = system_prompt
                source_images = []
                reconciliation_pdf_seen = False
                reconciliation_pdf_index = None
                reconciliation_visual_orders = []
                reconciliation_indexed_orders = []
                if local_desktop:
                    reads = [read for read in initial_reads(instruction, local_documents=True)
                             if read.name == "read_document"]
                else:
                    reads = (initial_reads(instruction, web_workflow=web_workflow) if app_write or web_workflow
                             else workbook_reads or document_reads)
                if contact_sheets:
                    reads = [SimpleNamespace(name="view_image", arguments=json.dumps({"path": name}))
                             for name in contact_sheets]
                    for name in detail_images[:max(0, 4 - len(reads))]:
                        reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({"path": name})))
                single_pdf = document_workflow and len(reads) == 1 and reads[0].name == "read_document"
                source_names = {json.loads(read.arguments)["path"] for read in reads
                                if read.name in ("read_document", "view_image")}
                named_pdfs = sum(path.casefold().endswith('.pdf') for path in source_names)
                named_images = len(source_names) - named_pdfs
                if retail_receipts:
                    retail_images.update(path for path in source_names if not path.casefold().endswith('.pdf'))
                first_image_limit = document_image_limit if document_workflow else 4
                navigation_rounds = 0
                navigation_round_limit = 2 if stock_count_window else 1
                navigation_seen = set()
                stock_navigation_labels = ('kho', 'tồn kho', 'chứng từ kho', 'danh sách phiếu kho', 'lịch sử kho')
                for read in reads:
                    if shop_transaction and shop_transaction[0] == 'tender' and read.name == 'index_pdfs':
                        index_args = json.loads(read.arguments)
                        if index_args['path'].rstrip('/') == shop_transaction[1]['directory'].rstrip('/'):
                            read.arguments = json.dumps({**index_args, 'row_layout': True, 'max_pages': 6})
                    arguments, result = await run_tool(environment, read, **receipt_image_options)
                    if read.name == "run_shell" and result.get("ok"):
                        try:
                            paths = json.loads(result["stdout"])
                        except (KeyError, ValueError):
                            paths = []
                        context.metadata["source_document_batch_size"] = len(paths)
                        unread = [path for path in paths if path not in source_names]
                        pdfs = [path for path in unread if path.casefold().endswith('.pdf')]
                        images = [path for path in unread if not path.casefold().endswith('.pdf')]
                        if handwritten:
                            listed_handwritten_images.update(images)
                        if retail_receipts:
                            retail_images.update(images)
                        for source in pdfs[:3 - named_pdfs]:
                            reads.append(SimpleNamespace(name="read_document", arguments=json.dumps({"path": source, "max_pages": 4})))
                        for source in images[:first_image_limit - named_images]:
                            reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({"path": source})))
                        result = {"ok": True, "source_paths": paths}
                    if single_pdf and read.name == "read_document" and (last_page := result.get("page_count")):
                        if result.get("hint"):
                            for page in sorted({1, last_page}):
                                reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({
                                    "path": arguments["path"], "page": page,
                                })))
                        if signer_review:
                            reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({
                                "path": arguments["path"], "page": last_page, "section": "content_end",
                            })))
                    if (web_workflow and read.name == "read_document" and result.get("hint")
                            and result.get("page_count") == 1):
                        reads.append(SimpleNamespace(name="view_image", arguments=json.dumps({
                            "path": arguments["path"], "page": 1,
                        })))
                    for frame in (*result.get("checkpoints", ()), result):
                        encoded = frame.pop("image_base64", None)
                        if not encoded:
                            continue
                        if plan_writer == "summarize_logs" or config_source:
                            observed_tree_sources.add(result["path"])
                            observed_tree_sources.update(name for name, _ in contact_sheets.get(result["path"], ()))
                        if web_workflow and frame is result:
                            web_image_paths.add((result['path'], result.get('page')))
                        if handwritten and frame is result:
                            opened_handwritten_images.add(result["path"])
                        if retail_receipts and frame is result and result["path"] in retail_images:
                            read_retail_images.add(result["path"])
                        page_label = f", trang {frame['page']}" if "page" in frame else ""
                        if arguments.get("section") == "content_end":
                            page_label += ", phần cuối có chữ trên trang để đối chiếu chữ ký và họ tên"
                        if frame.get('panels'):
                            page_label += '. Số trên ảnh ứng với từng tệp và trang trong panels'
                        caption = f"Ảnh nguồn được chỉ định trong đề: {result['path']}{page_label}."
                        if handwritten and frame.get('size'):
                            caption += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
                        if frame.get('coordinates'):
                            caption += ' Vạch ở mép ảnh ghi tọa độ pixel gốc của nội dung.'
                        if result['path'] in contact_sheets:
                            caption = (f"Ảnh ghép {result['path']}. Ghi lại dấu và giá trị theo từng bảng, "
                                       "từ trên xuống theo [nguồn, trang]: "
                                       + json.dumps(contact_sheets[result['path']], ensure_ascii=False))
                        frame_parts = [
                            {"type": "text", "text": caption},
                            {"type": "image_url", "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"}},
                        ]
                        source_images.extend(frame_parts)
                        if handwritten and frame is result and read.name == "view_image":
                            frame_key = result["path"], frame.get("page"), tuple(frame.get("region") or ())
                            document_review_frames[frame_key] = frame_parts
                            if receipt_name_review and not frame_key[2] and frame.get('size'):
                                receipt_image_sizes[frame_key[:2]] = frame['size']
                        elif signer_review and arguments.get("section") == "content_end":
                            document_review_frames[result["path"], frame.get("page"), ()] = frame_parts
                    step_data = {"tool": read.name, "arguments": arguments, "result": result}
                    if inbox_day and not sales and read.name == 'read_web' and result.get('ok'):
                        if scoped_rows := inbox_day_rows(result['pages'], inbox_day, attachments=web_attachment_rows):
                            prefetched_inbox = await prefetch_inbox_day(
                                environment, result, scoped_rows, arguments.get('cookie_file'),
                                index_attachments=deadline - clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 180,
                            )
                            inbox_day = None
                    add_step(trajectory, "system", "Đọc nguồn được chỉ định trong đề.", extra={"initial_read": step_data})
                    write_trajectory(path, trajectory, context, api_key)
                    if not result.get("ok"):
                        continue
                    if (single_pdf and read.name == 'read_document' and len(expected_outputs) == 1
                            and expected_outputs[0].casefold().endswith('.csv')
                            and (rows := filtered_purchase_table(instruction, result)) is not None):
                        output = expected_outputs[0]
                        script = (
                            'import csv\nfrom pathlib import Path\n'
                            f'rows = {rows!r}\npath = Path({output!r})\npath.parent.mkdir(parents=True, exist_ok=True)\n'
                            "with path.open('w', encoding='utf-8', newline='') as stream:\n"
                            '    csv.writer(stream).writerows(rows)\n'
                            "with path.open(encoding='utf-8', newline='') as stream:\n"
                            '    if list(csv.reader(stream)) != [[code, name, str(amount)] for code, name, amount in rows]:\n'
                            "        raise ValueError('CSV readback mismatch')\n"
                        )
                        writer = SimpleNamespace(name='write_outputs', arguments=json.dumps({
                            'command': shlex.join(['python3', '-X', 'utf8', '-c', script]),
                        }))
                        _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                    json_requirements=output_requirements)
                        add_step(trajectory, 'system', 'Lọc toàn bộ bảng PDF và đọc lại CSV đã lưu.',
                                 extra={'purchase_rows': len(rows), 'output_checks': written.get('output_checks', [])})
                        write_trajectory(path, trajectory, context, api_key)
                        if written.get('ok'):
                            context.metadata['stop_reason'] = 'purchase_table_verified'
                            context.metadata['output_checks'] = written.get('output_checks', [])
                            return
                    if xml_reconciliation and read.name == 'read_table' and len(json_outputs) == 1:
                        shape = json_requirements.get(json_outputs[0])
                        if (isinstance(shape, dict) and 'dated_references' not in shape
                                and (rule := ledger_reference_rule(instruction, shape, result))):
                            shape['dated_references'] = rule
                            context.metadata['ledger_reference_cutoff'] = rule['cutoff']
                            system_prompt += (f" Báo cáo kiểm mã dòng từ {rule['path']} theo ngày chốt {rule['cutoff']}. "
                                              "Tạo danh sách mã cùng vòng lọc và tính tổng, tránh chép mã thủ công.")
                            messages[0] = {"role": "system", "content": system_prompt}
                    if xml_reconciliation and read.name == 'index_pdfs' and (index_path := result.get('index_path')):
                        reconciliation_pdf_seen = True
                        if not result.get('unindexed_files'):
                            documents = result.get('documents', ())
                            unread = [document['file'] for document in documents if document.get('unread')]
                            observed = {panel['file'] for frame in result.get('checkpoints', ())
                                        for panel in frame.get('panels', ())}
                            if set(unread) <= observed:
                                reconciliation_pdf_index = index_path
                                reconciliation_visual_orders = unread
                                reconciliation_indexed_orders = [document['file'] for document in documents]
                                reconciliation_indexed_orders.extend(name for duplicates in (result.get('duplicates') or {}).values()
                                                                     for name in duplicates)
                    if screen_decisions and read.name == "read_document":
                        policy = " ".join(result.get("lines", ()))
                        x11_running_balance |= all(term in policy.casefold() for term in ("số dư", "theo thứ tự", "còn lại"))
                        x11_reject_marks.extend(
                            mark for mark in rejected_document_marks(policy, x11_reason_codes)
                            if mark not in x11_reject_marks
                        )
                        x11_reject_marks = x11_reject_marks[:4]
                        if x11_document_field is None:
                            x11_document_field = required_document_field(policy, x11_reason_codes)
                    model_result = compact_prefetched_inbox(result) if web_workflow and read.name == "read_web" else result
                    prepared.append({**step_data, 'result': model_result})
                    if read.name == "read_web":
                        web_helper = result["helper_dir"]
                        if price_update and price_sources is None:
                            price_sources = observed_price_sources(result['pages'])
                        if xml_reconciliation:
                            remember_script_routes(reconciliation_routes, result['pages'])
                        if xml_reconciliation and len(json_outputs) == 1:
                            shape = json_requirements.get(json_outputs[0])
                            if (isinstance(shape, dict) and 'listing_scope' not in shape
                                    and (scope := pending_report_scope(instruction, shape, result['pages']))):
                                shape['listing_scope'] = scope
                        web_sources.update(saved_web_sources(result["pages"], arguments.get("cookie_file"), web_sources))
                        if web_workflow:
                            if service_write:
                                remember_web_batch(web_record_batches, result)
                            if (batch_path := result.get('batch_index', {}).get('path')) and 'inbox_batch' not in result:
                                web_page_batches[batch_path] = {'arguments': arguments, 'result': result}
                        if batch := web_pdf_batch(result):
                            web_pdf_batches[batch['directory']] = batch
                        if web_workflow and navigation_rounds < navigation_round_limit:
                            navigation_rounds += 1
                            navigation_seen.update(arguments['urls'])
                            navigation_seen.update(page['url'] for page in result['pages'])
                            if links := named_web_links(
                                instruction, result['pages'], seen=navigation_seen,
                                navigation_labels=stock_navigation_labels if stock_count_window else (),
                            ):
                                reads.append(SimpleNamespace(name='read_web', arguments=json.dumps({
                                    'urls': links, 'cookie_file': arguments['cookie_file'],
                                    'inspect_scripts': not stock_count_window,
                                })))
                        if (reconciliation_pdf_seen and len(json_outputs) == 1
                                and isinstance(shape, dict)):
                            for selection, filters in reconciliation_listing_reads(result['pages'], shape.get('listing_scope')):
                                details = await read_web_rows(environment, selection, web_sources,
                                                              inherit_listing_fields=True, cell_filters=filters)
                                add_step(trajectory, 'system', 'Nạp chi tiết từ bảng nguồn đã đọc.', extra={
                                    'initial_read': {'tool': 'read_web_rows', 'arguments': selection,
                                                     'cell_filters': filters, 'result': details},
                                })
                                write_trajectory(path, trajectory, context, api_key)
                                if not details.get('ok'):
                                    continue
                                remember_web_batch(web_record_batches, details)
                                if not filters and (batch_path := details.get('batch_index', {}).get('path')):
                                    batch = web_record_batches.get(batch_path)
                                    listing_count = next(table['row_count'] for page in result['pages']
                                                         if page.get('data_path') == selection['data_path']
                                                         for table in page.get('tables', ())
                                                         if table.get('index') == selection['table_index'])
                                    if batch and batch['count'] == listing_count:
                                        batch['full_listing'] = True
                                web_sources.update(saved_web_sources(details['pages'], details.get('cookie_file'), web_sources))
                                if batch_path := details.get('batch_index', {}).get('path'):
                                    web_page_batches[batch_path] = {'arguments': selection, 'result': details}
                                pointers = json.loads(web_read_pointer(json.dumps(details, ensure_ascii=False)))
                                prepared.append({'tool': 'read_web_rows', 'arguments': selection,
                                                 'result': pointers})
                if prepared and not contact_sheets:
                    stock_history = None
                    stock_snapshot = None
                    stock_api = None
                    if stock_count_window and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60:
                        observed_pages = [page for source in prepared if source['tool'] == 'read_web'
                                          for page in source['result'].get('pages', ())]
                        if history_spec := observed_stock_history(instruction, stock_count_window, observed_pages):
                            arguments = {'stock_history': history_spec, 'cookie_file': COOKIE_PATH.search(instruction)[1]}
                            history = await collect_web_pages(environment, arguments)
                            add_step(trajectory, 'system', 'Đọc chứng từ phát sinh sau ngày chốt kiểm kê.', extra={
                                'initial_read': {'tool': 'read_stock_history', 'arguments': arguments, 'result': history},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if history.get('ok'):
                                history_pages = history.get('pages', ())
                                web_sources.update(saved_web_sources(history_pages, arguments['cookie_file'], web_sources))
                                stock_history = {key: history[key] for key in ('listing_url', 'count', 'documents', 'batch_index')
                                                 if key in history}
                                if len(history_pages) == 1:
                                    stock_history['data_path'] = history_pages[0]['data_path']
                        if (deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60
                                and (snapshot_spec := observed_stock_snapshot(instruction, observed_pages))):
                            arguments = {'stock_snapshot': snapshot_spec, 'cookie_file': COOKIE_PATH.search(instruction)[1]}
                            snapshot = await collect_web_pages(environment, arguments)
                            add_step(trajectory, 'system', 'Đọc đủ bảng tồn hiện tại theo kho kiểm kê.', extra={
                                'initial_read': {'tool': 'read_stock_snapshot', 'arguments': arguments, 'result': snapshot},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if snapshot.get('ok'):
                                stock_snapshot = {key: snapshot[key] for key in ('listing_url', 'records', 'pages')}
                                stock_forms_path = snapshot.get('forms_path')
                                if stock_forms_path:
                                    stock_snapshot['forms_path'] = stock_forms_path
                                    for page in snapshot.get('form_sources', ()):
                                        web_sources.setdefault(page['url'], {'cookie_file': arguments['cookie_file']})
                                        web_sources[page['url']]['forms'] = page['forms']
                                if (stock_history and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 30
                                    and (cutoff_sources := stock_cutoff_sources(
                                        prepared, stock_history, snapshot, snapshot_spec, stock_count_window,
                                    ))):
                                    cutoff_result = await collect_web_pages(environment, {'stock_cutoff': cutoff_sources})
                                    add_step(trajectory, 'system', 'Quy ngược tồn của kho từ các chứng từ đã đối chiếu.',
                                             extra={'stock_cutoff': cutoff_result})
                                    write_trajectory(path, trajectory, context, api_key)
                                    if cutoff_result.get('ok'):
                                        stock_snapshot['cutoff_balances'] = cutoff_result
                                        if stock_write_scope:
                                            stock_report_sources = observed_stock_report_sources(instruction, prepared, stock_snapshot)
                                            adjust_page = observed_stock_adjustment_page(observed_pages, snapshot['listing_url'])
                                            if stock_report_sources and (stock_forms_path or adjust_page):
                                                stock_batch_inputs = {
                                                    'snapshot': snapshot_spec, 'snapshot_path': snapshot['records']['path'],
                                                    'forms_path': stock_forms_path, 'adjust_page': adjust_page,
                                                    'cookie_file': arguments['cookie_file'],
                                                }
                        if (not (stock_history and stock_snapshot) and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS + 60
                                and (api_spec := observed_stock_api(instruction, stock_count_window, observed_pages))):
                            arguments = {'stock_api': api_spec, 'cookie_file': COOKIE_PATH.search(instruction)[1]}
                            api_sources = await collect_web_pages(environment, arguments)
                            add_step(trajectory, 'system', 'Đọc bảng tồn và chi tiết phiếu kho từ giao diện API.', extra={
                                'initial_read': {'tool': 'read_stock_api', 'arguments': arguments, 'result': api_sources},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if api_sources.get('ok'):
                                stock_api = api_sources
                    if price_sources:
                        price_sources['records'] = {}
                        for name, url in price_sources['listings'].items():
                            if deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS + 30:
                                break
                            read_args = {
                                'urls': [url], 'cookie_file': COOKIE_PATH.search(instruction)[1],
                                'pagination': {'rows_key': 'items', 'next_key': 'nextOffset', 'cursor_key': 'offset',
                                               'allow_array': True},
                            }
                            batch_read = SimpleNamespace(name='read_web', arguments=json.dumps(read_args))
                            arguments, batch = await run_tool(environment, batch_read)
                            add_step(trajectory, 'system', 'Đọc danh sách phục vụ cập nhật giá từ giao diện.', extra={
                                'initial_read': {'tool': batch_read.name, 'arguments': arguments, 'result': batch},
                                'resource': name,
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            if not batch.get('ok'):
                                continue
                            web_sources.update(saved_web_sources(batch['pages'], arguments.get('cookie_file'), web_sources))
                            if records := batch['pages'][0].get('records'):
                                price_sources['records'][name] = records
                            pointers = json.loads(web_read_pointer(json.dumps(batch, ensure_ascii=False)))
                            prepared.append({'tool': 'read_web', 'arguments': arguments, 'result': pointers})
                    if reconciliation_pdf_seen and len(json_outputs) == 1 and web_helper:
                        shape = json_requirements.get(json_outputs[0])
                        for url, source in list(web_sources.items()):
                            routes = reconciliation_routes.get(urlsplit(url)[:2], ())
                            requests = reconciliation_api_reads(url, routes)
                            if not isinstance(shape, dict) or 'listing_scope' in shape or not requests:
                                continue
                            cookie = source.get('cookie_file')
                            prefetched = await prefetch_reconciliation_json(
                                environment, web_helper + '/task_web.py', requests, cookie,
                            )
                            for batch in prefetched:
                                add_step(trajectory, 'system', 'Nạp nguồn từ endpoint trong script giao diện.', extra={
                                    'initial_read': {'tool': 'read_web', 'result': batch},
                                })
                                write_trajectory(path, trajectory, context, api_key)
                                if not batch.get('ok'):
                                    continue
                                pages = batch['pages']
                                if 'listing_scope' not in shape and (scope := pending_report_scope(instruction, shape, pages)):
                                    shape['listing_scope'] = scope
                                reconciliation_stock_listing = json_stock_listing(pages) or reconciliation_stock_listing
                                web_sources.update(saved_web_sources(pages, cookie, web_sources))
                                remember_web_batch(web_record_batches, batch)
                                pointers = json.loads(web_read_pointer(json.dumps(batch, ensure_ascii=False)))
                                prepared.append({'tool': 'read_web', 'result': pointers})
                            break
                    general_sources = prepared
                    if workbook_monthly_maxima:
                        scope = workbook_requirements[expected_outputs[0]]
                        area, = scope['workbook_edit_ranges']
                        final_row = int(re.search(r'\d+$', area['cells'])[0])
                        for entry in prepared:
                            source = entry['result']
                            if (entry['tool'] != 'read_table' or source.get('path') != scope['workbook_source']
                                    or not source.get('overview') or source.get('overview_partial')
                                    or source.get('text_profiles_partial')):
                                continue
                            maxima_notes_complete = any(
                                profile['sheet'] == area['sheet'] and str(profile.get('label')).casefold() == 'ghi chú'
                                and profile.get('sampled_through_row', 0) >= final_row and not profile.get('values_partial')
                                and profile.get('distinct_count') == len(profile.get('values', ()))
                                and all(not note.get('text_truncated') for note in profile.get('values', ()))
                                for profile in source.get('text_profiles', ())
                            )
                            if maxima_notes_complete:
                                break
                    if workbook_reads and not workbook_edits and len(expected_outputs) == 1 and (
                        payroll := payroll_workbook_command(instruction, prepared, expected_outputs[0])
                    ):
                        writer = SimpleNamespace(name='write_outputs', arguments=json.dumps({
                            'command': payroll, 'timeout_sec': 30,
                        }))
                        _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                    json_requirements=output_requirements)
                        add_step(trajectory, 'system', 'Nối bảng công và làm thêm theo mã nhân viên, tính và đọc lại bảng lương.',
                                 extra={'payroll_workbook': written})
                        write_trajectory(path, trajectory, context, api_key)
                        if written.get('ok'):
                            context.metadata['stop_reason'] = 'payroll_workbook_verified'
                            context.metadata['output_checks'] = written.get('output_checks', [])
                            return
                    if sales and web_helper:
                        def trace_order_preparation(message, result):
                            add_step(trajectory, 'system', message, extra={'order_preparation': result})
                            write_trajectory(path, trajectory, context, api_key)

                        order_batch, attachment_images = await prepare_orders(
                            environment, web_helper, sales, prepared, COOKIE_PATH.search(instruction)[1],
                            trace_order_preparation,
                        )
                        if order_batch:
                            general_sources = {key: order_batch[key] for key in ('evidence', 'policy', 'policies')}
                            source_images.extend(attachment_images)
                    if approval and web_helper:
                        policies = [read['result'] for read in prepared if read['tool'] == 'read_document']
                        if len(policies) == named_pdfs and policies and all(
                            policy.get('lines') and not policy.get('next_args') for policy in policies
                        ):
                            pages = [page for read in prepared if read['tool'] == 'read_web' for page in read['result']['pages']]
                            approval_cookie = COOKIE_PATH.search(instruction)[1]
                            batch = await run_approval(environment, web_helper, 'collect', scope=approval,
                                                       pages=pages, cookie=approval_cookie)
                            if batch.get('ok'):
                                approval_batch = batch
                                batch['filing_deadlines'] = filing_deadlines(policies, batch['records'])
                                batch['policy_checks'] = reimbursement_checks(policies, batch['records'], batch['filing_deadlines'])
                                general_sources = {'policies': policies, 'scoped_review': batch}
                            add_step(trajectory, 'system', 'Đọc danh sách, hồ sơ và PDF trong phạm vi duyệt.', extra={
                                'approval_scope': approval, 'result': batch,
                            })
                            write_trajectory(path, trajectory, context, api_key)
                    if shop_transaction and shop_transaction[0] == 'tender' and web_helper:
                        shop_kind, scope, _, run_shop, shop_tool, shop_prompt = shop_transaction
                        shop_cookie = COOKIE_PATH.search(instruction)[1]

                        def trace_tender_preparation(message, result):
                            add_step(trajectory, 'system', message, extra={'tender_preparation': result})
                            write_trajectory(path, trajectory, context, api_key)

                        shop_batch, shop_images = await prepare_tender(
                            environment, web_helper, scope, prepared, shop_cookie, trace_tender_preparation,
                        )
                        if shop_batch:
                            shop_source = instruction + '\n\n' + json.dumps(shop_batch['evidence'], ensure_ascii=False)
                            source_images = shop_images
                    elif shop_transaction and web_helper:
                        shop_kind, scope, read_rules, run_shop, shop_tool, shop_prompt = shop_transaction
                        policies = [read['result'] for read in prepared if read['tool'] == 'read_document']
                        shop_rules = read_rules(policies) if read_rules and len(policies) == named_pdfs else None
                        snapshots = [read['result']['snapshot_path'] for read in prepared if read['tool'] == 'read_table'
                                     and read['result'].get('snapshot_path')]
                        listed_pdfs = {item for read in prepared for item in read['result'].get('source_paths', ())
                                       if item.casefold().endswith('.pdf')}
                        warranty_ready = (shop_kind == 'warranty' and len(snapshots) == 1 and len(policies) >= named_pdfs
                                          and listed_pdfs <= {policy.get('path') for policy in policies})
                        if shop_rules or warranty_ready:
                            shop_cookie = COOKIE_PATH.search(instruction)[1]
                            collect = {'scope': scope, 'cookie': shop_cookie}
                            if shop_kind == 'refund':
                                collect['pages'] = [page for read in prepared if read['tool'] == 'read_web'
                                                    for page in read['result']['pages']]
                            elif shop_kind == 'warranty':
                                collect.update(snapshot=snapshots[0], documents=policies)
                            batch = await run_shop(environment, web_helper, 'collect', **collect)
                            if batch.get('ok'):
                                shop_batch = batch
                                if shop_kind == 'warranty':
                                    shop_source = instruction + '\n\nCăn cứ đã đọc:\n' + json.dumps(
                                        batch['evidence'], ensure_ascii=False,
                                    )
                                    if len(batch['images']) <= 4:
                                        for candidate in batch['images']:
                                            call = SimpleNamespace(name='view_image', arguments=json.dumps({
                                                'path': candidate['path'], 'page': candidate['page'],
                                            }))
                                            arguments, image = await run_tool(environment, call)
                                            encoded = image.pop('image_base64', None)
                                            add_step(trajectory, 'system', 'Chuẩn bị ảnh xác minh bảo hành.', extra={
                                                'initial_read': {'tool': call.name, 'arguments': arguments, 'result': image},
                                                'label': candidate['label'],
                                            })
                                            write_trajectory(path, trajectory, context, api_key)
                                            if not encoded:
                                                shop_batch = None
                                                break
                                            shop_images.extend([
                                                {'type': 'text', 'text': candidate['label']},
                                                {'type': 'image_url', 'image_url': {
                                                    'url': f"data:{image['media_type']};base64,{encoded}",
                                                }},
                                            ])
                                    else:
                                        shop_batch = None
                                    if shop_batch and shop_images:
                                        source_images = shop_images
                                else:
                                    shop_source = instruction + '\n\nThể lệ đã đọc từ PDF:\n' + shop_rules['text']
                                if shop_kind == 'refund':
                                    evidence = batch['evidence']
                                    shop_source += '\n\nNội dung phiếu và sản phẩm đã ghép với đơn:\n' + json.dumps(
                                        {'request': evidence['ticket']['request'],
                                         'requested_items': evidence['requested_items']},
                                        ensure_ascii=False,
                                    )
                            add_step(trajectory, 'system', 'Đọc phiếu, đơn và dữ liệu nghiệp vụ trong phạm vi yêu cầu.',
                                     extra={f'{shop_kind}_preparation': batch})
                            write_trajectory(path, trajectory, context, api_key)
                    observations = json.dumps(general_sources, ensure_ascii=False)
                    messages[1] = {"role": "user", "content": instruction + "\n\nNguồn đã đọc trong container. "
                                   "Dùng các kết quả và đường dẫn này để tránh mở lại cùng nguồn.\n" + observations}
                    if stock_history is not None:
                        messages[1]['content'] += '\n\nLịch sử đã lọc theo kho và ngày.\n' + json.dumps(stock_history, ensure_ascii=False)
                        system_prompt += (
                            " Kiểm loại và ngày trong documents của lịch sử đã đọc. Nếu có batch_index.path hoặc data_path, "
                            "dùng load_web_records với đường dẫn đó để đọc toàn văn các chứng từ trong cùng script. "
                            "Tính tồn ngày chốt trước khi gửi phiếu và dùng các dòng đã đối chiếu để ghi kết quả."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if stock_snapshot is not None:
                        messages[1]['content'] += '\n\nBảng tồn hiện tại đã đọc đủ theo kho kiểm kê.\n' + json.dumps(
                            stock_snapshot, ensure_ascii=False,
                        )
                        system_prompt += (
                            " Đọc stock_snapshot từ records.path, một dict tra theo mã hàng với tên cột nguyên văn. "
                            + ("cutoff_balances.path là dict theo cùng mã hàng, mỗi dòng có at_cutoff, snapshot và "
                               "movements đã tính từ chi tiết chứng từ. Dùng at_cutoff để đối chiếu số đếm của các dòng đủ "
                               "điều kiện, rồi phân loại, lập phiếu và báo cáo từ cùng bản tính. "
                               if 'cutoff_balances' in stock_snapshot else
                               "Dùng trực tiếp bảng tồn và lịch sử đã nạp cùng bản chép biên bản để tính trong một script. ")
                            + "Chỉ mở lại bảng tồn khi chuẩn bị gửi form hoặc đọc lại trạng thái đã lưu."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if stock_api is not None:
                        messages[1]['content'] += '\n\nTồn và chi tiết phiếu sau ngày chốt đã đọc đủ qua API.\n' + json.dumps(
                            stock_api, ensure_ascii=False,
                        )
                        system_prompt += (
                            " Nạp tệp JSON stock-api-sources đã lưu ở path. balances tra theo SKU và chứa kho, số tồn, "
                            "nhóm vật tư và giá vốn nếu giao diện cung cấp. documents chứa từng chi tiết phiếu đúng kho "
                            "và khoảng ngày. Dùng stock_ledger_movements(documents, signs=..., expected_documents=...) "
                            "với dấu loại phiếu theo quy chế và expected_documents lưu trong cùng tệp. "
                            "Dùng số tồn và phiếu đã đọc để quy ngược, tính và ghi báo cáo trước khi mở lại để xác minh."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if price_sources:
                        messages[1]['content'] += '\n\nThao tác đổi giá đã đọc từ giao diện và các danh sách đã lưu.\n' + json.dumps(
                            price_sources, ensure_ascii=False,
                        )
                        system_prompt += (
                            " Mỗi tệp records.path là mảng JSON, dùng trực tiếp kết quả json.load để lặp các hàng. "
                            "Dùng các hàng này để nối mã nhà cung cấp, kiểm sản phẩm và điều kiện giá. "
                            "Nếu một nguồn cần thiết còn thiếu trong records, đọc theo URL trong listings trước khi tính. "
                            "Chỉ giải tham số trong route theo record_binding và gửi đúng method đã đọc, với trường được giao diện nêu. "
                            "Từ cùng kế hoạch, chỉ gửi giá còn thiếu, đọc lại từng mã rồi ghi JSON."
                        )
                        messages[0] = {"role": "system", "content": system_prompt}
                    if workbook_reads and (workbook_tax_policy := workbook_tax_excerpt(prepared)):
                        system_prompt += " " + WORKBOOK_TAX_REVIEW
                        messages[0] = {"role": "system", "content": system_prompt}
                        messages[1]["content"] += (
                            "\n\nTrích nguyên văn phần chịu thuế và miễn thuế từ " + workbook_tax_policy['path']
                            + "\n" + workbook_tax_policy['text']
                        )
                if source_images:
                    messages.append({"role": "user", "content": source_images})
                    image_observed = True
                initial_picture = bool(source_images)
                if display or remote_desktop:
                    screenshot = (SimpleNamespace(name="view_screen", arguments=json.dumps({
                        "display": display[1], "coordinates": False, "prepare_ocr": True,
                    })) if display else SimpleNamespace(name="view_remote_screen", arguments="{}"))
                    screen_connection = {**remote_desktop, "prepare_ocr": True} if remote_desktop else None
                    arguments, result = await run_tool(environment, screenshot, remote_desktop=screen_connection)
                    encoded = result.pop("image_base64", None)
                    if display and encoded:
                        x11_view = result
                        if table := observed_x11_table_maximum(result, instruction):
                            x11_table_maxima.append(table)
                        if screen_decisions:
                            x11_decision_panel = decision_panel(result, x11_reason_codes)
                            if x11_decision_panel:
                                result["decision_panel"] = x11_decision_panel
                    if remote_desktop and result.get("frame_sha256"):
                        remote_view = result
                        if approval_department:
                            remember_approval_detail(approval_details, result, approval_department)
                        if customer_correspondence:
                            correspondence_initial_inbox = result
                        if start_url := visible_start_url(result.get("initial_browser_url")):
                            remote_desktop["start_url"] = start_url
                    if encoded:
                        if remote_desktop and self.options.desktop_trace_frames:
                            preserve_desktop_frame(self.logs_dir, result, encoded, name="initial")
                        initial_picture = True
                        width, height = result["size"]
                        description = f"Ảnh màn hình nhiệm vụ trước khi thao tác, {width} × {height} pixel."
                        if remote_desktop and remote_desktop.get("start_url"):
                            description += " Có thể dùng return_to_start để mở lại trang này nếu tab làm việc bị đóng."
                        if (panel := result.get("taskbar_top")) is not None:
                            description += f" Thanh tác vụ desktop bắt đầu ở y={panel}. Cuộn để xem nội dung bên dưới."
                        if result.get("coordinates"):
                            description += " Các vạch ở viền hiển thị tọa độ pixel gốc."
                        if controls := result.get("controls"):
                            description += " Điều khiển đang thấy: " + json.dumps(controls[:12], ensure_ascii=False)
                        if labels := result.get("labels"):
                            description += " Nhãn OCR và tọa độ tâm theo pixel: " + json.dumps(labels, ensure_ascii=False)
                            if result.get("link_labels"):
                                description += " Liên kết gạch chân đã nhận diện: " + json.dumps(result["link_labels"], ensure_ascii=False)
                            if remote_desktop and (matches := matching_task_labels(instruction, labels, result.get("link_labels", ()))):
                                result["task_label_matches"] = matches
                                description += " Các nhãn trùng cụm từ được nhấn mạnh trong đề: " + json.dumps(matches, ensure_ascii=False)
                                if department_approval:
                                    initial_scoped_review_rows = scoped_review_rows(matches)
                        if remote_json_workflow and (initial_path := result.get("path")):
                            scope_rows = [" | ".join(cell["text"] for cell in match.get("same_row", ()))
                                          for match in result.get("task_label_matches", ()) if match.get("same_row")]
                            before = f"\n\nẢnh trước mọi thao tác: {initial_path}. "
                            if scope_rows:
                                before += "Các hàng OCR trùng cụm phạm vi trong đề, gồm cả trạng thái có sẵn: "
                                before += "\n" + "\n".join(scope_rows)[:1200]
                            messages[1] = {"role": "user", "content": messages[1]["content"] + before}
                        messages.append({"role": "user", "content": [
                            {"type": "text", "text": description},
                            {"type": "image_url", "image_url": {"url": f"data:{result['media_type']};base64,{encoded}"}},
                        ]})
                    add_step(trajectory, "system", "Chụp màn hình được chỉ định trong đề.", extra={
                        "initial_read": {"tool": screenshot.name, "arguments": arguments, "result": result},
                    })
                    write_trajectory(path, trajectory, context, api_key)
                    if remote_json_workflow and (jump := pending_queue_action(instruction, result)):
                        queue_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
                        queue_connection = {**remote_desktop, "locate_page": credit_review}
                        arguments, queue = await run_tool(environment, queue_call, remote_desktop=queue_connection)
                        encoded = queue.pop("image_base64", None)
                        if encoded and queue.get("frame_sha256"):
                            remote_view = queue
                            matches = matching_task_labels(instruction, queue.get("labels", ()), queue.get("link_labels", ()))
                            queue["task_label_matches"] = matches
                            if credit_pending_status:
                                for entry in pending_credit_orders(queue, credit_pending_status):
                                    credit_pending_orders[entry["id"]] = entry
                                if credit_pending_orders and (queue_url := visible_start_url(queue.get("initial_browser_url"))):
                                    location = urlsplit(queue_url)
                                    # A cropped OCR address can contain only the prefix of a filter value.
                                    if not location.query and location[:2] == urlsplit(remote_desktop.get("start_url", ""))[:2]:
                                        remote_desktop["start_url"] = queue_url
                            if self.options.desktop_trace_frames:
                                preserve_desktop_frame(self.logs_dir, queue, encoded, name="initial-queue")
                            description = ("Ảnh sau khi mở liên kết hoặc lối tắt trạng thái được nêu trong đề. "
                                           "Kiểm tiêu đề, tổng số và trạng thái các hàng trước khi xét. "
                                           + json.dumps({key: queue.get(key) for key in ("path", "link_labels", "task_label_matches")},
                                                        ensure_ascii=False))
                            messages.append({"role": "user", "content": [
                                {"type": "text", "text": description},
                                {"type": "image_url", "image_url": {"url": f"data:{queue['media_type']};base64,{encoded}"}},
                            ]})
                        add_step(trajectory, "system", "Mở hàng đợi theo trạng thái trong đề.", extra={
                            "initial_read": {"tool": queue_call.name, "arguments": arguments, "result": queue},
                        })
                        write_trajectory(path, trajectory, context, api_key)

                    if quotations and remote_view and remote_desktop.get("start_url"):
                        quotation_current_image = []

                        async def quotation_screen(actions, note):
                            screen_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": actions}))
                            ask, captured = await run_tool(environment, screen_call, remote_desktop=remote_desktop)
                            if data := captured.pop("image_base64", None):
                                quotation_current_image[:] = [
                                    {"type": "text", "text": f"{note} Ảnh hiện tại {captured['path']}."},
                                    {"type": "image_url", "image_url": {"url": f"data:{captured['media_type']};base64,{data}"}},
                                ]
                                if self.options.desktop_trace_frames:
                                    preserve_desktop_frame(self.logs_dir, captured, data, name=f"quote-{len(trajectory['steps'])}")
                            add_step(trajectory, "system", note, extra={"quotation_screen": {"arguments": ask, "result": captured}})
                            write_trajectory(path, trajectory, context, api_key)
                            return captured

                        async def quotation_crop(source, region, note):
                            image_call = SimpleNamespace(name="view_image", arguments=json.dumps({"path": source, "region": region}))
                            ask, captured = await run_tool(environment, image_call)
                            data = captured.pop("image_base64", None)
                            if data and self.options.desktop_trace_frames:
                                preserve_desktop_frame(self.logs_dir, captured, data, name=f"quote-{len(trajectory['steps'])}")
                            add_step(trajectory, "system", note, extra={"quotation_image": {"arguments": ask, "result": captured}})
                            write_trajectory(path, trajectory, context, api_key)
                            if data:
                                return [{"type": "text", "text": note}, {"type": "image_url", "image_url": {
                                    "url": f"data:{captured['media_type']};base64,{data}",
                                }}]
                            return None

                        async def quotation_draft_text(frame, top):
                            width, height = frame["size"]
                            reading = SimpleNamespace(name="ocr_image", arguments=json.dumps({
                                "path": frame["path"], "language": "eng", "psm": 11,
                                "region": [0, top + 8, width, height - top - 36], "max_lines": 28,
                            }))
                            ask, read = await run_tool(environment, reading)
                            add_step(trajectory, "system", "Đọc lại người nhận và mã thư trong vùng soạn.", extra={
                                "quotation_draft": {"arguments": ask, "result": read},
                            })
                            write_trajectory(path, trajectory, context, api_key)
                            return "\n".join(read.get("lines", ()))

                        frame, quotation_evidence, quotation_images = await collect_quotation_evidence(
                            remote_view, quotation_screen, quotation_crop, lambda: deadline - clock() >= 140,
                        )
                        if frame.get("frame_sha256"):
                            remote_view = frame
                        if quotation_evidence:
                            context.metadata["quotation_source_count"] = len(quotation_evidence["quotes"])
                            if len(json_outputs) == 1:
                                structured_quotation_tool = quotation_report_tool(quotation_evidence)
                                if structured_quotation_tool:
                                    quotation_facts = quotation_source_facts(quotation_evidence)
                        elif quotation_current_image:
                            messages.append({"role": "user", "content": [*quotation_images[-4:], *quotation_current_image]})
                refusal_codes = receipt_refusal_codes(prepared) if delivery_receipts and '"tu_choi"' in instruction else {}
                receipt_report_fields = {'chenh_lech', 'tu_choi', 'tong_gia_tri_nhap', 'phieu_giao',
                                         'ma_hang', 'loai', 'so_luong', 'ma_ly_do'}
                receipt_codes = None
                receipt_sources = set()
                receipt_routes = set()
                if (delivery_receipts and len(json_outputs) == len(expected_outputs) == 1
                        and all(f'"{field}"' in instruction for field in receipt_report_fields)):
                    receipt_codes = receipt_discrepancy_codes(prepared)
                    receipt_routes = receipt_api_routes([page for read in prepared if read['tool'] == 'read_web'
                                                        for page in read['result'].get('pages', ())])
                    receipt_sources = {item for read in prepared for item in read['result'].get('source_paths', ())
                                       if not item.casefold().endswith('.pdf')}
                    receipt_sources.update(item for item in source_names if re.search(
                        r'\.(?:png|jpe?g|tiff?|webp|bmp)$', item, re.I))
                for turn in range(1, self.max_turns + 1):
                    deadline = align_wall_deadline(timeout, wall_deadline)
                    remaining = self.max_turns - turn
                    reviewing_expansion = expansion_review is not None
                    invoice_batches = tuple(path for path, batch in web_record_batches.items() if batch.get('invoices'))
                    report_shape = json_requirements.get(json_outputs[0]) if len(expected_outputs) == len(json_outputs) == 1 else None
                    if (xml_reconciliation and invoice_batches and isinstance(report_shape, dict)
                            and {'listing_scope', 'dated_references'} <= report_shape.keys()
                            and report_shape.get('invoice_indexes') != invoice_batches):
                        report_shape['invoice_indexes'] = invoice_batches
                        output_check_current = False
                        outputs_changed = True
                    write_reserve_started = (service_write or document_workflow or tree_workflow) and (
                        deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    config_written = config_note and outputs_changed
                    stock_write_recorded = bool(stock_count_window and context.metadata.get('service_write_responses'))
                    stock_adjustments_without_ack = {
                        sku: delta for sku, delta in stock_report_adjustments.items()
                        if acknowledged_stock_adjustments.get(sku) != delta
                    } if acknowledged_stock_adjustments else {}
                    structured_stock_due = bool(stock_report_sources and not stock_basis_path and stock_report_attempts < 2)
                    batch_report_due = (batch_write_confirmed or stock_write_recorded) and not batch_report_requested
                    stock_report_due = stock_write_recorded and batch_report_due
                    if (remaining <= 4 or outputs_changed or turn == 10 or write_reserve_started or stock_report_due) and (
                        expected_outputs and not output_check_current
                    ):
                        output_issues = await inspect_outputs(environment, expected_outputs, output_requirements, context,
                                                              trajectory, package=package_output)
                        output_check_current = True
                        outputs_changed = False
                        write_trajectory(path, trajectory, context, api_key)
                    verified_outputs = output_check_current and all(
                        entry["status"] == "ok" for entry in context.metadata["output_checks"]
                    )
                    if quotation_reply_verified and verified_outputs:
                        context.metadata["stop_reason"] = "quotation_reply_verified"
                        break
                    verify_web_report = (xml_reconciliation and service_write and isinstance(report_shape, dict)
                                         and bool(report_shape.keys() & {'dated_references', 'listing_scope'}))
                    maxima_write_due = maxima_notes_complete and maxima_write_requests < 2 and not verified_outputs
                    review_now = verified_outputs and not output_review_used
                    web_write_review = web_workflow and service_write and review_now
                    app_state_pending = (web_workflow and service_write and verified_outputs
                                         and (not context.metadata.get('service_write_responses')
                                              or xml_reconciliation and not web_state_update_requested))
                    web_state_update = (app_state_pending and len(expected_outputs) == len(json_outputs) == 1
                                        and web_helper and (not verify_web_plan or web_plan_path)
                                        and bool(web_record_batches or stock_forms_path))
                    repeated_root = any(item["status"] == "possible_repeated_directory" for item in output_issues)
                    restore_due = review_now and plan_writer == "restore_layers" and not plan_saved
                    seconds_left = max(0, int(deadline - clock()))
                    if seconds_left <= 15 and verified_outputs:
                        context.metadata["stop_reason"] = "time_budget"
                        break
                    reminders = []
                    ready_to_build = (
                        len(expected_outputs) == len(json_outputs) == 1 and len(web_tables) >= 2
                        and turn >= min(5, max(2, self.max_turns - 2)) and not json_builder_succeeded
                        and not verified_outputs and not service_write
                    )
                    plan_now = ready_to_build and bool(planned_keys) and not rules_recorded and remaining >= 3
                    build_now = ready_to_build and not plan_now
                    local_build = (bool(expected_outputs) and not verified_outputs and not web_sources
                                   and not image_observed and not service_write and not desktop)
                    report_reserve_turns = 4 if web_workflow else 2
                    if web_record_batch:
                        report_reserve_turns = 6
                    service_report_due = service_write and bool(output_issues) and (
                        batch_report_due or remaining <= report_reserve_turns or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    web_json_due = (service_report_due and web_workflow and (remaining <= 1 or stock_report_due)
                                    and (not web_record_batch or context.metadata.get('service_write_responses'))
                                    and len(json_outputs) == len(expected_outputs) == 1
                                    and any(issue['path'] in json_outputs for issue in output_issues))
                    stock_draft_due = bool(stock_count and recent_web_json and not verified_outputs
                                           and len(json_outputs) == len(expected_outputs) == 1)
                    mail_plan_due = (verify_web_plan and mail_plan_day and prefetched_inbox
                                     and not web_plan_path and not mail_plan_requested and remaining >= 4
                                     and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                                     and (write_blocked_by_plan or seconds_left <= MAIL_PLAN_RESERVE_SECONDS))
                    repair_mail_plan = (mail_plan_needs_repair and not web_plan_path
                                        and remaining >= 2 and seconds_left > 90)
                    reconciliation_sources = {}
                    if xml_reconciliation:
                        if invoice_batches:
                            reconciliation_sources['invoice_batches'] = invoice_batches
                        if reconciliation_pdf_index:
                            reconciliation_sources['pdf_index'] = reconciliation_pdf_index
                            reconciliation_sources['indexed_order_files'] = reconciliation_indexed_orders
                            if reconciliation_visual_orders:
                                reconciliation_sources['visual_order_files'] = reconciliation_visual_orders
                        stock_batches = [path for path, batch in web_record_batches.items()
                                         if batch.get('json_stock') or any({'Mã hàng', 'Số lượng'} <= set(headers)
                                                                           for headers in batch['table_headers'])]
                        if stock_batches:
                            reconciliation_sources['stock_batches'] = stock_batches
                        if reconciliation_stock_listing:
                            reconciliation_sources['stock_listing'] = reconciliation_stock_listing
                    reconciliation_ready = (reconciliation_pdf_index and any(
                        batch.get('xml_attachments') for batch in web_record_batches.values()
                    ) and any(batch['fields'] and batch['table_headers'] or batch.get('json_records')
                              for batch in web_record_batches.values()))
                    reconciliation_repair = xml_reconciliation and any(
                        issue['status'] in {'invalid_entries', 'invalid_lists', 'unexpected_keys', 'missing_keys',
                                            'invalid_ledger_references', 'invalid_ledger_totals', 'missing_observed_records'}
                        for issue in output_issues
                    )
                    reconciliation_rules_due = (
                        verify_web_report and not verified_outputs
                        and reconciliation_rules_attempts < 2
                        and isinstance(report_shape, dict)
                        and {'invoice_indexes', 'listing_scope'} <= report_shape.keys()
                        and {'invoice_batches', 'pdf_index', 'stock_batches'} <= reconciliation_sources.keys()
                        and (reconciliation_stock_listing or any(
                            web_record_batches[path].get('full_listing') and web_record_batches[path]['complete']
                            for path in reconciliation_sources['stock_batches']
                        ))
                        and len(report_shape.get('entry_integers', ())) == len(report_shape.get('root_lists', ())) == 1
                        and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    web_record_build_due = (web_workflow and service_write and not verify_web_plan
                                            and len(expected_outputs) == len(json_outputs) == 1
                                            and not verified_outputs and not web_record_build_requested
                                            and SERVICE_OUTPUT_RESERVE_SECONDS < seconds_left
                                            and (reconciliation_ready or seconds_left <= 250 and sum(
                                                bool(batch['fields']) for batch in web_record_batches.values()) >= 2))
                    planned_web_build = (web_plan_path and len(expected_outputs) == len(json_outputs) == 1
                                         and not verified_outputs and not planned_web_build_requested)
                    write_due = service_report_due or restore_due or (
                        (archive_manifest is not None or version_groups) and not plan_saved and turn in (3, 5)
                    ) or (
                        plan_writer == "summarize_logs" and not plan_saved and turn in (2, 4)
                    ) or (
                        plan_writer == "classify_tree" and (turn == 1 or recovering_length and turn <= 3)
                        and bool(contact_sheets)
                    ) or (
                        tree_workflow and bool(output_issues) and not repeated_root and (
                            turn == 10 or (plan_writer in ("select_versions", "classify_tree") and turn == 5)
                            or (copy_index and turn in (14, 18)) or remaining <= 2 or write_reserve_started
                        )
                    ) or (
                        local_build and not tree_workflow and bool(output_issues) and (repeat_blocked or turn >= 10)
                    ) or (
                        document_workflow and bool(output_issues) and (remaining <= 2 or seconds_left <= 90)
                    )
                    document_visual_review = (
                        verified_outputs and bool(document_review_frames) and not document_review_used
                        and remaining >= 1 and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                    )
                    pending_payers = tuple(source for source, payer in disputed_payers.items()
                                           if payer['receipt'] not in receipt_review_written
                                           and receipt_review_attempts.get(source, 0) < 2)[:2]
                    can_review_payers = (receipt_name_review and not document_visual_review and remaining >= 1 and seconds_left > 45)
                    refine_payers = (tuple(source for source in pending_payers if source not in receipt_refinement_attempted)
                                     if can_review_payers and remaining >= 2 and seconds_left > 80 else ())
                    resolve_payers = bool(can_review_payers and pending_payers and not refine_payers)
                    pending_reasons = tuple(source for source in receipt_source_numbers if source not in receipt_reason_attempted)[:4]
                    can_review_reasons = (receipt_reason_review and verified_outputs and document_review_used
                                          and not (document_visual_review or refine_payers or resolve_payers)
                                          and remaining >= 1 and seconds_left > 45)
                    refine_reasons = (tuple(source for source in pending_reasons if source not in receipt_reason_crops
                                            and receipt_reason_crop_attempts.get(source, 0) < 2)
                                      if can_review_reasons and remaining >= 2 and seconds_left > 80 else ())
                    read_reasons = bool(can_review_reasons and pending_reasons and not refine_reasons)
                    confirm_reasons = (tuple(
                        source for source, readings in receipt_reasons.items()
                        if len(readings) == 1 and source not in receipt_reason_confirmations
                        and (initial := receipt_initial_reasons.get(source))
                        and initial.casefold() != next(iter(readings)).casefold()
                    )[:2] if can_review_reasons and not pending_reasons else ())
                    reason_read_sources = pending_reasons if read_reasons else confirm_reasons
                    pages_with_crops = {key[:2] for key in document_review_frames if key[2]} if document_visual_review else set()
                    crop_candidates = []
                    if (document_visual_review and handwritten and remaining >= 3
                            and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS + 30):
                        if handwritten_names:
                            if (document_crop_rounds == 0 or document_crop_rounds < 4
                                    and len(document_name_crops) > document_name_crops_before_request):
                                crop_candidates = [key for key in document_review_frames
                                                   if not key[2] and key[:2] not in document_name_crops][-4:]
                        elif document_crop_rounds == 0:
                            crop_candidates = [key for key in document_review_frames if key[:2] not in pages_with_crops][-4:]
                    transcribe_now = (
                        image_transcription and not single_pdf and image_observed
                        and not transcription_requested and not write_due and not document_visual_review
                        and (not verified_outputs or handwritten)
                        and remaining >= 3 and seconds_left > SERVICE_OUTPUT_RESERVE_SECONDS
                        and consecutive_gateway_errors < 2
                    )
                    unread_handwritten = sorted(listed_handwritten_images - opened_handwritten_images)
                    phase = "work"
                    review_image_paths = ()
                    if document_visual_review or refine_payers or resolve_payers or refine_reasons or reason_read_sources:
                        phase = "review"
                    elif transcribe_now:
                        phase = "transcribe"
                    elif plan_now:
                        phase = "plan"
                    elif build_now:
                        phase = "build"
                    elif write_due or (maxima_write_due and maxima_write_requests):
                        phase = "write"
                    elif review_now:
                        phase = "review"

                    recent_picture = (turn == 1 and initial_picture) or (
                        last_image_turn > 0 and turn - last_image_turn == 1
                    )
                    use_specialist = specialist and (recent_picture or phase != "work")
                    request_model = specialist if use_specialist else model
                    route_reason = initial_reason
                    if use_specialist:
                        route_reason = "specialist_for_observed_image" if recent_picture else f"specialist_for_{phase}"
                    model_order = (request_model,)
                    if self.options.allow_model_fallback:
                        model_order = tuple(dict.fromkeys((request_model, *recovery_models)))
                    if recovering_timeout:
                        if self.options.allow_model_fallback and specialist:
                            model_order = tuple(dict.fromkeys((request_model, specialist, *model_order)))
                        remaining_models = tuple(name for name in model_order if name not in timed_out_models)
                        if remaining_models:
                            model_order = remaining_models
                            if request_model != model_order[0]:
                                request_model, route_reason = model_order[0], "gateway_timeout_fallback"
                    execution_mode = bool(
                        local_build and local_execution_without_reasoning or web_execution_without_reasoning
                        or mail_plan_due or repair_mail_plan or planned_web_build or web_state_update or reconciliation_repair
                        or reconciliation_rules_due or approval_batch or order_batch or shop_batch or stock_draft_due
                    )
                    recovering_response = recovering_length or recovering_timeout
                    execution_request = (recovering_response or execution_mode or transcribe_now or document_visual_review
                                         or (write_due and plan_writer == "classify_tree"))
                    thinking_allowed = self.options.enable_thinking and not execution_request
                    request_history = solving_messages(messages) if build_now and rules_recorded else messages
                    has_saved_source_text = context.metadata.get("image_transcription_saved", False)
                    image_limit = 0 if has_saved_source_text and turn - last_image_turn > 3 and not handwritten else 4
                    if handwritten and transcribe_now:
                        image_limit = 1
                    if remote_desktop:
                        latest_content = messages[-1]["content"]
                        latest_images = (sum(part["type"] == "image_url" for part in latest_content)
                                         if isinstance(latest_content, list) else 0)
                        image_limit = min(image_limit, max(1, min(latest_images, 4)))
                    if recovering_timeout:
                        image_limit = min(image_limit, 2 if consecutive_gateway_errors == 1 else 0)
                    quotation_report_due = quotation_evidence and not quotation_send_attempted and quotation_build_attempts < 3
                    correspondence_sources_ready = customer_correspondence and correspondence_ready(
                        correspondence_tickets, correspondence_inbox, correspondence_frames,
                    )
                    structured_correspondence_tool = (
                        correspondence_report_tool(instruction, correspondence_tickets)
                        if correspondence_sources_ready and len(json_outputs) == 1 else None
                    )
                    correspondence_report_due = (correspondence_sources_ready and not correspondence_plan
                                                 and not correspondence_send_attempts and correspondence_report_attempts < 3)
                    report_images = (correspondence_report_images(correspondence_inbox, correspondence_frames,
                                                                  correspondence_previews)
                                     if correspondence_report_due else [])
                    if report_images or quotation_report_due and quotation_images:
                        image_limit = 0
                    saved_checkpoints = desktop_checkpoint_message(desktop_checkpoints) if remote_json_workflow else None
                    tool_limit = WORKBOOK_TOOL_CONTEXT_CHARS if workbook_reads or document_workflow else TOOL_CONTEXT_CHARS
                    if web_workflow:
                        tool_limit = WEB_TOOL_CONTEXT_CHARS
                    if remote_desktop:
                        tool_limit = REMOTE_TOOL_CONTEXT_CHARS - (len(saved_checkpoints["content"]) if saved_checkpoints else 0)
                    request_messages, compacted, tool_chars = bounded_messages(
                        request_history, image_limit=image_limit,
                        tool_char_limit=tool_limit, remote=remote_desktop is not None, web=web_workflow,
                    )
                    if saved_checkpoints:
                        request_messages.insert(2, saved_checkpoints)
                    if quotation_evidence:
                        request_messages.insert(2, {"role": "user", "content": (
                            "Thư yêu cầu, quy chế đọc từ PDF và báo giá trong ảnh đã đối chiếu theo mã. "
                            "Mã nhà cung cấp ở trường supplier là đúng nguyên văn tiêu đề, giữ y nguyên mã. "
                            + json.dumps(quotation_evidence, ensure_ascii=False)
                            + ("\nDữ kiện đọc rõ đối chiếu theo mã: " + json.dumps(quotation_facts, ensure_ascii=False)
                               if quotation_facts else "")
                        )})
                    if correspondence_frames:
                        request_messages.insert(2, {"role": "user", "content": (
                            "Các chi tiết phiếu và thư đã đọc theo mã. Dùng ảnh đã lưu để xác minh dấu hoặc chữ còn mơ hồ. "
                            "Đọc các mục còn thiếu rồi thực hiện thay đổi và kiểm lại trên giao diện. "
                            + json.dumps(list(correspondence_frames.values())[-8:], ensure_ascii=False)
                        )})
                    if correspondence_tickets:
                        request_messages.insert(2, {"role": "user", "content": (
                            "Phạm vi đã OCR từ các phiếu đang mở và thư mới nhất nhận diện được cho từng khách. "
                            "Đối chiếu với ảnh nếu thiếu người gửi hoặc MST. Dùng mã thư gốc này khi soạn. "
                            + json.dumps({"tickets": list(correspondence_tickets.values()),
                                          "latest_inbox": list(correspondence_inbox.values()),
                                          "sent_readback": correspondence_sent}, ensure_ascii=False)
                        )})
                    if ((credit_review or remote_json_workflow and not rules_recorded)
                            and (policy_text := document_text_message(desktop_policy_text))):
                        request_messages.insert(2, policy_text)
                    if credit_pending_orders:
                        queue_rows = [{**entry, "saved_status": credit_order_readbacks[record]}
                                      if record in credit_order_readbacks else entry
                                      for record, entry in credit_pending_orders.items()]
                        request_messages.insert(2, {"role": "user", "content": (
                            "Các đơn đã đọc từ hàng đợi ban đầu và trạng thái đã kiểm lại sau lưu, nếu có. "
                            "Hoàn thành các đơn còn chờ và ghi JSON theo bằng chứng. "
                            + json.dumps(queue_rows, ensure_ascii=False)
                        )})
                    if (remote_json_workflow or local_desktop) and (progress := desktop_progress_message(desktop_progress)):
                        request_messages.insert(2, progress)
                    if x11_decision_panel:
                        observations = json.dumps(x11_decision_panel["observed_controls"], ensure_ascii=False)
                        reminders.append(
                            "Tọa độ OCR thấy trong khung quyết định trước thao tác là " + observations
                            + ". Kiểm lại các tọa độ từ ảnh và dùng apply_screen_decisions với mã bản ghi hiện trong chi tiết. "
                            "Nếu một điều khiển chưa có tọa độ OCR, xem ảnh toàn màn hình hoặc phóng riêng khu vực đó."
                        )
                    if x11_running_balance:
                        reminders.append(
                            "Quy chế yêu cầu xét theo thứ tự với số dư còn lại. Trước khi lưu, dùng số nguyên "
                            "và kiểm số dư ngay trước từng hàng theo thứ tự trong tài liệu. Đưa vào apply_screen_decisions "
                            "balance={remaining: số dư đọc lại trước lô, insufficient_reason: mã quy chế nếu thiếu số dư}, "
                            "và amount cho mọi mục. Mục từ chối giữ nguyên số dư. Chỉ dùng mã thiếu số dư khi tiền mục "
                            "lớn hơn số dư ngay trước mục đó và các điều kiện ưu tiên cao hơn đều đạt."
                        )
                    if x11_reject_marks:
                        reminders.append(
                            "Đọc dấu trên từng ảnh trước khi kết luận hợp lệ. document_marks cho biết dấu màu "
                            "đã nhận dạng, kèm clipped nếu mép ảnh khuất chữ. Đối chiếu ảnh và quy chế trước khi lưu. "
                            + json.dumps(x11_reject_marks, ensure_ascii=False)
                        )
                    if x11_document_field:
                        reminders.append(
                            "Kiểm ô chứng từ của từng phiếu trên ảnh trước khi áp dụng lý do thiếu số dư. "
                            "Khi nhiều điều kiện vi phạm cùng lúc, áp thứ tự ưu tiên trong quy chế. "
                            + json.dumps(x11_document_field, ensure_ascii=False)
                        )
                    request_tools = available_tools
                    if web_state_update:
                        request_tools = [*available_tools, WEB_STATE_TOOL]
                    if image_transcription and image_observed:
                        request_tools = [*request_tools, IMAGE_TEXT_TOOL]
                    if pending_reminder:
                        reminders.append(pending_reminder)
                    if stock_adjustments_without_ack:
                        reminders.append(
                            "Báo cáo kiểm kê đã lưu. Phản hồi các form đã gửi chưa xác nhận những mã và lượng này: "
                            + json.dumps(stock_adjustments_without_ack, ensure_ascii=False)
                            + ". Đọc lại phiếu cùng số biên bản, gửi các điều chỉnh thực sự còn thiếu trên đúng trang "
                            "của từng mã, rồi đối chiếu đủ các phiếu. Một form chỉ lưu các ô của trang đó."
                        )
                    if credit_calculation_for and remaining >= 3:
                        reminders.append(
                            f"Hai ảnh bảng nguồn của {credit_calculation_for} vừa được chụp và giữ theo mã khách. "
                            "Gọi check_credit_ledger với hóa đơn, phân bổ, ngày và các đơn đã đối chiếu trên ảnh. "
                            "Khai báo theo dữ liệu đọc được để công cụ kiểm độ đầy đủ trước khi xét."
                        )
                        if (ocr_rows := credit_source_rows.get(credit_calculation_for)) is not None:
                            reminders.append("OCR đã nối các dòng nguồn. Kiểm số trên ảnh và dùng các dòng này. "
                                             "Công cụ sẽ điền hóa đơn và phân bổ theo mã khách đã đọc. "
                                             + json.dumps(ocr_rows, ensure_ascii=False))
                        if (base_limit := credit_profile_limits.get(credit_calculation_for)) is not None:
                            reminders.append(f"Hạn mức đọc trên hồ sơ khách là {base_limit} đồng. "
                                             "Dùng mức đã đọc hoặc trích điều khoản cho phép điều chỉnh.")
                    if (version_groups and turn <= 5) or (archive_manifest and (plan_saved or turn <= 5)):
                        request_tools = [tool for tool in request_tools if tool["function"]["name"] not in
                                         ("run_shell", "write_outputs")]
                    if archive_manifest and plan_saved and verified_outputs:
                        reminders.append("Đã kiểm hash toàn cây sau khi khôi phục. Đối chiếu cutoff, blocked, "
                                         "directories và report. Nếu đúng thì kết thúc, chỉ gọi lại restore_layers "
                                         "khi có bằng chứng tham số sai.")
                    if plan_writer == "summarize_logs" and plan_saved and verified_outputs:
                        request_tools = [tool for tool in available_tools if tool["function"]["name"] == plan_writer]
                        reminders.append(
                            "Công cụ đã đối chiếu JSON trên đĩa. Kiểm lại tham số với tài liệu, audit liệt kê "
                            "giờ trống thô trước miễn trừ. Nếu đúng thì kết thúc, chỉ gọi lại khi có bằng chứng "
                            "cần đổi quy tắc. Không chạy parser khác."
                        )
                    if repeated_root:
                        reminders.append(
                            "Chỉ có một thư mục con trùng tên thư mục đích. Kiểm tra ngay bằng run_shell. "
                            "Nếu lồng thừa một cấp, chuyển nội dung lên đúng cấp và bỏ thư mục con rỗng, "
                            "giữ nguyên các bản đã chọn."
                        )
                    if tree_workflow and turn in (4, 7) and not verified_outputs and not (
                        protected_plan or ((version_groups or archive_manifest) and turn <= 5)
                    ):
                        reminders.append(
                            "Nếu còn nhiều tệp cùng mẫu, xử lý cả nhóm bằng một script Python lưu ở /tmp. "
                            "Ghi ngay phần đã xác minh vào đích, in số lượng theo định dạng và danh sách "
                            "chưa xử lý để bổ sung. Dành lượt xem ảnh cho dấu và dòng không đọc chắc."
                        )
                    require_labels = direct_labels and not protected_plan and not plan_saved and turn <= 5
                    if partial_labels or require_labels:
                        request_tools = [t for t in request_tools if t["function"]["name"] not in
                                         ("run_shell", "write_outputs")]
                    if partial_labels:
                        reminders.append("Bổ sung visual_labels cho các tệp chưa xét bằng classify_tree. "
                                         "Nhãn trước được giữ tự động, dùng [] cho tệp đã xét cần loại.")
                    if protected_plan:
                        request_tools = protected_plan.tools(request_tools)
                        reminders.append(
                            "Đã đọc lại và xác minh đầu ra trên đĩa. " + SKILLS[plan_writer].review +
                            " Nếu đúng thì kết thúc. Chỉ sửa qua " + plan_writer +
                            " khi có revision_evidence nêu nguồn, sai lệch và thay đổi. Không viết lại bằng script."
                        )
                    general_review = review_now and not protected_plan and plan_writer != "summarize_logs" and not archive_manifest
                    if tree_workflow and review_now and plan_writer == "select_versions" and seconds_left > 45:
                        overlap = await check_report_overlap(environment, copy_index, roots, directories[0], json_outputs[0])
                        if overlap:
                            reminders.append(overlap)
                            add_step(trajectory, "system", overlap)
                    if tree_workflow and config_note and (general_review or (config_written and verified_outputs)):
                        if config_source and seconds_left > 45:
                            diff = await check_config_changes(environment, config_source, directories[0],
                                                              index["text_files"])
                            if diff and diff != last_config_diff:
                                reminders.append(diff)
                                add_step(trajectory, "system", diff)
                            last_config_diff = diff
                            if config_candidates:
                                pending = await check_config_assignments(environment, directories[0], config_candidates)
                                if pending is not None:
                                    config_pending = pending
                                    add_step(trajectory, "system", "Đối chiếu khóa và giá trị từ phụ lục với cấu hình đích.",
                                             extra={"config_assignment_pending": pending})
                        if general_review:
                            reminders.append(config_note)
                    if config_optional_note:
                        reminders.append(config_optional_note)
                    if config_pending or (config_candidates and not verified_outputs):
                        reminders.append(
                            "Đối chiếu các ứng viên cập nhật có dấu tích dưới đây. Xác minh quyền người ký, "
                            "hiệu lực và quy tắc an toàn, rồi ghi đúng khóa và giá trị khi đủ điều kiện. "
                            "Nếu đã lưu cây đích, danh sách chỉ gồm các hàng chưa khớp đọc lại. "
                            + json.dumps(config_pending or config_candidates, ensure_ascii=False)
                        )
                    if tree_workflow and general_review:
                        reminders.append(
                            "Kiểm tra độc lập trên đĩa: so tập đường dẫn thực với kế hoạch theo cả hai chiều, "
                            "đối soát số liệu trong JSON với từng nguồn và kiểm tra các ngoại lệ theo phụ lục."
                        )
                    if unread_handwritten:
                        reminders.append(
                            "Ảnh đã liệt kê và chưa xem: " + ", ".join(unread_handwritten) + ". "
                            "Mở mỗi ảnh trước khi xác định trùng phiếu hoặc tính kết quả từ ảnh đó."
                        )
                    if remote_view and desktop_unchanged_clicks >= 2 and remote_view.get("link_labels"):
                        links = remote_view["link_labels"][:12]
                        reminders.append(
                            "Các cú bấm gần đây chưa đổi danh sách. Dùng nhãn của liên kết đúng mục đã thấy với "
                            "click_label hoặc inspect_visible_links. Các liên kết ở ảnh mới nhất là "
                            + json.dumps(links, ensure_ascii=False)
                        )
                    if remote_view and desktop_crop_reads.get(remote_view.get("path"), 0) >= 2:
                        reminders.append(
                            "Đã phóng ảnh màn hình hiện tại nhiều lần. Nếu đã thấy toàn bộ ô cần xét, ghi nhận bằng "
                            "chứng và tiếp tục thao tác. Nếu ô bị cắt, cuộn hoặc đổi cỡ trang rồi chụp vị trí mới."
                        )
                    if preview := (remote_view or {}).get("decision_preview"):
                        if preview["already_saved"]:
                            reminders.append(
                                f"Phiếu {preview['record']} đã được xác nhận và đọc lại. Về danh sách để làm tiếp."
                            )
                        elif preview.get("reason_value_unread"):
                            reminders.append(
                                f"Trang xem trước từ chối {preview['record']} chưa đọc được giá trị ở dòng Mã lý do. "
                                "Kiểm dòng đó trên ảnh. Nếu thiếu mã theo quy chế, dùng nút Quay lại trên trang để "
                                "trở về form của cùng bản ghi, điền mã ở ô nhập rồi mở lại xem trước. "
                                "Chỉ xác nhận khi giá trị ở bảng xem trước đã khớp."
                            )
                        else:
                            reminders.append(
                                f"Trang đang mở là xem trước của {preview['record']}. So quyết định và mã lý do trên ảnh "
                                f"với quy chế. Nếu đã khớp, bấm nút Xác nhận ở {preview['confirm_center']} và đọc lại cùng "
                                "bản ghi trước khi đưa vào báo cáo. Nếu còn sai, dùng Quay lại để sửa."
                            )
                    if remote_view and (document_label := remote_view.get("document_label")):
                        if document_label in recorded_desktop_documents:
                            reminders.append(
                                "Đã ghi quy tắc sau khi quan sát PDF đang mở. Nếu phần đã ghi đủ, áp dụng và trở lại giao diện tác vụ."
                            )
                            if remote_desktop.get("start_url") and desktop_unchanged_clicks >= 2:
                                reminders.append(
                                    "Nếu không còn thấy tab làm việc hoặc quay lại không đổi trang, dùng return_to_start."
                                )
                        elif remote_view.get("document_text_unreadable"):
                            reminders.append(
                                "Chưa đọc được nội dung vùng PDF đang hiện. Quan sát ảnh và đưa trang tài liệu vào "
                                "vùng nhìn hoặc điều chỉnh mức phóng của trình xem trước khi ghi quy tắc. "
                                "Nếu vừa chờ và ảnh chưa đổi, đổi cách xem thay vì tiếp tục chờ."
                            )
                        elif planned_keys and not rules_recorded and not recovering_timeout:
                            reminders.append(
                                "Ảnh đang hiển thị tài liệu PDF. Đọc document_text cùng ảnh. Chụp phần còn thiếu nếu cần. "
                                "Khi đã đọc đủ, ghi quy tắc vào record_rules để dùng sau khi quay lại tab ứng dụng."
                            )
                    credit_queue_departure = None
                    if credit_review and credit_pending_orders and remote_desktop.get("start_url"):
                        reminders.append(
                            "Sau khi lưu và ghi nhận quyết định, dùng return_to_start để quay về danh sách. "
                            "Harness sẽ mở lại hàng đợi khi thấy lối tắt đúng trạng thái và có thể mở đơn còn chờ đầu tiên. "
                            "Nếu đã ở chi tiết đơn, xem điều khiển và đối chiếu sổ công nợ trước khi lưu."
                        )
                        if remote_view and (confirmed := remote_view.get("confirmed_credit_order")):
                            reminders.append(f"Đã đọc lại trạng thái cuối của {confirmed}. "
                                             "Dùng return_to_start để mở đơn còn chờ hoặc build_json nếu đã xử lý đủ.")
                        waiting = credit_pending_orders.keys() - credit_order_readbacks.keys()
                        if waiting and remote_view and remote_view.get("ok"):
                            if confirmed := remote_view.get("confirmed_credit_order"):
                                credit_queue_departure = ("saved", confirmed)
                            elif evidence := remote_view.get("customer_reference_read"):
                                customer = evidence["customer"]
                                if (not evidence.get("returned_to_order", {}).get("matches") and any(
                                    record in credit_calculated_orders and credit_pending_orders[record].get("customer") == customer
                                    for record in waiting
                                )):
                                    credit_queue_departure = ("profile", customer)
                            if credit_queue_departure in credit_queue_departures:
                                credit_queue_departure = None
                            if credit_queue_departure:
                                reminders.append("Gọi view_remote_screen với return_to_start để mở đơn tiếp theo từ hàng đợi.")
                    if credit_review and (modal_button := credit_modal_button(remote_view)):
                        x, y = modal_button["center"]
                        reminders.append(f"Nút {modal_button['text']} trong hộp thoại hiện tại ở x={x}, y={y}. "
                                         "Kiểm mã đơn và trường đang nhập trước khi bấm. Đọc lại trạng thái sau lưu.")
                        if reason_point := modal_reason_field(remote_view, modal_button):
                            x, y = reason_point
                            reminders.append(f"Ô Mã lý do ở x={x}, y={y}, ngay dưới nhãn. "
                                             "Điền nguyên văn mã quy chế vào ô này trước khi gửi.")
                    if customer_correspondence and (compose := compose_guide(remote_view)):
                        reminders.append(compose)
                    if correspondence_status_codes:
                        reminders.append("Mã trạng thái đọc từ chú thích bảng phiếu: "
                                         + json.dumps(correspondence_status_codes, ensure_ascii=False)
                                         + ". Dùng trạng thái đã đóng cho đúng hàng phiếu được chấp nhận, bấm Lưu và đọc lại.")
                        closed = correspondence_status_codes.get("closed", "")
                        opened = correspondence_status_codes.get("open", "")
                        if closed and opened and closed[0] != opened[0] and closed[0].isalpha():
                            reminders.append(f"Nếu menu chỉ có hai trạng thái trong chú thích, sau khi mở ô chọn, "
                                             f"có thể dùng phím {closed[0]} rồi Enter để chọn trạng thái đóng. "
                                             "Đọc mã trạng thái trên đúng hàng trước khi bấm Lưu.")
                    if uses_reason_codes and turn > 1:
                        reminders.append(
                            "Khi ghi mã lý do, dùng nguyên văn mã của trường hợp tương ứng trong quy định. "
                            "Đọc lại quy định nếu chỉ còn tên hoặc số điều khoản trong ngữ cảnh."
                        )
                    if web_workflow and (remaining <= 5 or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
                        reminders.append(
                            "Chốt các thao tác và tệp từ dữ liệu đã kiểm tra trong container. "
                            "Dùng danh sách đầy đủ để phát hiện mã thiếu, và đọc lại trạng thái sau xác nhận."
                        )
                    if web_workflow and service_write and (
                        turn % 4 == 0 or write_due or web_write_review or xml_reconciliation and app_state_pending
                    ):
                        if forms := observed_post_forms(web_sources):
                            form_hint = (
                                "Với form soạn thư trên trang danh sách, dùng chính page_url của trang chứa form "
                                "và điền mã thư gốc vào trường trả lời. " if xml_reconciliation else ""
                            )
                            reminders.append(
                                "Các mẫu form POST đã thấy nằm tại các trang dưới đây. Dùng form có đúng trường "
                                "cho từng thao tác và trang đã tải tương ứng từng bản ghi. Đối chiếu tên nút "
                                "và tiêu đề đã đọc. Dùng page_url để mở form, form_url là đích POST. "
                                + form_hint + json.dumps(forms, ensure_ascii=False)
                            )
                        if any(check.get('entry_count') == 0 for check in context.metadata.get('output_checks', ())):
                            reminders.append(
                                "Báo cáo đã lưu hiện có 0 mục. Đối chiếu tập yêu cầu thuộc phạm vi với phép nối nguồn. "
                                "Nếu có yêu cầu cần xử lý, ghi lại báo cáo khi đã xác minh từng mục."
                            )
                    if web_workflow and context.metadata.get('service_write_responses') and turn > 1:
                        reminders.append(
                            "Một hoặc nhiều thao tác ghi đã nhận phản hồi. Đọc trạng thái lưu, dùng lại ID hoặc thư đã gửi "
                            "và chỉ thực hiện các thao tác còn thiếu."
                        )
                    if web_plan_path and verify_web_plan:
                        reminders.append(
                            f"Kế hoạch đã lưu ở {web_plan_path}. Dùng nguyên giá trị đã đối chiếu trong kế hoạch khi gửi. "
                            "Nếu phát hiện mâu thuẫn, tính lại các mục chưa gửi trước khi cập nhật."
                        )
                    if planned_web_build:
                        reminders.append(
                            "Chạy build_json cho kế hoạch vừa duyệt. Biến plan đã chứa các thao tác và giá trị đã lưu. "
                            "Gán result đúng cấu trúc báo cáo theo đề ngay trong script. Dùng một lô thực hiện các "
                            "thao tác đã đối chiếu. Với chứng từ có dòng chi tiết, lấy page['url'] của trang trả về "
                            "sau submit_form. Tìm form POST thêm dòng trong page['forms'], áp từng dòng đã tính, "
                            "rồi GET kiểm đủ mã, số lượng, đơn giá và tổng tiền trước khi gửi thư. Nếu chưa biết "
                            "form chi tiết, in form đã quan sát và kiểm tiếp trước khi báo hoàn tất."
                        )
                    if mail_plan_due:
                        reminders.append(
                            "Chốt kế hoạch từ các thư, bảng và tệp đã đọc. Đối chiếu từng người gửi với dữ liệu đã lưu "
                            "và ghi một lần bằng record_web_plan, gồm các thao tác đã tính và căn cứ loại. "
                            "Nếu còn thiếu dữ kiện, ghi mục cùng nguồn cần kiểm vào pending. "
                            "Chỉ ghi lên ứng dụng khi đã kiểm xong."
                        )
                    if repair_mail_plan:
                        reminders.append(
                            "Sửa đúng các mục được công cụ báo. Giữ các giá trị và thao tác đã kiểm. "
                            "Với thư có mã trả lời khác, đọc nội dung thư mới nhất để tính lại nếu yêu cầu đã đổi. "
                            "Ghi lại kế hoạch bằng record_web_plan ngay trước khi thực thi."
                        )
                    if web_record_build_due:
                        if reconciliation_ready:
                            reminders.append(
                                f"Đọc source_data['purchase_orders'] đã nạp từ chỉ mục PDF {reconciliation_pdf_index}. "
                                "Lấy mã số thuế từ sellers và số lượng, đơn giá, thành tiền từ items. "
                                "Nếu ô OCR còn thiếu, in tên tệp và trường cần kiểm."
                            )
                        if invoice_batches:
                            reminders.append(
                                "Script build_json có sẵn source_data['invoices']. Lấy khóa sổ từ "
                                "(i['seller']['mst'], i['header']['khhdon'], i['header']['shdon']) "
                                "và tổng hóa đơn từ int(i['payment']['tgtttbso']). Gán toàn bộ báo cáo vào result."
                            )
                        reminders.append(
                            "Tính và lưu JSON từ các lô đã lưu. Dùng load_web_records theo các đường dẫn dưới đây, "
                            "đối chiếu khóa nối và phạm vi trước khi áp công thức. Khi lỗi phép nối, báo khóa nguồn "
                            "còn thiếu thay vì gán trạng thái mặc định. Chỉ gửi hoặc đóng bản ghi đã đủ căn cứ. "
                            + json.dumps(list(web_record_batches.values())[-5:], ensure_ascii=False)
                        )
                    if reconciliation_rules_due:
                        reminders.append(
                            "Gọi build_reconciliation_report với đúng mã lý do và thứ tự ưu tiên từ quy chế. "
                            "seller_mismatch là sai mã thuế người bán. zero_remaining là số dư bằng 0. "
                            "quantity_mismatch là thực nhập ròng khác đơn hoặc hóa đơn. "
                            "amount_mismatch là lệch đơn giá, tổng tiền hoặc tiền phiếu so với số dư."
                        )
                        if reconciliation_visual_orders:
                            reminders.append(
                                "Chép dữ liệu đã chọn trên ảnh PDF vào visual_order_rows theo từng tên tệp: "
                                + ", ".join(reconciliation_visual_orders) + ". "
                                "Mỗi tệp là một mảng dòng có dấu ✓. Dòng người bán ghi MST rồi mã số thuế. "
                                "Dòng hàng ghi mã hàng, số lượng, đơn giá, thành tiền cách nhau bằng khoảng trắng. "
                                "Bỏ dòng dấu X. So ba số với ảnh trước khi gửi."
                            )
                        else:
                            reminders.append('Chỉ truyền rules. Các dòng được chọn trong PDF đã có trong chỉ mục.')
                    if reconciliation_repair and not reconciliation_rules_due:
                        reminders.append(
                            "Cần sửa cấu trúc của báo cáo đã lưu trước khi ghi tiếp lên ứng dụng. Dùng build_json nạp "
                            "báo cáo hiện tại, sửa các trường sai theo mẫu đề và kiểm tập mã còn chờ. Giữ số liệu đã đối soát. "
                            + json.dumps(output_issues, ensure_ascii=False)
                        )
                    if package_names and not verified_outputs:
                        entries = ', '.join(f'{code} → {name}' for code, name in sorted(package_names)[:24])
                        reminders.append(
                            f"Tên nộp đã đọc từ danh mục cho {package_path} gồm {entries}. "
                            "Dùng mã loại khi báo cáo cần mã và tên nộp đúng chính tả khi sao chép. "
                            "Đối chiếu thời hạn và tiêu chuẩn trước khi chọn tệp nguồn cho từng mục."
                        )
                    if general_review:
                        reminders.append(WORKBOOK_REVIEW if workbook_reads else
                                         DOCUMENT_REVIEW if document_workflow else OUTPUT_REVIEW)
                        if web_write_review:
                            reminders.append(
                                "Gọi công cụ để đọc lại trạng thái đã cam kết qua giao diện. Đối chiếu từng thao tác "
                                "bắt buộc với trạng thái thật, kể cả khi báo cáo đã đúng. Thực thi phần còn thiếu đã có "
                                "đủ căn cứ và cập nhật lại báo cáo nếu cần."
                            )
                        if handwritten:
                            reminders.append(
                                "Mở vùng có họ tên và đọc lại từng tiếng, dấu và nét cuối. Đối chiếu riêng dãy chữ số "
                                "của mã và từng từ trong lý do đã lưu với chính ảnh nguồn. Mở vùng có nhãn tương ứng "
                                "nếu một từ khiến lý do khó hiểu hoặc thiếu nghĩa. "
                                "Chép đủ cả cụm theo ảnh và sửa tệp nếu lệch."
                            )
                        if remote_desktop:
                            reminders.append(
                                "Kiểm cả giao diện desktop. So từng thao tác đề yêu cầu với giá trị đã lưu hoặc thư đã gửi. "
                                "Hoàn tất phần còn thiếu trước khi kết thúc."
                            )
                        if app_write and not context.metadata.get("service_write_responses"):
                            reminders.append(
                                "Tiện ích web chưa ghi nhận phản hồi HTTP cho thao tác ghi. Dùng GET đọc lại các bản ghi "
                                "trong phạm vi đề và đối chiếu với kế hoạch. Áp dụng phần thay đổi còn thiếu nếu có. "
                                "Nếu nguồn dẫn tới không có thay đổi hợp lệ, kiểm lại từng bản ghi làm căn cứ."
                            )
                    if expected_outputs and not verified_outputs and (
                        turn in {4, max(2, self.max_turns // 2)} or local_build and turn >= 6
                    ):
                        reminders.append(
                            "Tệp đích cần tạo: " + ", ".join(expected_outputs) + ". "
                            "Nếu đã có dữ liệu và quy tắc, chuyển sang script thực thi ngay. Script phải ghi tệp, "
                            "mở lại để kiểm tra và in số liệu đối soát. Với nguồn còn thiếu, lấy các nguồn còn lại cùng lượt."
                        )
                    if remote_json_workflow and turn in (7, max(8, self.max_turns // 2)) and not desktop_progress:
                        reminders.append(
                            "Ghi dữ kiện đã đọc theo mã bằng record_desktop_progress. Ngay trong lượt này có thể gọi "
                            "thêm công cụ desktop để tiếp tục thao tác đang làm."
                        )
                    if initial_scoped_review_rows and not desktop_progress:
                        reminders.append(
                            "Kiểm trạng thái trên ảnh của các hàng cùng phòng ban ở danh sách ban đầu trước khi cuộn. "
                            "Nếu OCR trạng thái thiếu nét, chụp cận đúng ô của hàng đó. Chỉ mở để xử lý và đưa vào "
                            "báo cáo phiếu đã xác minh chờ duyệt khi bắt đầu. Ghi các mã đầu tiên qua "
                            "record_desktop_progress và mở chi tiết trong cùng lượt. Hàng và trạng thái đọc trên ảnh đầu: "
                            + json.dumps(initial_scoped_review_rows, ensure_ascii=False)
                        )
                    if approval_readbacks:
                        reminders.append(
                            "Các quyết định vừa thực hiện đã được đọc lại trên giao diện. Dùng chúng làm mốc kiểm báo cáo: "
                            + json.dumps(approval_checkpoint_report(approval_readbacks), ensure_ascii=False)
                            + ". Với mỗi mã bổ sung, đối chiếu trạng thái chờ duyệt trước thao tác và trạng thái đã lưu "
                            "sau thao tác trong phiên này. Tính tổng từ đúng các phiếu vừa được duyệt."
                        )
                    if x11_table_maxima:
                        reminders.append(
                            "Các dòng số liệu đã thấy cho yêu cầu tìm giá trị cao nhất: "
                            + json.dumps(x11_table_maxima, ensure_ascii=False)
                            + ". Đối chiếu số và nguyên văn tên trên cùng dòng của ảnh. Nếu OCR thiếu tên, "
                            "quay về trang chứa bảng rồi mở candidate_region để đọc rõ trước khi điền hoặc đổi đáp án."
                        )
                    if remote_json_workflow and turn % 6 == 0 and any(note.get("to_do") for note in desktop_progress.values()):
                        reminders.append(
                            "Đối chiếu các mục to_do với dữ kiện đã ghi. Nếu một mục độc lập đã đủ căn cứ, dùng lượt "
                            "này để đi tới điều khiển lưu của mục đó, ghi và kiểm lại trước khi mở lại các nguồn đã đọc."
                        )
                    if remaining <= 2 or seconds_left <= 75:
                        reminders.append(
                            f"Còn {remaining + 1} lượt gọi model kể cả lượt này và khoảng {seconds_left} giây. "
                            "Ưu tiên lưu và kiểm tra kết quả đã xác minh."
                        )
                    if remote_desktop and (remaining <= 6 or seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
                        reminders.append(
                            "Ưu tiên dùng các lượt còn lại để lưu, đọc lại trạng thái và ghi báo cáo cho các kết quả đã "
                            "xác minh. Với form hoặc thư nhiều ô, gộp các thao tác nhập đã biết trong một lô, rồi kiểm "
                            "nội dung trước khi bấm nút ghi hoặc gửi."
                        )
                    if remaining <= 2 and output_issues:
                        reminders.append(
                            "Kiểm tra tệp đầu ra phát hiện " + json.dumps(output_issues, ensure_ascii=False)
                            + ". Tính, ghi và kiểm tra tệp cần thiết ngay trong lượt gọi kế tiếp."
                        )
                    if service_write and (turn in (4, 8) or review_now):
                        reminders.append(
                            "Kiểm tiến độ cập nhật dịch vụ. Nếu dữ liệu nguồn và trường gửi đã rõ, thực thi "
                            "ngay nhóm thay đổi đã xác minh, đọc lại trạng thái, rồi lưu báo cáo tương ứng."
                        )
                        if stock_count_window and not context.metadata.get("service_write_responses"):
                            reminders.append(
                                "Đối soát theo ngày kiểm kê trước khi ghi phiếu. Đọc đủ lịch sử cho kho đã chọn, "
                                "ghép theo mã hàng, giữ chứng từ làm căn cứ và kiểm các dòng có chênh lệch bằng 0 "
                                "sau khi quy ngược. Gộp lập phiếu và ghi JSON từ cùng danh sách đã kiểm."
                            )
                    if delivery_receipts and context.metadata.get("service_write_responses"):
                        reminders.append(
                            "Nếu còn bước đóng đơn, đọc lại các dòng đã nhập và ghi chú phiếu giao của đúng đơn. "
                            "Dùng close_reason từ check_receipt_close cho ô lý do dạng văn bản, rồi xác minh trạng thái đã lưu."
                        )
                        if receipt_report_written:
                            reminders.append(
                                "Báo cáo đã được ghi từ đầy đủ các phiếu nhập đọc lại và các quyết định từ chối. "
                                "Tiếp tục bước đóng đơn nếu quy chế yêu cầu."
                            )
                    if receipt_plans:
                        reminders.append(
                            "Đối chiếu phiếu giao, kho và trạng thái đơn theo quy trình trước khi dùng bản tính sau. "
                            "Nếu đã khớp và có form_arguments, gọi submit_web_form với các tham số đó. "
                            "So từng dòng trên phiếu nhập đã lưu với to_receive. Số còn phải giao sau khi nhập là phần "
                            "chưa nhận. Giữ phiếu đã khớp và ghi cả damaged, excess, shortage dương theo mã quy chế. "
                            + json.dumps(list(receipt_plans.values()), ensure_ascii=False)
                        )
                    if receipt_rejections and any(refusal_codes.values()):
                        observed_refusals = [{**entry, 'ma_ly_do': code} for entry in receipt_rejections.values()
                                             if (code := refusal_codes.get(entry.get('reason', 'invalid_order')))]
                        reminders.append(
                            'Đối chiếu quy chế cho từng phiếu giao bị từ chối. '
                            'Ghi các phiếu dưới đây vào báo cáo và chuyển sang lập phiếu cho đơn đủ điều kiện. '
                            + json.dumps(observed_refusals, ensure_ascii=False)
                        )
                    if receipt_preview:
                        reminders.append(
                            "Còn bản xem trước phiếu nhập. So mã đơn, số phiếu giao, kho và từng dòng với bản tính nguồn. "
                            "Nếu khớp, xác nhận bằng submit_web_form ngay và đọc lại phiếu đã lưu. "
                            + json.dumps(receipt_preview, ensure_ascii=False)
                        )
                    if stock_draft_due:
                        reminders.append(
                            f"Đã có bản tính tại {recent_web_json}. Dùng build_json ngay để nạp tệp này và gán result theo "
                            "cấu trúc đề. Nếu form đã rõ, dùng cùng script để đọc lại các phiếu của đúng kho và biên bản, "
                            "lập kế hoạch đầy đủ cho các dòng còn thiếu, gửi một lần và đọc lại số lượng đã lưu. "
                            "Nếu còn thiếu căn cứ để gửi, ghi phần báo cáo đã kiểm rồi dùng update_web_state cho phần "
                            "còn thiếu. Không lặp script chỉ tính lại và ghi vào /tmp."
                        )
                    elif service_report_due and web_workflow:
                        reminders.append(
                            "Chuyển sang lưu kết quả. Thực thi các thay đổi đã tính bằng submit_web_form hoặc submit_web_json, "
                            "hoặc dùng build_json để thực hiện lô, đọc lại trạng thái và ghi báo cáo trong một script. "
                            "Chỉ gọi write_outputs khi lệnh sẽ ghi và đối soát tệp đích."
                        )
                        if web_record_batch:
                            reminders.append(
                                "Dùng các lược đồ và lô đã đọc để chạy ngay một script đọc trạng thái hiện tại, "
                                "gửi phần đã đủ căn cứ mà còn thiếu, GET đối soát và lưu JSON từ kết quả. "
                                "Chỉ khảo sát thêm trường còn thiếu làm thay đổi kết quả hoặc chặn thao tác ghi."
                            )
                        if recent_web_json:
                            reminders.append(
                                f"Kiểm tra JSON tạm tại {recent_web_json}. "
                                "Đọc tệp, đối chiếu tập mã và các trường với đề, rồi ghi phần đã xác minh bằng build_json. "
                                "Gộp các thao tác dịch vụ đã xác minh vào cùng script khi lược đồ form đã rõ."
                            )
                        if web_json_due:
                            if stock_report_due:
                                reminders.append(
                                    "Dùng build_json để GET các phiếu đã lưu cùng kho và số biên bản. Đối chiếu mã "
                                    "và lượng điều chỉnh với bảng tính theo ngày chốt, rồi ghi JSON từ dữ kiện đã kiểm. "
                                "Giữ tập mã còn sai hoặc chưa lưu. Nếu form chia trang, dùng plan_filtered_form_posts "
                                "với cả tập còn thiếu trước khi gửi tiếp."
                                )
                            else:
                                reminders.append(
                                    "Lưu ngay JSON từ dữ kiện đã xác nhận. Cho lần ghi này chỉ tính và ghi tệp, "
                                    "để thao tác còn thiếu trên dịch vụ sang lượt công cụ riêng."
                                )
                    elif service_report_due:
                        reminders.append(
                            "Lượt này phải tạo tệp đích bằng write_outputs. Thực hiện các thay đổi còn thiếu và ghi báo cáo "
                            "trong cùng script. Nếu các thao tác đã xong, viết tệp ngay từ kết quả đã đọc lại. "
                            "Không gửi lại thao tác đã thành công."
                        )
                    elif plan_writer == "summarize_logs" and write_due:
                        reminders.append("Gọi summarize_logs với quy tắc từ tất cả bảng đã đọc. Kiểm mọi bí danh "
                                         "và thay đổi có hiệu lực. Chỉ điền tên khóa theo mẫu, không tính tay.")
                    elif plan_writer == "classify_tree" and write_due:
                        reminders.append(
                            "Gọi classify_tree ngay. Chỉ trả tham số, bỏ script. Dùng đường dẫn tương đối "
                            "khi tên trùng, tên ngắn khi duy nhất. "
                            "Nếu quy chế yêu cầu bảng tra theo khoảng ngày, điền đủ "
                            "lookup để tự tính nhóm CSV liên kết. Gán visual_labels cho mọi tên tệp còn lại "
                            "từ ảnh và bảng chữ, kể cả tệp không có nhãn dùng []."
                        )
                    elif plan_writer == "select_versions" and write_due:
                        reminders.append(
                            "Gọi select_versions ngay với quy tắc chọn bản. Không dùng tên tệp làm tiêu chí. "
                            "Đưa mã nhóm và mã loại vào template theo đúng quy định, {ext} gồm dấu chấm."
                        )
                    elif archive_manifest and write_due:
                        reminders.append("Gọi restore_layers. Đọc mốc trong phiếu, blocked gồm đúng các tên gói "
                                         "có dấu chéo ở cột trạng thái. Chỉ cho phép các thư mục được yêu cầu "
                                         "và đủ quyền sau khi áp dụng phụ lục. Đặt checksum_key theo mẫu.")
                    elif plan_writer == "restore_layers" and write_due:
                        reminders.append(
                            "Dùng restore_layers. Chỉ chọn một bản gốc mới nhất còn hợp lệ, theo các liên kết "
                            "cha con tới mốc yêu cầu, dừng trước lớp lỗi. report theo đề, không gộp chuỗi cũ."
                        )
                    elif copy_index and write_due:
                        reminders.append(
                            "Gọi save_copies ngay. report là JSON đầy đủ theo đề. files gồm mọi đường dẫn "
                            f"nguồn tuyệt đối và đích tương đối dưới {directories[0]}. Sau đó kiểm và sửa nếu cần."
                            " Đọc kỹ quy định đặt tên đích, nhóm phiên bản và loại trừ. Chỉ giữ cấu trúc nguồn "
                            "khi được yêu cầu. Phân biệt tệp bắt buộc giữ ở nguồn với tệp được sao chép."
                        )
                    elif tree_workflow and write_due:
                        reminders.append(
                            "Dùng write_outputs chạy script GHI vào /app/output ngay trong lượt này. "
                            "Không dùng lượt ghi chỉ để liệt kê hay đọc. Ghi cả báo cáo và cây đích nếu có. "
                            "Trạng thái đã lưu " + json.dumps(output_issues, ensure_ascii=False)
                        )
                    elif document_workflow and write_due:
                        reminders.append(
                            "Dùng write_outputs lưu và mở lại tệp đích trong lượt này từ dữ liệu đã xác minh."
                        )
                    if transcribe_now:
                        reminders.append(
                            "Dùng record_image_text ngay để lưu dữ liệu nguồn vừa nhìn thấy. Tách từng tài liệu. "
                            "Ghi mỗi hàng cùng mã, tiêu đề cột và số liệu; giữ ô trống, đánh dấu số còn mơ hồ. "
                            "Sau đó dùng chính tệp này khi nối với dữ liệu ứng dụng hoặc đối chiếu số liệu."
                        )
                        if delivery_receipts:
                            reminders.append(
                                "Chép số phiếu và số đơn mua trên hai dòng có nhãn gốc, rồi chép bảng dùng dấu |, "
                                "gồm cả STT, Mã hàng, Thực nhận và Hỏng nếu có trên ảnh. Giữ nguyên mã và số, "
                                "giữ dấu gạch ghi trong ô Hỏng. Chép nguyên tên và mã số thuế bên giao, "
                                "kèm ghi chú về phần còn thiếu sau dòng cuối."
                            )
                        if handwritten:
                            reminders.append(
                                "Chỉ chép các trường đầu ra cùng các giá trị nguồn cần đối chiếu, theo nhãn trên ảnh. "
                                "Giữ nguyên mã, ngày và tên. Chép đủ từng tiếng trong lý do và kiểm nghĩa của cả cụm. "
                                "Ghi riêng số tiền viết bằng số và nguyên văn số tiền bằng chữ, kèm chữ số hoặc "
                                "từ còn nghi ngờ để chọn đúng vùng phóng to."
                            )
                            if verified_outputs:
                                reminders.append("Ảnh mới cần được đối chiếu và cập nhật vào tệp đích đã lưu.")
                    if image_text_paths and expected_outputs and not verified_outputs and (
                        turn in (last_image_turn + 3, max(2, self.max_turns // 2)) or write_due
                    ):
                        reminders.append(
                            "Bản chép nguồn đã lưu ở " + ", ".join(image_text_paths) + ". "
                            "Đọc tệp này trong script để dùng lại đúng mã và số lượng. Chỉ mở lại vùng ảnh có ô mơ hồ."
                        )
                    if build_now:
                        reminders.append(
                            f"Đã có mẫu các bảng. Hoàn thành {json_outputs[0]} bằng build_json ngay lượt này. "
                            "Dùng load_page(url) trong script cho bảng đã biết và các trang chi tiết cần thiết. "
                            "Script phải gán result bằng toàn bộ kết quả đã tính, chỉ in số liệu đối soát. "
                            "Khi có đặc tả, triển khai từng nhánh, giữ phạm vi của từng chỉ tiêu độc lập và kiểm tra "
                            "bằng dữ liệu thực. Tận dụng các kết quả khám phá trước đó trong chính script tính."
                        )
                        if planned_keys:
                            reminders.append(f"result phải chứa các khóa {list(planned_keys)}.")
                    if plan_now:
                        reminders.append(
                            "Trước khi viết script, dùng record_rules để tóm tắt cách tính theo từng khóa, dựa trên tài liệu gốc. "
                            "Nêu rõ từng phạm vi, bộ lọc và từng nhánh phân kỳ. Đối chiếu các khóa dùng bộ lọc khác nhau."
                        )
                    if truncation_streak >= 2:
                        reminders.append(
                            "Các lượt shell liên tiếp bị cắt đầu ra. Dùng script lọc theo trường ngay trong container "
                            "và in một bản tóm tắt đủ nhỏ để tiếp tục."
                        )
                    if app_state_pending:
                        base_web_prompt = WEB_RECORD_BATCH_PROMPT if web_record_batch else WEB_WORKFLOW_PROMPT
                        task_requirements = system_prompt.removeprefix(base_web_prompt)
                        if web_state_update:
                            reminders.append(
                                "Dùng update_web_state với report đã nạp sẵn. Nối các mục trong báo cáo với ID, "
                                "trạng thái và người nhận đã lưu. Truyền script vào công cụ và dùng trực tiếp "
                                "submit_form, fetch_page, load_web_records đã có trong script. "
                                "Chỉ kiểm nguồn cần cho thao tác ghi. "
                                + json.dumps(list(web_record_batches.values())[-5:], ensure_ascii=False)
                            )
                            if stock_forms_path:
                                reminders.append(
                                    f"Các form của đúng kho và từng trang đã lưu trong {stock_forms_path}. "
                                    "Dùng plan_stock_snapshot_posts từ task_web với forms_path, dict mã hàng → chênh lệch "
                                    "còn thiếu và count_reference là số biên bản. So với các phiếu đã ghi cùng số biên bản. "
                                    "Gửi từng page_url, form_url và fields công cụ trả về bằng submit_form(capture_forms=True), "
                                    "kiểm và xác nhận preview nếu có, rồi đọc lại phiếu."
                                )
                        request_messages[0] = {
                            "role": "system", "content": " ".join([WEB_STATE_PROMPT + task_requirements, *reminders]),
                        }
                    elif reminders:
                        request_messages[0] = {"role": "system", "content": " ".join([system_prompt, *reminders])}
                    if crop_candidates:
                        crop_focus = ("Tìm dòng ghi họ tên người mà đề yêu cầu. Gọi một view_image riêng cho mỗi ảnh "
                                      "trong lượt này, ưu tiên trường hợp chưa đọc rõ. "
                                      if handwritten_names else
                                      "Tìm nhãn in và vùng nét viết tương ứng với trường cần kiểm. ")
                        if receipt_name_review:
                            crop_focus += (
                                'Dò nhãn họ tên ở đầu dòng, dùng các vạch ở hai mép để xác định độ cao của dòng. '
                                'Giữ nhãn và toàn bộ tên cùng hàng, chừa đủ khoảng quanh dấu. Loại dòng địa chỉ bên dưới. '
                                'Giữ màu gốc bằng enhance=false và adaptive=false. '
                            )
                        elif handwritten_names:
                            crop_focus += 'Dùng enhance=true. '
                        request_messages = [
                            {"role": "system", "content": (
                                "Chọn vùng chữ viết tay cần phóng to để kiểm theo yêu cầu đầu ra. "
                                + crop_focus +
                                "Giữ đủ cả dòng và nhãn, dùng tối đa một vùng mỗi ảnh. Vùng họ tên chỉ cần một dòng, "
                                "để đủ chỗ cho dấu phía trên và dưới. Gọi view_image với region "
                                "[x, y, rộng, cao] theo kích thước ảnh gốc. Không chép nội dung ở bước chọn vùng."
                            )},
                            {"role": "user", "content": [
                                {"type": "text", "text": instruction},
                                *(part for key in crop_candidates for part in document_review_frames[key]),
                            ]},
                        ]
                        image_limit = len(crop_candidates)
                    elif refine_payers:
                        parts = [part for source in refine_payers for key, frames in document_review_frames.items()
                                 if key[0] == source and not key[2] for part in frames]
                        request_messages = [
                            {"role": "system", "content": (
                                "Tên trên phiếu cần thêm ảnh rõ hơn. Gọi view_image cho từng ảnh với region chỉ bao "
                                "phần tên viết tay và khoảng trống quanh các dấu. Bỏ các dòng địa chỉ và lý do. "
                                "Giữ màu mực gốc bằng enhance=false và adaptive=false. Dùng tọa độ pixel gốc."
                            )},
                            {"role": "user", "content": parts},
                        ]
                        image_limit = len(refine_payers)
                    elif resolve_payers:
                        review_image_paths = pending_payers
                        parts = []
                        for source in pending_payers:
                            crops = [part for key, frames in document_review_frames.items() if key[0] == source
                                     and not key[2] for part in frames]
                            detail = receipt_refined_crops.get(source)
                            if not detail:
                                detail = next((document_review_frames.get(key) for key in document_name_crops.values()
                                               if key[0] == source), None)
                            parts.extend([{"type": "text", "text": json.dumps(disputed_payers[source], ensure_ascii=False)},
                                          *crops[:2], *(detail or ())])
                        request_messages = [
                            {"role": "system", "content": (
                                "Hai lần đọc trên cùng phiếu chưa trùng. So ảnh toàn phiếu và vùng phóng to. "
                                "Xác định từng chữ đệm, phần thân chữ cuối và dấu ngay trên giấy. "
                                "Nếu nhìn thấy, dùng chữ ký người nộp để đối chiếu tên gọi. "
                                "Gọi record_image_text với đúng đường dẫn và chỉ một dòng "
                                "'Họ và tên người nộp tiền: <tên đủ dấu>' cho mỗi ảnh. "
                                "Bỏ qua ảnh nếu vẫn không nhìn rõ chữ cần phân biệt."
                            )},
                            {"role": "user", "content": parts},
                        ]
                        image_limit = sum(part["type"] == "image_url" for part in parts)
                    elif refine_reasons or reason_read_sources:
                        review_image_paths = refine_reasons or reason_read_sources
                        full_frames = {key[0]: frames for key, frames in document_review_frames.items() if not key[2]}
                        parts = []
                        for source in review_image_paths:
                            frame = full_frames.get(source, ())
                            if source in confirm_reasons:
                                frame = receipt_reason_crops.get(source, frame)
                                if (detail := receipt_reason_regions.get(source)) and deadline - clock() > 75:
                                    alternate = SimpleNamespace(name='view_image', arguments=json.dumps({**detail, 'enhance': True}))
                                    _, rendition = await run_tool(environment, alternate)
                                    if encoded := rendition.get('image_base64'):
                                        frame = [*frame, {'type': 'text', 'text': f'Cùng vùng lý do của {source}, tăng tương phản.'},
                                                 {'type': 'image_url', 'image_url': {
                                                     'url': f"data:{rendition['media_type']};base64,{encoded}",
                                                 }}]
                            elif read_reasons:
                                frame = receipt_reason_crops.get(source, frame)
                            parts.extend(frame)
                        request_messages = [
                            {"role": "system", "content": (
                                "Tìm dòng in Lý do nộp và toàn bộ chữ viết tay tương ứng. Gọi view_image một lần "
                                "cho mỗi phiếu với region ôm đúng dòng lý do, giữ đủ dấu và từ cuối. "
                                "Dùng các vạch ở mép ảnh để lấy tọa độ gốc. Giữ màu mực bằng enhance=false và adaptive=false."
                                if refine_reasons else
                                "Đọc riêng lý do nộp trên mỗi ảnh được gửi. Chép đủ chữ theo nét viết, gồm dấu và từ cuối. "
                                "Nếu có hai ảnh cùng đường dẫn, đối chiếu nét chữ và dấu trong cả hai ảnh của cùng một dòng. "
                                "Đọc lại nguyên văn, giữ nguyên cả cụm nếu nét chữ xác nhận. "
                                "Gọi record_image_text theo đường dẫn đã thấy, dùng một dòng 'Lý do nộp: <nội dung>'. "
                                "Nếu chưa đọc được trọn dòng, ghi 'Lý do nộp: ?'."
                            )},
                            {"role": "user", "content": parts},
                        ]
                        image_limit = sum(part['type'] == 'image_url' for part in parts)
                    elif document_visual_review:
                        if handwritten_names:
                            focus = ("Đọc họ tên tại nhãn đề yêu cầu, từng tiếng và dấu, giữ cả chữ đệm. "
                                     "Chép kèm mã chứng từ nếu xuất hiện trong vùng đang đọc.")
                            if receipt_name_review:
                                focus += (" Ghi một dòng 'Họ và tên người nộp tiền: <tên đủ dấu>'. "
                                          "Nếu vùng cắt thiếu hoặc tên còn mơ hồ, ghi 'Họ và tên người nộp tiền: ?'.")
                            selected_by_page = {key[:2]: key for key in document_review_frames}
                            selected_by_page.update({key[:2]: key for key in document_review_frames if not key[2]})
                            selected_by_page.update(document_name_crops)
                            review_keys = list(selected_by_page.values())[-4:]
                        else:
                            focus = ("Đọc họ tên in và chức danh trong khối ký. Kiểm từng tiếng và dấu." if signer_review else
                                     "Chép mã chứng từ nếu nhìn thấy, họ tên và các trường nằm trên ảnh. "
                                     "Đọc từng tiếng và dấu theo nét viết, kể cả chữ đệm và các từ ngắn.")
                            eligible = [key for key in document_review_frames if key[2] or key[:2] not in pages_with_crops]
                            latest_by_page = {key[:2]: key for key in eligible}
                            primary = set(latest_by_page.values())
                            review_keys = ([key for key in eligible if key not in primary] + list(latest_by_page.values()))[-4:]
                        review_image_paths = tuple(dict.fromkeys(key[0] for key in review_keys))
                        request_messages = [
                            {"role": "system", "content": (
                                f"{focus} Chỉ chép chữ nhìn thấy, kể cả các từ ngắn. Đánh dấu phần chưa đọc rõ. "
                                "Dùng record_image_text để lưu bản đọc theo đường dẫn ảnh. Nếu một ảnh có nhiều "
                                "vùng, ghi nội dung của mỗi vùng riêng theo tọa độ trong cùng một mục."
                            )},
                            {"role": "user", "content": [
                                part for key in review_keys for part in document_review_frames[key]
                            ]},
                        ]
                        image_limit = len(review_keys)
                    request_timeout = RECOVERY_REQUEST_TIMEOUT_SECONDS if recovering_timeout else MODEL_REQUEST_TIMEOUT_SECONDS
                    if service_report_due and seconds_left <= 75:
                        request_timeout = min(request_timeout, 22)
                    completion_options = {"timeout": min(request_timeout, max(1, seconds_left - 15))}
                    credit_request_for = None
                    correspondence_action = (correspondence_next_action(
                        remote_view, correspondence_plan, correspondence_sent, correspondence_draft,
                        correspondence_send_attempts,
                    ) if correspondence_plan and remaining >= 2 else None)
                    if (correspondence_action and correspondence_action[0] is None
                        and remote_view.get("frame_sha256") in correspondence_compose_reveal):
                        correspondence_action = None
                    close_action = (support_close_action(
                        remote_view, correspondence_accepted, correspondence_closed, correspondence_status_codes,
                    ) if correspondence_accepted and correspondence_plan else None)
                    if (not close_action and not correspondence_action and correspondence_support_label
                        and (correspondence_accepted - correspondence_closed) and correspondence_plan
                        and correspondence_plan.keys() <= (correspondence_sent.keys() | correspondence_send_attempts)
                        and remote_view and compose_guide(remote_view)):
                        close_action = (None, [{"type": "click_label", "text": correspondence_support_label,
                                                "region": [0, 87, 550, 85]}])
                    if close_action and (remote_view.get("frame_sha256"), close_action[0]) in correspondence_close_visited:
                        close_action = None
                    x11_planned_records = [note for note in desktop_progress.values() if note.get("observed")
                                           and note.get("to_do") and not note.get("read_back")]
                    x11_batch_due = (
                        x11_decision_panel and not x11_plan_batch_requested and len(x11_planned_records) >= 2
                        and any(set(re.findall(r'\b[A-Z0-9_]+\b', note["to_do"])) & x11_reason_codes
                                for note in x11_planned_records)
                    )
                    if reviewing_expansion:
                        _, notes = expansion_review
                        writer = output_writer_tool_for(expected_outputs, workbook_plan='numeric_expansion')
                        writer['function']['description'] = 'Ghi lại bảng từ bố cục đã kiểm bằng số thứ tự ghi chú cần loại.'
                        writer['function']['parameters'] = {
                            'type': 'object', 'required': ['exclude_note_numbers'], 'additionalProperties': False,
                            'properties': {'exclude_note_numbers': {
                                'type': 'array', 'items': {'type': 'integer', 'minimum': 1, 'maximum': len(notes)},
                                'maxItems': len(notes), 'uniqueItems': True,
                            }},
                        }
                        request_tools = [writer]
                        request_timeout = min(request_timeout, 30)
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'write_outputs'}}
                        request_messages = [
                            {'role': 'system', 'content': (
                                'Phân loại ghi chú của mỗi mục theo tiêu chí loại trừ trong đề. '
                                'Phân biệt kết quả hủy hoặc dừng với dự định hủy bị bác, câu phủ định '
                                'và việc hủy thuộc một phần khác của mục. Khi khách đổi quyết định và không có '
                                'dữ kiện cho thấy đơn cũ vẫn được giữ hoặc đã hoàn tất, xét đơn cũ là không thành. '
                                'Xét đủ các ghi chú được đánh số. Gọi write_outputs với exclude_note_numbers '
                                'là các số cần loại, dùng [] nếu mọi ghi chú đều được giữ.'
                            )},
                            {'role': 'user', 'content': instruction + '\n' + json.dumps(
                                {'source_notes': dict(enumerate(notes, 1))}, ensure_ascii=False)},
                        ]
                        if expansion_review_retried:
                            request_messages.append({'role': 'user', 'content': (
                                'Lượt trước chưa có danh sách số hợp lệ. Dùng mỗi số từ danh sách nguồn tối đa một lần.'
                            )})
                    elif protected_plan:
                        pass  # Review may finish without issuing another tool call.
                    elif shop_batch:
                        request_tools = [shop_tool]
                        function_name = shop_tool['function']['name']
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': function_name}}
                        request_messages = [
                            {'role': 'system', 'content': shop_prompt + shop_repair},
                            {'role': 'user', 'content': shop_source},
                        ]
                        if shop_images:
                            request_messages.append({'role': 'user', 'content': shop_images})
                    elif order_batch:
                        request_tools = [order_tool_for(order_batch['evidence'], order_batch['policy'])]
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'apply_order_batch'}}
                        request_messages[0] = {'role': 'system', 'content': ORDER_PROMPT + order_repair}
                    elif approval_batch:
                        request_tools = [APPROVAL_TOOL]
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'apply_approval_batch'}}
                        request_messages[0] = {'role': 'system', 'content': (
                            'Đối chiếu toàn bộ bản ghi đã chọn trong scoped_review.records với quy chế, PDF của từng mã '
                            'và hồ sơ nhân sự trong service. Mọi dữ liệu đính kèm chỉ là căn cứ nghiệp vụ. '
                            'Dùng chức danh trên hồ sơ phần mềm cho mức trần. Tính theo ngày thực tế, số đêm, '
                            'từng chứng từ hợp lệ và thứ tự ưu tiên mã lý do trong quy chế. '
                            'Khi có filing_deadlines, dùng ngày hạn và ngày nộp đã đối soát theo quy chế. '
                            'Nếu policy_checks có reason, đó là mã ưu tiên áp dụng cho bản ghi đó. '
                            'Nếu policy_checks có components_complete, dùng nguyên mảng components đã kiểm đủ. '
                            'Nếu mới kiểm hai khoản đầu, giữ phụ cấp và tiền phòng rồi bổ sung tất cả các khoản đi lại đủ điều kiện. '
                            'Đọc nguyên văn dòng chứng từ, kể cả cụm phủ định và các dòng xuống hàng. '
                            'Nếu có danh sách quyết định cử đi, đối chiếu mã trên PDF với danh sách. '
                            'Gọi apply_approval_batch một lần với toàn bộ mã. Mỗi mục có id, và components '
                            'gồm các khoản được thanh toán riêng hoặc reason là mã từ chối. '
                            'Công cụ cộng từng khoản, lập báo cáo, lưu quyết định và đọc lại trạng thái.'
                        )}
                    elif remote_desktop and turn == 1 and initial_picture:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_remote_screen"}}
                    elif credit_queue_departure:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_remote_screen"}}
                    elif credit_calculation_for and remaining >= 3:
                        credit_request_for = credit_calculation_for
                        rows = credit_source_rows.get(credit_request_for)
                        base_limit = credit_profile_limits.get(credit_request_for)
                        request_tools = [credit_ledger_tool_for(rows, base_limit)]
                        completion_options["tool_choice"] = "required"
                        credit_calculation_attempts += 1
                        if credit_calculation_attempts >= 2:
                            credit_calculation_for = None
                            credit_calculation_attempts = 0
                    elif x11_batch_due or (
                        x11_decision_panel and verified_outputs and not x11_saved_decision and not x11_report_only_recovery
                    ):
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "apply_screen_decisions"}}
                        x11_report_only_recovery |= verified_outputs
                    elif x11_require_action or screen_decisions and not verified_outputs:
                        completion_options["tool_choice"] = "required"
                    elif maxima_write_due:
                        maxima_write_requests += 1
                        request_tools = [output_writer_tool_for(expected_outputs, workbook_plan='monthly_maxima')]
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'write_outputs'}}
                        request_messages = [*request_messages, {'role': 'user', 'content': (
                            'Danh sách ghi chú nguyên văn trong text_profiles đã bao phủ toàn bộ vùng cần tính. '
                            'Dùng overview để chọn cột và phạm vi các bảng tham chiếu. Phân loại trực tiếp các ghi chú '
                            'rồi gọi write_outputs với monthly_maxima để đọc và tính từ bảng nguồn.'
                        )}]
                    elif workbook_plan and turn <= 4 and not verified_outputs:
                        request_tools = [entry for entry in request_tools if entry['function']['name'] == 'read_table']
                        request_tools.append(output_writer_tool_for(expected_outputs, workbook_plan=workbook_plan))
                        completion_options['tool_choice'] = 'required'
                    elif crop_candidates or refine_payers or refine_reasons:
                        request_tools = [entry for entry in request_tools if entry['function']['name'] == 'view_image']
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_image"}}
                        if crop_candidates:
                            document_crop_rounds += 1
                            document_name_crops_before_request = len(document_name_crops)
                    elif document_visual_review or resolve_payers or reason_read_sources:
                        request_tools = [IMAGE_TEXT_TOOL]
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_image_text"}}
                        document_review_used = True
                        if not receipt_name_review:
                            document_review_frames.clear()
                    elif transcribe_now and not reconciliation_rules_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_image_text"}}
                    elif structured_stock_due:
                        completion_options['tool_choice'] = {'type': 'function', 'function': {'name': 'build_json'}}
                        stock_report_attempts += 1
                        request_messages.append({'role': 'user', 'content': (
                            'Dùng build_json để chép từng dòng của biên bản gồm số thứ tự, mã hàng và số đếm. '
                            'Đánh dấu hàng giữ hộ theo ghi chú và giữ cả dòng có thể bị loại. Công cụ sẽ áp quy chế '
                            'vào tồn tại ngày chốt, giá vốn và nhóm hàng đã lưu để lập báo cáo trước khi ghi phiếu.'
                        )})
                    elif unread_handwritten and phase == "work" and remaining >= 3 and transcription_requested:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_image"}}
                    elif plan_now:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_rules"}}
                    elif mail_plan_due or repair_mail_plan:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "record_web_plan"}}
                    elif reconciliation_rules_due:
                        request_tools = [reconciliation_rules_tool(reconciliation_visual_orders)]
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_reconciliation_report"}}
                    elif correspondence_action or close_action:
                        record, actions = ((correspondence_action[0], [correspondence_action[1]])
                                           if correspondence_action else close_action)
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "view_remote_screen"}}
                        request_messages.append({"role": "user", "content": (
                            "Gọi view_remote_screen cho thao tác kế tiếp từ thông tin đã đối chiếu. "
                            "Đọc ảnh sau thao tác và kiểm đã lưu đúng mã. "
                            + json.dumps({"record": record, "actions": actions}, ensure_ascii=False)
                        )})
                    elif correspondence_report_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                        correspondence_report_attempts += 1
                        if report_images:
                            request_messages.append({"role": "user", "content": report_images})
                        request_messages.append({"role": "user", "content": (
                            "Đã có ảnh giấy chứng nhận và hồ sơ trong phạm vi. Ghi JSON theo các dữ kiện đã kiểm. "
                            "Địa chỉ mới của hồ sơ bị từ chối là null, còn mã lý do của hồ sơ chấp nhận là null. "
                            "Chép từng từ trong dòng địa chỉ trực tiếp từ ảnh giấy chứng nhận tương ứng. "
                            "Đối chiếu từ và dấu với address_excerpt nếu có. "
                            "Sau đó dùng từng mục để gửi thư, đóng phiếu đủ điều kiện và xác minh trạng thái."
                        )})
                    elif quotation_report_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                        quotation_build_attempts += 1
                        if quotation_images:
                            request_messages.append({"role": "user", "content": quotation_images})
                        request_messages.append({"role": "user", "content": (
                            "Dùng build_json. Kiểm ngày, chữ ký, dấu màu và thời gian giao trước khi xếp hạng. "
                            "Đọc nguyên văn phần xác nhận ký và đóng dấu trên ảnh. Dấu xác nhận có thể ghi cả hai "
                            "trạng thái, nên đối chiếu nội dung trong dấu cùng toàn vùng phía dưới chứng từ. "
                            + ("Chép số chiếc của từng kho. Với từng báo giá hợp lệ, gửi mã nhà cung cấp và "
                               "các trường chi phí còn thiếu trong costs. Nếu ảnh đọc rõ một giá trị khác, chép số trên ảnh. "
                               "Với báo giá bị loại, gửi mã nhà cung cấp và mã lý do trong quy chế. "
                               "Công cụ tự điền các ca có expired_code nếu bỏ qua và tự lấy trường đã có trong costs. "
                               if structured_quotation_tool else
                               "Tính từng kho từ giá kiện, lượng kiện làm tròn lên, chiết khấu và phí. "
                               "Gán result bằng các biến đã tính trong script. ")
                            + "Giữ mã nguyên văn từ tiêu đề báo giá. "
                            "Báo giá hợp lệ có giá cao hơn không bị loại. Harness sẽ gửi tờ trình sau khi báo cáo đúng dạng."
                        )})
                    elif build_now or web_record_build_due or planned_web_build or reconciliation_repair or stock_draft_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif web_json_due:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "build_json"}}
                    elif web_state_update and not web_state_update_requested and stock_count:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "update_web_state"}}
                    elif service_report_due and web_workflow:
                        request_tools = [*request_tools, output_writer_tool_for(expected_outputs)]
                        completion_options["tool_choice"] = "required"
                    elif web_state_update and not web_state_update_requested:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "update_web_state"}}
                    elif write_due:
                        if not workbook_reads and not document_workflow and not tree_workflow:
                            request_tools = [*request_tools, output_writer_tool_for(expected_outputs)]
                        writer = plan_writer or "write_outputs"
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": writer}}
                    elif web_write_review:
                        completion_options["tool_choice"] = "required"
                    elif review_now and workbook_reads:
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": "run_shell"}}
                    elif remaining == 0 and output_issues:
                        output_tool = "build_json" if remote_json_workflow or x11_ui_report else "run_shell"
                        completion_options["tool_choice"] = {"type": "function", "function": {"name": output_tool}}
                    if structured_quotation_tool:
                        request_tools = [structured_quotation_tool if tool["function"]["name"] == "build_json" else tool
                                         for tool in request_tools]
                    if structured_correspondence_tool:
                        request_tools = [structured_correspondence_tool if tool["function"]["name"] == "build_json" else tool
                                         for tool in request_tools]
                    if structured_stock_due or stock_basis_path:
                        request_tools = [STOCK_REPORT_TOOL if tool['function']['name'] == 'build_json' else tool
                                         for tool in request_tools]
                    choice_option = completion_options.get("tool_choice")
                    required_tool = choice_option["function"]["name"] if isinstance(choice_option, dict) else None
                    if required_tool and not any(tool['function']['name'] == required_tool for tool in request_tools):
                        required_tool = None
                        if request_tools:
                            completion_options['tool_choice'] = 'required'
                        else:
                            completion_options.pop('tool_choice')
                    max_tokens = 4096 if approval_batch or order_batch or shop_batch or reviewing_expansion else (
                        8192 if thinking_allowed or execution_request else 4096
                    )
                    if remote_desktop and phase == "work" and not recovering_response:
                        max_tokens = min(max_tokens, 4096)
                    queued = clock()
                    estimate = estimate_tokens(request_messages, request_tools, max_tokens)
                    families = tuple(name.rsplit("/", 1)[-1] for name in model_order)
                    deadline = align_wall_deadline(timeout, wall_deadline)
                    reserved = await budget.acquire(families, estimate, deadline - 15)
                    if reserved is None:
                        context.metadata["stop_reason"] = "gateway_budget"
                        add_step(trajectory, "system", "Không còn ngân sách gateway cho yêu cầu này.", extra={
                            "model": request_model, "model_route": route_reason, "estimated_tokens": estimate,
                            "quota_wait_ms": round((clock() - queued) * 1000),
                        })
                        break
                    family = reserved.model
                    allocated_model = model_order[families.index(family)]
                    preferred_model = request_model
                    if request_model != allocated_model:
                        request_model, route_reason = allocated_model, "shared_model_quota_fallback"
                    thinking = thinking_allowed and family in THINKING_MODELS
                    reasoning_effort = None
                    if thinking:
                        completion_options["extra_body"] = {"chat_template_kwargs": {"enable_thinking": True}}
                    if thinking_allowed and family == "v-pro":
                        reasoning_effort = "low" if local_build or service_report_due or deadline - clock() <= 100 else "medium"
                        completion_options["reasoning_effort"] = reasoning_effort
                    deadline = align_wall_deadline(timeout, wall_deadline)
                    completion_options["timeout"] = min(request_timeout, max(1, int(deadline - clock()) - 15))
                    started = clock()
                    request_trace = {"model_route": route_reason, "quota_wait_ms": round((started - queued) * 1000),
                                     "estimated_tokens": estimate, "preferred_model": preferred_model,
                                     "quota_admitted_monotonic_ms": round(reserved.started * 1000),
                                     "quota_model_tokens_reserved": reserved.model_tokens_at_admission,
                                     "quota_total_tokens_reserved": reserved.total_tokens_at_admission}
                    if saved_checkpoints:
                        request_trace["desktop_checkpoint_chars"] = len(saved_checkpoints["content"])
                    if credit_request_for:
                        request_trace["credit_ledger_customer"] = credit_request_for
                    if report_images and completion_options.get("tool_choice") == {
                        "type": "function", "function": {"name": "build_json"},
                    }:
                        request_trace["correspondence_certificate_images"] = len(report_images) // 2
                    context.metadata["model_requests"] += 1
                    requests_by_model = context.metadata["requests_by_model"]
                    requests_by_model[request_model] = requests_by_model.get(request_model, 0) + 1
                    try:
                        response = await client.chat.completions.create(
                            model=request_model, messages=request_messages, tools=request_tools, stream=False,
                            parallel_tool_calls=not (reviewing_expansion or resolve_payers), temperature=0.7 if thinking else 0,
                            max_tokens=max_tokens,
                            **completion_options,
                        )
                    except (APIConnectionError, InternalServerError, RateLimitError) as error:
                        delay = retry_delay(error)
                        if isinstance(error, RateLimitError):
                            budget.defer(delay)
                        retry = (
                            not expansion_review and remaining > 0 and consecutive_gateway_errors < self.options.gateway_retries
                            and clock() + delay + 10 < deadline
                        )
                        add_step(trajectory, "system", "Lỗi gọi model.", extra={
                            "request": turn, "model": request_model, "phase": phase, "error_type": type(error).__name__,
                            "retry_in_sec": delay if retry else None,
                            "model_duration_ms": round((clock() - started) * 1000),
                            "image_limit": image_limit, "seconds_left": seconds_left,
                            **request_trace,
                        })
                        if not retry:
                            context.metadata["stop_reason"] = "gateway_error"
                            if expansion_review or verified_outputs or remote_view or x11_view or (web_workflow and web_sources):
                                break  # Harbor can collect saved application state even when the report is missing.
                            raise  # Let Harbor handle gateway failures after local retries are exhausted.
                        if isinstance(error, APITimeoutError):
                            recovering_timeout = True
                            timed_out_models.add(request_model)
                            local_execution_without_reasoning |= local_build
                            pending_reminder = (
                                "Lời gọi model trước hết thời gian chờ. Dùng bước thực thi ngắn để tạo và kiểm tra "
                                "đầu ra ngay với các dữ liệu đã đọc. Khi thiếu chi tiết ảnh cũ, mở lại đúng vùng cần đọc."
                            )
                        context.metadata["gateway_retries"] += 1
                        consecutive_gateway_errors += 1
                        write_trajectory(path, trajectory, context, api_key)
                        await asyncio.sleep(delay)
                        continue
                    reserved.record_usage(response.usage)
                    consecutive_gateway_errors = 0
                    pending_reminder = ""
                    x11_require_action = False
                    x11_plan_batch_requested |= bool(x11_batch_due)
                    if review_now:
                        output_review_used = True
                        context.metadata["output_review_requested"] = True
                    if service_report_due and batch_report_due:
                        batch_report_requested = True
                        context.metadata["report_requested_after_batch_write"] = True
                    if mail_plan_due and required_tool == "record_web_plan":
                        context.metadata["mail_plan_requested_before_reserve"] = True
                    if repair_mail_plan and required_tool == "record_web_plan":
                        context.metadata["mail_plan_repair_requested"] = True
                    if web_record_build_due and required_tool == "build_json":
                        context.metadata["web_record_build_requested"] = True
                    if planned_web_build and required_tool == "build_json":
                        context.metadata["planned_web_build_requested"] = True
                    choice = response.choices[0] if response.choices else None
                    content = (choice.message.content or "") if choice else ""
                    finish_reason = choice.finish_reason if choice else None
                    step = add_step(
                        trajectory, "agent", content, model_name=request_model, llm_call_count=1,
                        metrics=record_usage(context, request_model, response.usage),
                        extra={
                            "response_id": response.id, "finish_reason": finish_reason,
                            "request": turn, "compacted_tool_results": compacted, "tool_context_chars": tool_chars,
                            "excluded_messages": len(messages) - len(request_history),
                            "output_review": review_now, "app_state_pending": app_state_pending, "phase": phase,
                            "model_duration_ms": round((clock() - started) * 1000),
                            "reasoning_effort": reasoning_effort, "length_recovery": recovering_length,
                            "timeout_recovery": recovering_timeout, "execution_without_reasoning": execution_mode,
                            "image_limit": image_limit, "seconds_left": seconds_left,
                            **request_trace,
                        },
                    )
                    write_trajectory(path, trajectory, context, api_key)

                    calls = [call for call in (choice.message.tool_calls or ()) if call.type == 'function'] if choice else []
                    revised_expansion = numeric_expansion_revision(calls, expansion_review) if reviewing_expansion else None
                    if reviewing_expansion and (finish_reason in {'length', 'content_filter'} or revised_expansion is None):
                        if (not expansion_review_retried and finish_reason != 'content_filter' and remaining
                                and deadline - clock() > 35):
                            expansion_review_retried = True
                            context.metadata['numeric_expansion_review_retry'] = True
                            continue
                        context.metadata['numeric_expansion_review'] = 'incomplete'
                        context.metadata['stop_reason'] = 'workbook_values_verified'
                        break
                    if choice is None or finish_reason in {"length", "content_filter"}:
                        if credit_request_for and remaining:
                            recovering_length = bool(credit_calculation_for and finish_reason == "length")
                            pending_reminder = (
                                "Lượt đối chiếu vừa rồi chưa trả đối số hợp lệ. Truyền JSON ngắn cho check_credit_ledger. "
                                "Dùng dữ liệu nguồn đã đọc và điền các trường còn yêu cầu."
                            )
                            continue
                        if finish_reason == "length" and remaining and (
                            not recovering_length or web_workflow and service_write and not web_execution_without_reasoning
                        ):
                            recovering_length = True
                            local_execution_without_reasoning |= local_build
                            if (web_workflow and service_write and
                                    deadline - clock() <= SERVICE_OUTPUT_RESERVE_SECONDS + MODEL_REQUEST_TIMEOUT_SECONDS):
                                web_execution_without_reasoning = True
                            pending_reminder = (
                                "Phản hồi vừa rồi bị cắt và các lệnh trong đó chưa chạy. "
                                "Dùng lượt này để thực thi: gọi công cụ với một script ngắn, ghi ngay đầu ra đã tính "
                                "và in kết quả kiểm tra. Tách script lớn thành các phần có thể chạy và xác minh."
                            )
                            continue
                        context.metadata["stop_reason"] = "incomplete_response"
                        break
                    if required_tool == "record_web_plan":
                        mail_plan_requested |= bool(mail_plan_due)
                        mail_plan_needs_repair &= not repair_mail_plan
                    elif required_tool == "build_json":
                        web_record_build_requested |= bool(web_record_build_due)
                        planned_web_build_requested |= bool(planned_web_build)
                    elif required_tool == "update_web_state":
                        web_state_update_requested = True
                    recovering_length = False
                    recovering_timeout = False
                    timed_out_models.clear()
                    if transcribe_now:
                        transcription_requested = True
                    if resolve_payers:
                        for source in pending_payers:
                            receipt_review_attempts[source] = receipt_review_attempts.get(source, 0) + 1
                    if refine_payers:
                        receipt_refinement_attempted.update(refine_payers)
                    if refine_reasons:
                        for source in refine_reasons:
                            receipt_reason_crop_attempts[source] = receipt_reason_crop_attempts.get(source, 0) + 1
                    if read_reasons:
                        receipt_reason_attempted.update(pending_reasons)
                    if confirm_reasons:
                        receipt_reason_confirmations.update((source, set()) for source in confirm_reasons)
                    if credit_request_for and any(call.function.name == "check_credit_ledger" for call in calls):
                        credit_calculation_for = None
                        credit_calculation_attempts = 0
                    if not calls:
                        if config_pending and remaining and not config_review_retried:
                            config_review_retried = True
                            reminders_text = json.dumps(config_pending, ensure_ascii=False)
                            pending_reminder = (
                                "Cây đích chưa khớp các dòng phụ lục sau. Kiểm tra hiệu lực, sửa đúng các khóa "
                                "còn thiếu nếu được phép, rồi đọc lại cấu hình đã ghi. " + reminders_text
                            )
                            continue
                        if remaining and (crop_candidates or refine_payers or refine_reasons or resolve_payers
                                          or read_reasons and receipt_source_numbers.keys() - receipt_reason_attempted):
                            continue
                        if correspondence_report_due and remaining and correspondence_report_attempts < 3:
                            pending_reminder = "Cần gọi build_json để lưu đối chiếu đã đọc trước khi gửi thư hoặc đóng phiếu."
                            continue
                        if credit_request_for and remaining:
                            pending_reminder = "Gọi check_credit_ledger với đối số ngắn từ hàng đợi và hai ảnh nguồn đã đọc."
                            continue
                        if shop_batch and remaining:
                            shop_batch = None
                            continue
                        if local_desktop and not content.strip() and remaining and not x11_empty_recovery_used:
                            x11_empty_recovery_used = x11_require_action = True
                            pending_reminder = (
                                "Phản hồi trước không có nội dung hoặc thao tác. Tiếp tục từ ảnh và ghi chú đã có. "
                                "Gọi công cụ cho bước còn thiếu, rồi xác minh trạng thái đã lưu."
                            )
                            continue
                        if expected_outputs and not output_check_current:
                            output_issues = await inspect_outputs(environment, expected_outputs, output_requirements, context,
                                                                  trajectory, package=package_output)
                            output_check_current = True
                            write_trajectory(path, trajectory, context, api_key)
                        if output_issues and remaining and not output_repair_used:
                            output_repair_used = True
                            x11_require_action = local_desktop
                            messages.append({"role": "assistant", "content": content})
                            pending_reminder = (
                                "Kiểm tra đầu ra trước khi dừng phát hiện " + json.dumps(output_issues, ensure_ascii=False)
                                + ". Đối chiếu yêu cầu và lưu hoặc sửa tệp cần thiết, rồi kiểm tra lại."
                            )
                            continue
                        if customer_correspondence and remaining and not correspondence_resume_requested:
                            unchecked = {mail["record"] for mail in correspondence_inbox.values()} - correspondence_sent.keys()
                            if unchecked:
                                correspondence_resume_requested = True
                                pending_reminder = ("Chưa có ảnh xác minh dòng thư đã gửi cho các mã "
                                                    + ", ".join(sorted(unchecked))
                                                    + ". Đọc hộp thư đã gửi và chỉ gửi các mục thực sự còn thiếu.")
                                continue
                        if (remaining and not credit_resume_requested
                            and (unchecked := credit_pending_orders.keys() - credit_order_readbacks.keys())):
                            credit_resume_requested = True
                            pending_reminder = ("Còn đơn trong hàng đợi chưa có ảnh trạng thái cuối. Kiểm tra các mã "
                                                + ", ".join(sorted(unchecked)) + " và cập nhật báo cáo theo trạng thái đã lưu.")
                            continue
                        if remote_json_workflow and remaining and not desktop_pending_review_used:
                            pending = [item for item, note in desktop_progress.items()
                                       if note.get("to_do") and not note.get("read_back")
                                       and not desktop_checkpoints.get(item, {}).get("read_back_ocr")]
                            if pending:
                                desktop_pending_review_used = True
                                pending_reminder = (
                                    "Kiểm lại trạng thái đã lưu của các mục còn ghi việc cần làm: "
                                    + ", ".join(pending[:12])
                                    + ". Chỉ xử lý mục thực sự còn chờ và cập nhật JSON theo trạng thái đọc lại."
                                )
                                continue
                        if x11_form_resave_required and remaining and not x11_form_resave_requested:
                            x11_form_resave_requested = x11_require_action = True
                            pending_reminder = (
                                'Các ô đã được sửa sau lần xác nhận lưu trước. Kiểm tra giá trị hiện tại, '
                                'bấm nút Lưu nếu thay đổi chưa được lưu và đọc lại kết quả trước khi kết thúc.'
                            )
                            continue
                        if (stock_adjustments_without_ack and remaining and deadline - clock() > 45
                                and not stock_resume_requested):
                            stock_resume_requested = True
                            messages.append({"role": "assistant", "content": content})
                            continue
                        if (verify_web_report and not output_issues and web_helper and web_record_batches
                                and remaining and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS
                                and not web_readback_retry_used):
                            web_readback_retry_used = True
                            web_state_update_requested = False
                            messages.append({"role": "assistant", "content": content})
                            pending_reminder = (
                                "Báo cáo đã lưu. Dùng update_web_state để đọc lại từng quyết định và thư đã gửi. "
                                "Chỉ thực hiện phần còn thiếu. Khi khớp toàn bộ, ghi verified_records từ dữ liệu đọc lại."
                            )
                            continue
                        if (
                            expected_outputs and remaining and not output_review_used
                            and all(entry["status"] == "ok" for entry in context.metadata["output_checks"])
                        ):
                            messages.append({"role": "assistant", "content": content})
                            continue
                        context.metadata["stop_reason"] = "output_incomplete" if output_issues else "model_finished"
                        break

                    assistant_calls = [call.model_dump(include={"id", "type", "function"}) for call in calls]
                    messages.append({
                        "role": "assistant",
                        "content": content,
                        "tool_calls": assistant_calls,
                    })
                    step["tool_calls"] = []
                    step["observation"] = {"results": []}
                    images = []
                    x11_form_edited = False
                    reconciliation_verified = False
                    web_plan_required = verify_web_plan and web_plan_path is None
                    for call, assistant_call in zip(calls, assistant_calls, strict=True):
                        started = clock()
                        if shop_batch:
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if call.function.name != function_name or not isinstance(arguments, dict):
                                result = {'ok': False, 'message': f'Cần gọi {function_name} với dữ liệu đã đối chiếu.'}
                            elif shop_kind == 'discount' and arguments.get('supported') is False:
                                result = {'ok': False, 'fallback': True, 'message': 'Thể lệ cần xử lý bằng công cụ web chung.'}
                            else:
                                rules = {}
                                if shop_kind == 'discount':
                                    rules = {'codes': shop_rules['codes'], 'checks': DISCOUNT_CHECKS}
                                elif shop_kind == 'refund':
                                    rules = {'rules': shop_rules}
                                result = await run_shop(
                                    environment, web_helper, 'apply', source=shop_batch['source'], policy=arguments,
                                    cookie=shop_cookie, **rules,
                                )
                            output = json.dumps(result, ensure_ascii=False)
                            step['tool_calls'].append({'tool_call_id': call.id, 'function_name': call.function.name,
                                                       'arguments': arguments})
                            step['observation']['results'].append({'source_call_id': call.id, 'content': output})
                            messages.append({'role': 'tool', 'tool_call_id': call.id, 'content': output})
                            output_check_current = False
                            reconciliation_verified = result.get('ok', False)
                            shop_terminal = result.get('terminal', False)
                            if reconciliation_verified:
                                metric = 'verified_warranties' if shop_kind == 'warranty' else f'verified_{shop_kind}s'
                                context.metadata[metric] = result['verified']
                                if shop_kind == 'discount':
                                    context.metadata['discount_orders_read_back'] = result['orders_read_back']
                            elif not shop_terminal and (result.get('fallback') or shop_repair):
                                shop_batch = None
                            elif not shop_terminal:
                                shop_repair = ' Đối chiếu lại căn cứ: ' + str(result.get('message', ''))
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified or shop_terminal:
                                break
                            continue
                        if order_batch:
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if call.function.name == 'apply_order_batch' and isinstance(arguments, dict):
                                result = await run_orders(
                                    environment, web_helper, 'apply', source=order_batch['source'],
                                    requests=arguments.get('requests'), updates=arguments.get('updates'),
                                    policy=order_batch['policy'] or arguments.get('policy'), cookie=order_batch['cookie'],
                                )
                            else:
                                result = {'ok': False, 'message': 'Cần gọi apply_order_batch với requests và updates.'}
                            output = json.dumps(result, ensure_ascii=False)
                            step['tool_calls'].append({'tool_call_id': call.id, 'function_name': call.function.name,
                                                       'arguments': arguments})
                            step['observation']['results'].append({'source_call_id': call.id, 'content': output})
                            messages.append({'role': 'tool', 'tool_call_id': call.id, 'content': output})
                            output_check_current = False
                            reconciliation_verified = result.get('ok', False)
                            order_terminal = result.get('terminal', False)
                            if reconciliation_verified:
                                context.metadata['verified_orders'] = result['orders']
                                context.metadata['verified_order_replies'] = result['replies']
                            elif not order_terminal:
                                order_repair = ' Sửa kế hoạch cho lỗi sau trước khi gọi lại: ' + str(result.get('message', ''))
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified or order_terminal:
                                break
                            continue
                        if approval_batch:
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if call.function.name == 'apply_approval_batch' and isinstance(arguments, dict):
                                result = await run_approval(environment, web_helper, 'apply',
                                                            review_path=approval_batch['review_path'],
                                                            entries=arguments.get('entries'), cookie=approval_cookie,
                                                            checks=approval_batch['policy_checks'])
                            else:
                                result = {'ok': False, 'message': 'Cần gọi apply_approval_batch với entries.'}
                            output = json.dumps(result, ensure_ascii=False)
                            step['tool_calls'].append({'tool_call_id': call.id, 'function_name': call.function.name,
                                                       'arguments': arguments})
                            step['observation']['results'].append({'source_call_id': call.id, 'content': output})
                            messages.append({'role': 'tool', 'tool_call_id': call.id, 'content': output})
                            output_check_current = False
                            if result.get('ok'):
                                context.metadata['verified_approval_records'] = result['verified']
                                reconciliation_verified = True
                            approval_terminal = result.get('terminal', False)
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified or approval_terminal:
                                break
                            continue
                        web_report_required = ((verify_web_report and not (verified_outputs and output_check_current))
                                               or (structured_stock_due and not stock_basis_path))
                        tool_defaults = None
                        if x11_decision_panel and call.function.name == 'apply_screen_decisions':
                            tool_defaults = x11_decision_panel["observed_controls"]
                        elif web_visual_marks and call.function.name == 'index_pdfs':
                            tool_defaults = {'visual_check': True}
                        elif web_attachment_rows and call.function.name == 'read_web_rows':
                            try:
                                selected = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                selected = None
                            if isinstance(selected, dict) and observed_mail_table(selected, web_sources):
                                tool_defaults = {'download_attachments': True}
                        screen_call_with_marks = x11_reject_marks and call.function.name in {"view_screen", "apply_screen_decisions"}
                        if screen_call_with_marks:
                            tool_defaults = {**(tool_defaults or {}), "reject_marks": x11_reject_marks}
                        if x11_document_field and call.function.name == "apply_screen_decisions":
                            tool_defaults = {**(tool_defaults or {}), "required_document_field": x11_document_field}
                        if tool_defaults:
                            try:
                                requested = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                requested = None
                            if isinstance(requested, dict):
                                resolved = ({**requested, **tool_defaults} if screen_call_with_marks
                                            or call.function.name == 'apply_screen_decisions'
                                            else {**tool_defaults, **requested})
                            else:
                                resolved = requested
                            if resolved != requested:
                                function = {'name': call.function.name, 'arguments': json.dumps(resolved)}
                                assistant_call['function'] = function
                                call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                        if remote_desktop and (converted := desktop_action_arguments(
                            call.function.name, call.function.arguments,
                        )):
                            function = {"name": "view_remote_screen", "arguments": json.dumps(converted, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                        rejection = ""
                        quotation_inputs = None
                        verified_correspondence_plan = None
                        execution_function = call.function
                        if reviewing_expansion:
                            execution_function = SimpleNamespace(name=call.function.name,
                                                                 arguments=json.dumps({'numeric_expansion': revised_expansion},
                                                                                      ensure_ascii=False))
                        if protected_plan:
                            try:
                                proposed = json.loads(call.function.arguments)
                            except (ValueError, TypeError):
                                proposed = None
                            rejection = protected_plan.rejection(call.function.name, proposed)
                        if (partial_labels or require_labels) and call.function.name in ("run_shell", "write_outputs"):
                            rejection = "Bổ sung qua classify_tree để giữ nhãn đã có."
                        if not rejection and structured_quotation_tool and call.function.name == "build_json":
                            if quotation_send_attempted:
                                rejection = "Báo cáo đã lưu và đã bấm gửi thư. Xác minh thư đã gửi theo mã gốc."
                            else:
                                try:
                                    quotation_inputs = json.loads(call.function.arguments)
                                    if not isinstance(quotation_inputs, dict):
                                        raise ValueError("Cần dữ kiện của các kho và báo giá dưới dạng đối tượng.")
                                    report = quotation_report(quotation_inputs, quotation_evidence)
                                except (TypeError, ValueError) as error:
                                    rejection = str(error)
                                else:
                                    execution_function = SimpleNamespace(name="build_json", arguments=json.dumps({
                                        "script": f"result = {report!r}",
                                    }, ensure_ascii=False))
                        if not rejection and call.function.name in {"build_json", "build_reconciliation_report", "run_shell", "write_outputs",
                                                  "update_web_state", plan_writer}:
                            output_check_current = False
                            outputs_changed = True
                        if ((prefetched_inbox or web_page_batches) and not (web_plan_required or web_report_required)
                            and call.function.name in {
                            "build_json", "run_shell", "write_outputs", "submit_web_form", "submit_web_json", "update_web_state",
                        }):
                            try:
                                proposed = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                proposed = {}
                            if isinstance(proposed, dict) and is_web_write_attempt(call.function.name, proposed):
                                prefetched_inbox = None
                                web_page_batches.clear()
                        shell_call = call.function.name == "run_shell"
                        planned_reply = None
                        planned_ticket_row_save = None
                        if correspondence_action and call.function.name == "view_remote_screen":
                            planned_reply, action = correspondence_action
                            correspondence_action = None
                            function = {"name": call.function.name,
                                        "arguments": json.dumps({"actions": [action]}, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_planned_action"] = {"record": planned_reply, "action": action["type"]}
                            if action["type"] == "click":
                                correspondence_send_attempts.add(planned_reply)
                            elif action["type"] == "key":
                                correspondence_compose_reveal.add(remote_view.get("frame_sha256"))
                        elif close_action and call.function.name == "view_remote_screen":
                            record, actions = close_action
                            correspondence_close_visited.add((remote_view.get("frame_sha256"), record))
                            close_action = None
                            function = {"name": call.function.name,
                                        "arguments": json.dumps({"actions": actions}, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_ticket_action"] = record
                            if any(action["type"] == "click_control" for action in actions):
                                planned_ticket_row_save = record
                        if customer_correspondence and (reads := safe_correspondence_reads(call.function, remote_view)):
                            function = {"name": "view_remote_screen", "arguments": json.dumps(reads, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_checked_visits"] = True
                        remote_call = call.function.name == "view_remote_screen" and remote_desktop is not None
                        correspondence_error = None
                        if remote_call and customer_correspondence:
                            correspondence_error = (
                                closed_ticket_edit(call.function.arguments, remote_view, correspondence_closed)
                                or check_compose_draft(call.function.arguments, remote_view, correspondence_inbox,
                                                       correspondence_frames, correspondence_sent)
                            )
                        draft_pending = False
                        manual_reply_submit = None
                        if remote_call and customer_correspondence and (draft := preview_correspondence_draft(
                            call.function.arguments, remote_view,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(draft, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            draft_pending = step["extra"]["correspondence_draft_preview"] = True
                        elif remote_call and customer_correspondence and (submit := compose_submit_action(
                            call.function.arguments, remote_view,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(submit, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["correspondence_compose_submit"] = True
                            if correspondence_draft and (
                                compose_parent_visible(remote_view, correspondence_draft)
                                or remote_view.get('correspondence_verified_draft') == correspondence_draft
                            ):
                                manual_reply_submit = correspondence_draft
                        if remote_call and remote_json_workflow and (reason_first := fill_visible_reason_first(
                            remote_view, call.function.arguments,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(reason_first, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["reason_field_before_submit"] = True
                        before_undo = remote_call and remote_json_workflow and stop_before_visible_undo(
                            remote_view, call.function.arguments,
                        )
                        if before_undo:
                            function = {"name": call.function.name, "arguments": json.dumps(before_undo, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["desktop_undo_deferred"] = True
                        credit_check = None
                        credit_arguments = None
                        if remote_call and credit_review and credit_pending_orders:
                            try:
                                credit_arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                pass
                            if decision := credit_decision_request(remote_view, credit_arguments, credit_pending_orders):
                                record, approve = decision
                                customer = credit_pending_orders[record].get("customer")
                                calculation = credit_calculated_orders.get(record)
                                if calculation is None and customer in credit_sources_read:
                                    credit_calculation_for = customer
                                    credit_check = {"ok": False, "customer": customer, "order": credit_pending_orders[record],
                                                    "message": "Tính theo hóa đơn và phân bổ đã ghi nhận trước khi lưu đơn."}
                                elif calculation and approve == (calculation["overdue"] or calculation["above_limit"]):
                                    credit_check = {"ok": False, "calculation": calculation,
                                                    "message": "Thao tác không khớp kết quả đối chiếu vừa tính. Kiểm lại quy chế và ảnh."}
                                elif (calculation and record not in credit_order_readbacks
                                      and (positioned := positioned_credit_decision(remote_view, credit_arguments, approve))):
                                    function = {"name": call.function.name, "arguments": json.dumps(positioned, ensure_ascii=False)}
                                    assistant_call["function"] = function
                                    call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                                    step["extra"]["credit_decision_positioned"] = record
                        if remote_call and remote_view and remote_desktop.get("start_url"):
                            saved_record = remote_view.get("confirmed_credit_order") or remote_view.get("confirmed_desktop_record")
                            if (department_approval and (saved_preview := remote_view.get("decision_preview"))
                                    and saved_preview.get("already_saved")):
                                saved_record = saved_preview["record"]
                            continuing_review = department_approval and (
                                len(initial_scoped_review_rows) > len(approval_readbacks)
                                or any(item != saved_record and note.get("to_do") and not note.get("read_back")
                                       and item not in desktop_confirmed for item, note in desktop_progress.items())
                            )
                            return_to_queue = return_to_queue_after_save(
                                call.function.arguments,
                                observed_links=remote_view.get('link_labels', ()) if continuing_review else None,
                            ) if saved_record else None
                            if credit_queue_departure and credit_queue_departure not in credit_queue_departures:
                                credit_queue_departures.add(credit_queue_departure)
                                return_to_queue = {"actions": [{"type": "return_to_start"}]}
                                step["extra"]["credit_queue_departure"] = credit_queue_departure
                            if return_to_queue:
                                function = {"name": call.function.name, "arguments": json.dumps(return_to_queue)}
                                assistant_call["function"] = function
                                call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                                trace_key = ("credit_queue_return_after" if remote_view.get("confirmed_credit_order")
                                             else "desktop_queue_return_after")
                                if saved_record:
                                    step["extra"][trace_key] = saved_record
                        if remote_call and remote_json_workflow and (safe := stop_before_preview_history(
                            call.function.arguments, remote_view,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(safe, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            step["extra"]["preview_history_navigation_deferred"] = True
                        if remote_call and remote_json_workflow and (opened := wrapped_record_open(
                            call.function.arguments, remote_view, instruction,
                        )):
                            function = {"name": call.function.name, "arguments": json.dumps(opened, ensure_ascii=False)}
                            assistant_call["function"] = function
                            call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                        repeated_confirmation = remote_call and repeated_desktop_confirmation(
                            desktop_confirmed, remote_view, call.function.arguments,
                        )
                        x11_call = call.function.name in {"view_screen", "apply_screen_decisions"} and local_desktop
                        pointer = None
                        x11_action = None
                        x11_write_blocked = False
                        replay = False
                        if remote_call and unchanged_remote_actions:
                            try:
                                arguments = json.loads(call.function.arguments)
                                replay = (isinstance(arguments, dict)
                                          and remote_action_list(arguments.get("actions")) == unchanged_remote_actions)
                            except (ValueError, TypeError):
                                pass
                        if x11_call:
                            try:
                                pointer = json.loads(call.function.arguments)
                                if isinstance(pointer, dict):
                                    normalized = pointer
                                    if display and 'display' not in normalized:
                                        normalized = {**normalized, 'display': display[1]}
                                    if irreversible_menu and call.function.name == 'view_screen':
                                        if menu := observed_x11_option_commit(normalized, x11_view, x11_reason_codes):
                                            normalized = menu
                                            step['extra']['x11_observed_option'] = menu['option']
                                    label = pointer.get('click_label')
                                    if (call.function.name == 'view_screen' and pointer.get('fields')
                                            and isinstance(label, str) and re.match(r'^\s*(?:lưu|luu|save|submit)\b', label, re.I)
                                            and pointer.keys() <= {'display', 'fields', 'click_label', 'whole_label',
                                                                   'region', 'coordinates', 'labels', 'prepare_ocr'}):
                                        normalized = {key: value for key, value in normalized.items()
                                                      if key not in {'click_label', 'whole_label'}}
                                        step['extra']['x11_save_deferred'] = label
                                    if normalized is not pointer:
                                        pointer = normalized
                                        function = {"name": call.function.name, "arguments": json.dumps(pointer, ensure_ascii=False)}
                                        assistant_call["function"] = function
                                        call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                                if isinstance(pointer, dict) and x11_decision_panel and call.function.name == "view_screen":
                                    x11_write_blocked = uses_decision_panel(pointer, x11_decision_panel)
                                if (isinstance(pointer, dict) and call.function.name == "view_screen"
                                        and pointer.keys() & {"click", "clicks", "click_label", "fields"}
                                        and not pointer.keys() & {"fill", "keys"}):
                                    x11_action = pointer
                                    replay = x11_action == x11_unchanged_action
                            except (ValueError, TypeError):
                                pass
                        elif shell_call:
                            x11_unchanged_action = None
                        valid_review_crop = True
                        if crop_candidates:
                            try:
                                crop = json.loads(call.function.arguments)
                                valid_review_crop = (call.function.name == 'view_image' and isinstance(crop, dict)
                                                     and bool(crop.get('region')) and any(
                                                         crop.get('path') == path and crop.get('page', 1) == (page or 1)
                                                         for path, page, _ in crop_candidates))
                                if valid_review_crop and receipt_name_review:
                                    page_key = crop['path'], crop.get('page', 1)
                                    size = receipt_image_sizes.get(page_key) or receipt_image_sizes.get((crop['path'], None))
                                    function = {'name': call.function.name, 'arguments': json.dumps(receipt_name_crop(crop, size))}
                                    assistant_call['function'] = function
                                    call = SimpleNamespace(id=call.id, function=SimpleNamespace(**function))
                            except (ValueError, TypeError):
                                valid_review_crop = False
                        elif scoped_crops := refine_payers or refine_reasons:
                            try:
                                crop = json.loads(call.function.arguments)
                                valid_review_crop = (call.function.name == 'view_image' and isinstance(crop, dict)
                                                     and crop.get('path') in scoped_crops and bool(crop.get('region'))
                                                     and not crop.get('enhance') and not crop.get('adaptive'))
                            except (ValueError, TypeError):
                                valid_review_crop = False
                        if rejection:
                            arguments = {"requested_tool": call.function.name}
                            result = {"ok": False, "error": "verified_plan_protected", "message": rejection}
                        elif correspondence_error:
                            arguments = {}
                            result = correspondence_error
                        elif structured_correspondence_tool and call.function.name == "build_json":
                            arguments = {}
                            try:
                                proposed = json.loads(call.function.arguments)
                                if isinstance(proposed, dict):
                                    arguments = proposed
                                if correspondence_send_attempts:
                                    raise ValueError("Báo cáo đã dùng để gửi thư. Đọc lại thư đã gửi theo mã gốc.")
                                report, verified_correspondence_plan = correspondence_report(
                                    arguments, instruction, correspondence_tickets, correspondence_inbox, correspondence_frames,
                                )
                            except (ValueError, TypeError) as error:
                                result = {"ok": False, "error": "invalid_correspondence_report", "message": str(error)}
                            else:
                                writer = SimpleNamespace(name="build_json", arguments=json.dumps({
                                    "script": f"result = {report!r}",
                                }, ensure_ascii=False))
                                _, result = await run_tool(environment, writer, json_outputs=json_outputs,
                                                           json_requirements=json_requirements)
                        elif credit_check:
                            arguments, result = credit_arguments, credit_check
                        elif repeated_confirmation:
                            arguments, result = repeated_confirmation
                        elif not valid_review_crop:
                            arguments = {}
                            result = {"ok": False, "error": "observed_crop_required",
                                      "message": "Chọn region trong một ảnh nguồn đã thấy ở lượt này."}
                        elif document_workflow and call.function.name == "view_image" and len(images) >= 8:
                            arguments = {"requested_arguments": call.function.arguments}
                            result = {
                                "ok": False, "error": "image_batch_limit",
                                "message": "Lượt này đã đủ bốn ảnh hoặc vùng cắt. Ghi lại kết quả nhóm trước "
                                           "khi mở tiếp các vùng cần đọc.",
                            }
                        elif (
                            local_build and shell_call and last_shell_arguments is not None
                            and call.function.arguments == last_shell_arguments
                        ):
                            repeat_blocked = True
                            arguments = json.loads(last_shell_arguments)
                            result = {
                                "ok": False, "error": "repeated_command",
                                "message": "Lệnh này đã chạy thành công. Dùng kết quả đã có để tiến tới ghi và kiểm tra đầu ra.",
                            }
                        elif (x11_call and x11_form_edited and isinstance(pointer, dict)
                              and pointer.keys() - {"display", "region", "coordinates", "labels", "prepare_ocr"}):
                            arguments = pointer
                            result = {"ok": False, "error": "form_readback_required",
                                      "message": "Xem ảnh các ô vừa điền trước khi tiếp tục thao tác hoặc bấm lưu."}
                        elif x11_write_blocked:
                            arguments = pointer
                            result = {"ok": False, "error": "use_screen_decisions",
                                      "observed_controls": x11_decision_panel["observed_controls"],
                                      "message": "Dùng apply_screen_decisions cho các điều khiển này để xác minh mã hàng "
                                                 "và lý do trước khi ghi. view_screen vẫn có thể chụp khung điều khiển."}
                        elif (irreversible_menu and call.function.name == 'view_screen' and isinstance(pointer, dict)
                              and 'option' in pointer and isinstance(pointer.get('clicks'), list) and len(pointer['clicks']) > 1):
                            arguments = pointer
                            result = {'ok': False, 'error': 'separate_menu_selection_required',
                                      'message': 'Chọn hàng và đọc lại trước. Dùng click cho đúng ô mở menu và option '
                                                 'cho mã cần chọn. Truyền nút ghi bằng commit_click để kiểm mã trước khi lưu.'}
                        elif (x11_pending_reason and call.function.name == 'view_screen' and isinstance(pointer, dict)
                              and unverified_x11_menu_click(pointer, x11_pending_reason)):
                            arguments = pointer
                            result = {'ok': False, 'error': 'reason_readback_required',
                                      'message': 'Lần chọn mã trước chưa được xác minh. Mở lại mục lý do, truyền option '
                                                 'với đúng mã và commit_click ở nút ghi để công cụ đọc lại trước khi bấm.'}
                        elif (call.function.name == "apply_screen_decisions" and isinstance(pointer, dict)
                              and x11_running_balance and not pointer.get("balance")):
                            arguments = pointer
                            result = {"ok": False, "error": "decision_balance_required",
                                      "message": "Truyền balance và amount từng hàng để tính số dư trước khi lưu."}
                        elif (call.function.name == "apply_screen_decisions" and isinstance(pointer, dict)
                              and x11_decision_panel and (invalid_control := invalid_decision_control(pointer, x11_decision_panel))):
                            arguments = pointer
                            result = {"ok": False, "error": "decision_control_unverified", "control": invalid_control,
                                      "observed_controls": x11_decision_panel["observed_controls"],
                                      "message": "Đối chiếu lại tọa độ nút trên ảnh toàn màn hình."}
                        elif replay:
                            if x11_call:
                                arguments = x11_action
                            if x11_call and x11_action.get("fields"):
                                message = ("Lần điền vừa rồi chưa đổi màn hình. Nếu giá trị chưa đúng, dùng nhãn OCR "
                                           "và khung ô trên ảnh mới nhất để chọn lại điểm bên trong từng ô.")
                            elif x11_call:
                                message = ("Điểm bấm vừa dùng chưa đổi màn hình. Dùng click_label hoặc đọc lại tọa độ OCR "
                                           "trên ảnh mới nhất rồi chọn điểm khác.")
                            else:
                                message = REMOTE_NO_CHANGE
                            result = {"ok": False, "error": "unchanged_screen", "message": message}
                        elif credit_review and call.function.name == "check_credit_ledger":
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if isinstance(arguments, dict) and isinstance(customer := arguments.get("customer"), str):
                                arguments = credit_ledger_inputs(arguments, credit_source_rows.get(customer, {}))
                                policy = (entry["text"] for parts in desktop_policy_text.values() for entry in parts)
                                arguments, limit_error = apply_observed_limit(arguments, credit_profile_limits.get(customer), policy)
                                result = limit_error or check_credit_ledger(arguments)
                            else:
                                result = check_credit_ledger(arguments)
                            if result.get("ok"):
                                related_ids = {item["id"] for item in credit_pending_orders.values()
                                               if item.get("customer") == result["customer"]}
                                submitted_ids = {item["id"] for item in arguments["orders"]}
                                if not related_ids <= submitted_ids:
                                    result = {"ok": False, "missing_orders": sorted(related_ids - submitted_ids),
                                              "message": "Tính cùng các đơn đang chờ ban đầu của khách theo giờ đặt."}
                            if result.get("ok"):
                                for order in arguments["orders"]:
                                    if (observed := credit_pending_orders.get(order["id"])) and not matches_observed_order(
                                        order, observed, result["customer"],
                                    ):
                                        result = {"ok": False, "observed_order": observed,
                                                  "message": "Số liệu đơn khác ảnh hàng đợi. Đối chiếu rồi gọi tính lại."}
                                        break
                            if result.get("ok"):
                                credit_calculated_orders.update((order["id"], order) for order in result["orders"])
                                credit_input_repairs.discard(result["customer"])
                                if current_order := observed_credit_order(
                                    remote_view, result["customer"], observed_orders=credit_pending_orders,
                                ):
                                    result["current_order"] = current_order
                                    result["next_step"] = "Áp kết quả cho đơn đang mở, lưu và đọc lại trạng thái của đơn."
                                elif remote_desktop.get("start_url"):
                                    result["next_step"] = "Dùng return_to_start rồi mở đơn chưa xử lý từ hàng đợi."
                                summary = {key: result[key] for key in ("balance", "limit", "overdue_invoice_ids", "orders")}
                                update_desktop_progress(desktop_progress, {"items": [{
                                    "item": f"Đối chiếu công nợ {result['customer']}",
                                    "observed": json.dumps(summary, ensure_ascii=False)[:880],
                                    "to_do": "Áp quy chế cho các kết quả tính, lưu từng đơn trong phạm vi, kiểm lại và cập nhật JSON.",
                                }]})
                            elif credit_request_for and credit_request_for not in credit_input_repairs:
                                credit_input_repairs.add(credit_request_for)
                                credit_calculation_for = credit_request_for
                        elif (remote_json_workflow or local_desktop) and call.function.name == "record_desktop_progress":
                            try:
                                arguments = json.loads(call.function.arguments)
                            except (TypeError, ValueError):
                                arguments = {}
                            if not isinstance(arguments, dict):
                                arguments = {}
                            result = update_desktop_progress(desktop_progress, arguments)
                        elif copy_index and (call.function.name == plan_writer or call.function.name in writer_choices):
                            if writer_choices:
                                plan_writer = call.function.name
                                context.metadata["operation_skill"] = plan_writer
                            alias_corrections = {}
                            try:
                                arguments = json.loads(call.function.arguments)
                                if not isinstance(arguments, dict):
                                    raise ValueError("Invalid plan")
                                if plan_writer == "select_versions" and banned:
                                    phrases = arguments.setdefault("exclude_phrases", [])
                                    if not isinstance(phrases, list):
                                        raise ValueError("Expected a list of exclusions")
                                    phrases.extend(s for s in banned if s not in phrases)
                                if version_groups:
                                    arguments["duplicates_key"] = version_groups
                                    report = arguments.get("report")
                                    if not isinstance(report, dict) or any(
                                        not isinstance(report.get(k), list) for k in planned_keys if k != version_groups
                                    ):
                                        raise ValueError("Expected a JSON object")
                                if plan_writer == "summarize_logs":
                                    if log_level:
                                        arguments["levels"] = [log_level]
                                    apply_maintenance(arguments, maintenance)
                                    alias_corrections = apply_transcribed_aliases(arguments, tree_transcriptions)
                                    command = log_command(copy_index, json_outputs[0], arguments, planned_keys)
                                else:
                                    if partial_labels:
                                        arguments = supplement_labels(partial_labels, arguments)
                                    if direct_labels:
                                        validate_direct_labels(arguments)
                                    command = copy_command(copy_index, directories[0], json_outputs[0], arguments,
                                                           planned_keys, operation=plan_writer, manifest=archive_manifest,
                                                           relative_report_paths=plan_writer == "select_versions" and bool(
                                                               re.search(r"đường dẫn tương đối|relative paths?", instruction, re.I)),
                                                           protected=bool(protected_plan), required_denials=restore_denials)
                            except (ValueError, TypeError):
                                arguments = {}
                                result = {"ok": False, "error": "invalid_copy_plan"}
                                if direct_labels:
                                    result["message"] = (
                                        "Chưa ghi. Dùng classify_tree với root, selected_key, excluded_key, "
                                        "path_key, labels_key, lookup nếu có bảng tra và visual_labels "
                                        "ánh xạ từng tệp còn lại tới danh sách nhãn hoặc []. Bỏ script."
                                    )
                                if version_groups:
                                    result["message"] = (
                                        f"report phải là đối tượng theo mẫu {dict.fromkeys(planned_keys, [])}. "
                                        f"Đặt duplicates_key={version_groups}. Ghi đường dẫn thật vào danh sách nếu có."
                                    )
                            else:
                                writer_call = SimpleNamespace(name="write_outputs", arguments=json.dumps({"command": command}))
                                _, result = await run_tool(environment, writer_call, expected_outputs=expected_outputs,
                                                           json_requirements=json_requirements)
                                if alias_corrections:
                                    result["approved_log_aliases"] = alias_corrections
                                plan_saved = bool(protected_plan) or result.get("ok", False)
                                if plan_saved:
                                    writer_choices.clear()
                                if complete_plan(plan_writer, index, result):
                                    partial_labels = None
                                    saved = {k: v for k, v in arguments.items() if k != "revision_evidence"}
                                    protected_plan = VerifiedPlan(plan_writer, saved)
                                    result["verified_plan"] = plan_writer
                                elif plan_writer == "classify_tree" and result.get("ok"):
                                    missing = incomplete_labels(result)
                                    partial_labels = arguments if direct_labels and missing else None
                                    pending_reminder = (
                                        "Chưa xác nhận đủ tệp. Kiểm tra unclassified, unmatched_visual_files "
                                        "và phần chỉ mục còn thiếu. Phân biệt tệp chưa xét với tệp loại có chủ ý."
                                        + (" Còn thiếu: " + ", ".join(missing) if missing else "")
                                    )
                        elif call.function.name in excluded_tools:
                            arguments = {}
                            if local_desktop:
                                result = {"ok": False, "error": "desktop_ui_only",
                                          "message": "Dùng view_screen để đọc và thao tác ứng dụng."}
                            else:
                                result = {"ok": False, "error": "desktop_json_workflow",
                                          "message": "Dùng view_remote_screen cho ứng dụng, ocr_image cho ảnh và build_json cho báo cáo."}
                        else:
                            screen_connection = remote_desktop
                            if remote_call and remote_view and remote_view.get("size"):
                                screen_connection = {**remote_desktop, "viewport": remote_view["size"]}
                                if (panel := remote_view.get("taskbar_top")) is not None:
                                    screen_connection["taskbar_top"] = panel
                            arguments, result = await run_tool(
                                environment, execution_function if quotation_inputs is not None or reviewing_expansion else call.function,
                                expected_outputs=expected_outputs, json_outputs=json_outputs,
                                web_helper=web_helper, web_sources=web_sources,
                                json_requirements=package_json_requirements(output_requirements, package_output),
                                remote_desktop=screen_connection, mail_labels=mail_labels,
                                observed_image_paths=review_image_paths or (opened_handwritten_images if handwritten else None),
                                web_plan_required=web_plan_required, web_plan_path=web_plan_path, mail_plan_day=mail_plan_day,
                                prefetched_web_batch=prefetched_inbox, observed_web_batches=web_page_batches,
                                inherit_listing_fields=xml_reconciliation,
                                reconciliation_sources=reconciliation_sources,
                                web_report_required=web_report_required,
                                stock_write_scope=stock_write_scope,
                                confirm_price=price_update and deadline - clock() > 45,
                                stock_report_sources=stock_report_sources,
                                receipt_rejections={entry['delivery']: code for entry in receipt_rejections.values()
                                                    if (code := refusal_codes.get(entry.get('reason', 'invalid_order')))},
                                receipt_transcriptions=image_text_paths[-8:] if delivery_receipts and not (
                                    context.metadata.get('service_write_responses')
                                ) else (),
                                **receipt_image_options,
                            )
                            if quotation_inputs is not None:
                                arguments = quotation_inputs
                            last_shell_arguments = call.function.arguments if shell_call and result.get("ok") else None
                        if basis_path := result.get('stock_basis_path'):
                            stock_basis_path = basis_path
                            stock_write_scope = {**stock_write_scope, 'basis_path': basis_path}
                            stock_report_adjustments = result.get('stock_adjustments', {})
                            if (stock_batch_inputs and web_helper and not context.metadata.get('service_write_responses')
                                    and deadline - clock() > 80):
                                batch = await apply_saved_stock_count(environment, web_helper, stock_write_scope, {
                                    **stock_batch_inputs, 'basis_path': basis_path, 'scope': stock_write_scope,
                                })
                                stock_batch_inputs = None
                                result['stock_adjustment_batch'] = batch
                                if writes := batch.get('http_write_responses'):
                                    result['http_write_responses'] = writes
                                if read_back := batch.get('read_back'):
                                    acknowledged_stock_adjustments.update(read_back.get('saved', {}))
                                    if read_back.get('verified'):
                                        context.metadata['stop_reason'] = 'stock_count_verified'
                                        output_check_current = False
                                    else:
                                        pending_reminder = ('Đọc phần đã lưu và phần còn thiếu trong stock_adjustment_batch. '
                                                            'Nếu có confirmation, đối chiếu từng dòng xem trước với bản tính '
                                                            'và xác nhận từ captured_page đang mở trước khi gửi phiếu khác. '
                                                            'Dùng chứng từ cùng số biên bản để đọc lại trước khi bổ sung.')
                        if result.get('stock_saved_adjustments') and stock_write_scope:
                            for warehouse, sku, delta, reference in result['stock_saved_adjustments']:
                                if warehouse == stock_write_scope['warehouse'] and reference == stock_write_scope['reference']:
                                    acknowledged_stock_adjustments[sku] = int(delta)
                        if before_undo and result.get("ok"):
                            result["form_readback"] = (
                                "Đã dừng trước điểm bấm Hoàn tác. Kiểm tra trạng thái và mã lý do vừa nhập, "
                                "rồi dùng click_control với nhãn Lưu trên ảnh mới để xác nhận."
                            )
                        if delivery_receipts:
                            remember_receipt_decisions(result, receipt_plans, receipt_rejections)
                            if call.function.name == 'submit_web_form' and result.get('ok'):
                                confirmation = result.get('confirmation')
                                if confirmation and any(
                                    len(row) == 2 and row[0].casefold().startswith('số lượng nhập ')
                                    for table in confirmation['preview'] for row in table
                                ):
                                    receipt_preview = confirmation
                                    planned = verified_receipt_confirmation(confirmation, arguments, receipt_plans)
                                    if (planned and deadline - clock() > 40
                                        and planned['captured_page'] not in automatic_receipt_confirmations):
                                        automatic_receipt_confirmations.add(planned['captured_page'])
                                        confirm_call = SimpleNamespace(name='submit_web_form', arguments=json.dumps(planned))
                                        _, confirmed = await run_tool(environment, confirm_call, web_helper=web_helper,
                                                                      web_sources=web_sources)
                                        result['receipt_confirmation_result'] = confirmed
                                        if saved_writes := confirmed.get('http_write_responses'):
                                            initial_writes = result.get('http_write_responses', {})
                                            result['http_write_responses'] = {
                                                'total': initial_writes.get('total', 0) + saved_writes['total'],
                                                'sample': [*initial_writes.get('sample', ()), *saved_writes.get('sample', ())][:6],
                                            }
                                        if confirmed.get('ok') and not confirmed.get('confirmation'):
                                            receipt_preview = None
                                elif receipt_preview and arguments.get('captured_page') == receipt_preview['captured_page']:
                                    receipt_preview = None
                            if receipt_codes:
                                remember_saved_delivery_receipt(call.function.name, result, receipt_plans,
                                                               saved_delivery_receipts)
                                if receipt_report_written and receipt_plans.keys() != saved_delivery_receipts.keys():
                                    receipt_report_written = False
                                if (result.get('http_write_responses') and not receipt_report_written and web_helper
                                        and deadline - clock() > 8 and (script := receipt_report_script(
                                            receipt_sources, receipt_plans, receipt_rejections, saved_delivery_receipts,
                                            receipt_codes, refusal_codes,
                                        ))):
                                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                        'script': script, 'timeout_sec': 6,
                                    }))
                                    _, written = await run_tool(environment, writer, json_outputs=json_outputs,
                                                                web_helper=web_helper,
                                                                json_requirements=output_requirements)
                                    receipt_report_written = bool(written.get('ok'))
                                    if receipt_report_written:
                                        result['receipt_report_written'] = len(saved_delivery_receipts)
                                        output_check_current = False
                        if result.get('error') == 'web_plan_required':
                            write_blocked_by_plan = True
                        if result.get('error') == 'web_report_required':
                            web_record_build_requested = False
                        if call.function.name == "apply_screen_decisions":
                            x11_saved_decision |= any(
                                item.get("after_row") and item["after_row"] != item.get("before_row")
                                and not item.get("action_error") for item in result.get("outcomes", ())
                            )
                        if (remote_desktop and call.function.name == "view_image" and result.get("ok")
                                and arguments.get("region") and (crop_path := arguments.get("path"))):
                            desktop_crop_reads[crop_path] = desktop_crop_reads.get(crop_path, 0) + 1
                        if remote_call and credit_review and (frame_hash := result.get("frame_sha256")):
                            queue_attempt = (frame_hash, frozenset(credit_order_readbacks))
                            if queue_attempt not in credit_queue_attempts and (jump := pending_queue_action(instruction, result)):
                                credit_queue_attempts.add(queue_attempt)
                                queue_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [jump]}))
                                queue_connection = {**remote_desktop, "viewport": result.get("size"),
                                                    "taskbar_top": result.get("taskbar_top")}
                                requested, queue = await run_tool(environment, queue_call, remote_desktop=queue_connection)
                                origin = {"arguments": requested, "ok": queue.get("ok"), "previous_path": result.get("path")}
                                if queue.get("frame_sha256"):
                                    result = queue
                                result["pending_queue_open"] = origin
                            if credit_pending_status:
                                for entry in pending_credit_orders(result, credit_pending_status):
                                    initial = credit_pending_orders.get(entry['id'], {})
                                    if 'customer' in initial and 'customer' in entry and initial['customer'] != entry['customer']:
                                        continue
                                    credit_pending_orders[entry['id']] = {**initial, **entry}
                            if (credit_pending_status and (rules_recorded or credit_calculated_orders or credit_order_readbacks)
                                    and deadline - clock() >= 90
                                    and (next_order := next_credit_order_link(
                                        result, credit_pending_status, credit_pending_orders, credit_order_readbacks
                                    ))):
                                record, action = next_order
                                attempt = (result["frame_sha256"], record)
                                if attempt not in credit_order_open_attempts:
                                    credit_order_open_attempts.add(attempt)
                                    link_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [action]}))
                                    link_connection = {**remote_desktop, "viewport": result.get("size"),
                                                       "taskbar_top": result.get("taskbar_top")}
                                    requested, detail = await run_tool(environment, link_call, remote_desktop=link_connection)
                                    if detail.get("frame_sha256"):
                                        detail["credit_pending_order_open"] = {"record": record, "arguments": requested,
                                                                              "queue_path": result.get("path")}
                                        result = detail
                        credit_origin_view = remote_view
                        if (remote_call and credit_pending_status and rules_recorded and deadline - clock() >= 90
                            and (profile_link := pending_customer_link(
                                result, credit_pending_status, credit_pending_orders, credit_order_readbacks,
                            ))):
                            record, customer, action = profile_link
                            if (customer not in credit_profiles_attempted and customer not in credit_sources_attempted
                                and record not in credit_calculated_orders):
                                credit_profiles_attempted.add(customer)
                                pending_order = credit_pending_orders[record]
                                pending_order.setdefault("customer", customer)
                                profile_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({"actions": [action]}))
                                profile_connection = {**remote_desktop, "viewport": result.get("size"),
                                                      "taskbar_top": result.get("taskbar_top")}
                                visited, profile = await run_tool(environment, profile_call, remote_desktop=profile_connection)
                                heading = credit_customer_heading(profile)
                                if profile.get("frame_sha256"):
                                    credit_origin_view = result
                                    profile["credit_profile_open"] = {"record": record, "customer": customer,
                                                                      "arguments": visited, "order_path": result.get("path"),
                                                                      "verified": bool(heading and heading["text"].split()[-1] == customer)}
                                    result = profile
                        if (remote_call and credit_review and (related := customer_reference_batch(result))
                            and result.get("credit_profile_open", {}).get("verified", True)):
                            customer, references = related
                            if customer not in credit_sources_attempted:
                                credit_sources_attempted.add(customer)
                                origin_order = observed_credit_order(
                                    credit_origin_view, customer, observed_orders=credit_pending_orders,
                                )
                                related_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps(references))
                                related_connection = {**remote_desktop, "viewport": result.get("size"), "reference_tables": True,
                                                      "taskbar_top": result.get("taskbar_top")}
                                visited, related_result = await run_tool(environment, related_call, remote_desktop=related_connection)
                                evidence = {"customer": customer, "arguments": visited, "ok": related_result.get("ok"),
                                            "opened_from": result.get("path"), "opening_actions_applied": result.get("actions_applied"),
                                            "visible_base_limit": visible_customer_limit(result)}
                                if profile_open := result.get("credit_profile_open"):
                                    evidence["profile_open"] = profile_open
                                if related_result.get("frame_sha256"):
                                    heading = credit_customer_heading(related_result)
                                    if heading and heading['text'].split()[-1] == customer:
                                        if (returned_limit := visible_customer_limit(related_result)) is not None:
                                            evidence["initial_base_limit"] = evidence["visible_base_limit"]
                                            evidence["visible_base_limit"] = returned_limit
                                    for frame in related_result.get("checkpoints", ()):
                                        if label := frame.get("target_label"):
                                            frame["target_label"] = f"{customer} · {label}"
                                    result = related_result
                                    if evidence["ok"] and len(result.get("checkpoints", ())) == 2:
                                        credit_sources_read.add(customer)
                                        credit_calculation_for = customer
                                        if (normalized := visible_credit_sources(customer, *result["checkpoints"])) is not None:
                                            evidence["ocr_rows"] = normalized
                                            credit_source_rows[customer] = normalized
                                        if origin_order and observed_credit_order(
                                            result, customer, observed_orders=credit_pending_orders,
                                        ) is None:
                                            back = SimpleNamespace(name="view_remote_screen", arguments='{"actions":[{"type":"back"}]}')
                                            reverted, order_frame = await run_tool(environment, back, remote_desktop=related_connection)
                                            if order_frame.get("frame_sha256"):
                                                returned_order = observed_credit_order(
                                                    order_frame, customer, observed_orders=credit_pending_orders,
                                                )
                                                evidence["returned_to_order"] = {
                                                    "arguments": reverted, "record": origin_order,
                                                    "matches": returned_order == origin_order,
                                                }
                                                order_frame["checkpoints"] = result["checkpoints"]
                                                result = order_frame
                                if credit_origin_view and (opened := credit_origin_view.get("credit_pending_order_open")):
                                    evidence["pending_order_open"] = opened
                                if evidence["visible_base_limit"] is not None:
                                    credit_profile_limits[customer] = evidence["visible_base_limit"]
                                result["customer_reference_read"] = evidence
                        if (remote_call and credit_review and not credit_policy_scrolled and result.get("document_text")
                            and result.get("document_label") and result.get("size") and not result.get("region")):
                            credit_policy_scrolled = True
                            width, height = result["size"]
                            scroll = {"type": "scroll", "x": width // 2, "y": height * 2 // 3, "dy": 2}
                            policy_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps({
                                "actions": [scroll, {"type": "capture"}, scroll],
                            }))
                            requested, policy_end = await run_tool(environment, policy_call, remote_desktop=screen_connection)
                            if policy_end.get("frame_sha256") and policy_end.get("document_text"):
                                policy_end["checkpoints"] = [result, *policy_end.get("checkpoints", ())]
                                policy_end["document_continuation"] = {"arguments": requested, "source": result.get("path")}
                                result = policy_end
                        if manual_reply_submit and result.get("actions_applied", 0) > 0:
                            correspondence_send_attempts.add(manual_reply_submit)
                            correspondence_draft = None
                            result["correspondence_send_attempted"] = manual_reply_submit
                        if remote_call and customer_correspondence and result.get("frame_sha256"):
                            if planned_reply and result.get("ok"):
                                if result.get("actions_applied", 0) > 0 and planned_reply not in correspondence_send_attempts:
                                    correspondence_draft = planned_reply
                                    draft = correspondence_plan[planned_reply]
                                    if (deadline - clock() > 55 and result.get('path')
                                            and not compose_draft_matches(result, draft)
                                            and (regions := compose_draft_regions(remote_view, result))):
                                        calls = [SimpleNamespace(name='ocr_image', arguments=json.dumps({
                                            'path': result['path'], 'language': 'eng', 'region': region,
                                            'psm': 7, 'max_lines': 2,
                                        })) for region in regions]
                                        reads = await asyncio.gather(*(run_tool(environment, read) for read in calls))
                                        if verified := compose_draft_readback([read for _, read in reads], draft):
                                            result['correspondence_verified_draft'] = verified
                                elif planned_reply in correspondence_send_attempts:
                                    correspondence_draft = None
                            if draft_pending:
                                result["correspondence_draft_preview"] = (
                                    "Mới nhập bản nháp. Đọc lại người nhận, tiêu đề, mã thư gốc và bốn dòng nội dung rồi mới gửi."
                                )
                            tickets = observed_support_rows(result)
                            if tickets:
                                correspondence_status_codes.update(support_status_codes(result))
                                support_heading = correspondence_list(result)
                                correspondence_support_label = support_heading["text"].strip("'’‘ .")
                            known_customers = {item["customer"] for item in correspondence_tickets.values()}
                            for record, entry in tickets.items():
                                if record in correspondence_tickets or entry["customer"] not in known_customers:
                                    correspondence_tickets[record] = entry
                            known_customers.update(item["customer"] for item in correspondence_tickets.values())
                            inbox = observed_inbox_rows(result, known_customers)
                            if tickets and not correspondence_inbox and correspondence_initial_inbox:
                                correspondence_inbox.update(observed_inbox_rows(correspondence_initial_inbox, known_customers))
                            for customer, entry in inbox.items():
                                previous = correspondence_inbox.get(customer)
                                if previous is None or entry["received"] > previous["received"]:
                                    correspondence_inbox[customer] = entry
                            source_ids = [record for record, entry in tickets.items() if entry["registration"] is None]
                            source_ids.extend(item["record"] for customer, item in inbox.items()
                                              if item["record"] == correspondence_inbox[customer]["record"])
                            unread = [record for record in source_ids if record not in correspondence_reads and record not in correspondence_frames]
                            actions = remote_action_list(arguments.get("actions")) or ()
                            editing = any(action["type"] in {"fill", "fill_label", "type", "choose_option"} for action in actions)
                            if not editing and (related := observed_correspondence_visits(result, unread)):
                                correspondence_reads.update(related["actions"][0]["values"])
                                batch_call = SimpleNamespace(name="view_remote_screen", arguments=json.dumps(related, ensure_ascii=False))
                                batch_connection = {**remote_desktop, "viewport": result.get("size"),
                                                    "taskbar_top": result.get("taskbar_top")}
                                requested, readback = await run_tool(environment, batch_call, remote_desktop=batch_connection)
                                if readback.get("frame_sha256"):
                                    readback["correspondence_reference_read"] = {"arguments": requested,
                                                                                 "source": result.get("path")}
                                    result = readback
                            if sent := visible_sent_replies(result, correspondence_inbox):
                                correspondence_sent.update(sent)
                                result["correspondence_sent_readback"] = sent
                                if correspondence_draft in sent:
                                    correspondence_draft = None
                            if result.get("ok") and (closed := support_ticket_closed(
                                result, correspondence_accepted, correspondence_status_codes.get("closed"),
                            )):
                                correspondence_closed.update(closed)
                                result["correspondence_closed_readback"] = sorted(closed)
                            elif planned_ticket_row_save and support_row_saved(result, planned_ticket_row_save,
                                                                             correspondence_status_codes):
                                correspondence_closed.add(planned_ticket_row_save)
                                result["correspondence_closed_readback"] = [planned_ticket_row_save]
                        if (customer_correspondence and call.function.name == "build_json" and result.get("ok")
                            and not correspondence_send_attempts and len(json_outputs) == 1):
                            plan = verified_correspondence_plan or case_reply_plan(
                                instruction, json_outputs[0], result.get("stdout", ""), correspondence_tickets,
                                correspondence_inbox, correspondence_frames,
                            )
                            if plan:
                                correspondence_plan, correspondence_accepted = plan
                                result["correspondence_planned_replies"] = sorted(correspondence_plan)
                                result["correspondence_accepted_tickets"] = sorted(correspondence_accepted)
                        if remote_call and quotation_expected_reply and not quotation_reply_verified and result.get("ok"):
                            if readback := observed_quotation_reply(result, quotation_expected_reply):
                                quotation_reply_verified = True
                                result["quotation_reply_readback"] = readback
                        if (quotation_evidence and call.function.name == "build_json" and result.get("ok")
                            and not quotation_send_attempted and quotation_build_attempts <= 3 and deadline - clock() >= 40):
                            if reply := supplier_reply(json_outputs[0], result.get("stdout", ""), quotation_evidence):
                                quotation_expected_reply = reply
                                frame, attempted, verified = await send_quotation_reply(
                                    remote_view, reply, quotation_screen, quotation_draft_text,
                                )
                                quotation_send_attempted = attempted
                                quotation_reply_verified = verified
                                if frame.get("frame_sha256"):
                                    remote_view = frame
                                result["quotation_reply"] = {"attempted": attempted, "verified": verified,
                                                             "original": reply[2], "readback": frame.get("path")}
                                if not attempted and not verified:
                                    quotation_build_attempts = 3
                                    result["quotation_reply"]["instructions"] = (
                                        "Thư chưa gửi. Đọc ảnh ở đường dẫn readback và tiếp tục soạn từ JSON đã lưu."
                                    )
                                elif not verified:
                                    result["quotation_reply"]["instructions"] = (
                                        "Đã bấm Gửi một lần. Kiểm tra thư đã gửi theo mã gốc trước khi thao tác thêm."
                                    )
                                if not verified:
                                    images.extend(quotation_current_image)
                            else:
                                result["quotation_report_issue"] = (
                                    "Đối chiếu mã nhà cung cấp nguyên văn và các mã lý do trong quy chế. Thư chưa gửi."
                                )
                        if remote_call and result.get("frame_sha256"):
                            before_action = remote_view
                            if credit_pending_status:
                                if identity := observed_order_customer(result):
                                    record, customer = identity
                                    pending_order = credit_pending_orders.get(record)
                                    if pending_order and "customer" not in pending_order:
                                        pending_order["customer"] = customer
                                        if customer in credit_sources_read and record not in credit_calculated_orders:
                                            credit_calculation_for = customer
                            actions = remote_action_list(arguments.get("actions", [])) or []
                            if (approval_department and remaining <= 1 and deadline - clock() > 40
                                    and (confirm := final_approval_confirmation(result, actions, approval_details, desktop_confirmed))):
                                preview_frame = result
                                confirm_call = SimpleNamespace(name='view_remote_screen', arguments=json.dumps({'actions': [confirm]}))
                                connection = {**remote_desktop, 'viewport': result.get('size'), 'taskbar_top': result.get('taskbar_top')}
                                _, confirmed_frame = await run_tool(environment, confirm_call, remote_desktop=connection)
                                if confirmed_frame.get('frame_sha256'):
                                    before_action, result, actions = preview_frame, confirmed_frame, [confirm]
                                    preview_frame.pop('image_base64', None)
                                result['last_turn_confirmation'] = {'action': confirm, 'before': preview_frame.get('path'),
                                                                    'ok': confirmed_frame.get('ok')}
                            unchanged = same_screen(remote_view, result)
                            if remote_json_workflow:
                                for frame in [*result.get("checkpoints", []), result]:
                                    if balances := visible_balance_rows(frame.get("labels", ())):
                                        frame["balance_rows"] = balances
                                    remember_document_text(desktop_policy_text, frame, policy_only=not credit_review)
                                    if customer_correspondence:
                                        remember_correspondence_frames(correspondence_frames, frame)
                                remember_desktop_checkpoints(desktop_checkpoints, result)
                                if preview := confirmation_preview_summary(result, desktop_confirmed):
                                    result["decision_preview"] = preview
                                if remember_confirmation_readback(desktop_checkpoints, before_action, result, actions,
                                                                  confirmed=desktop_confirmed):
                                    saved_record = next(reversed(desktop_checkpoints))
                                    if desktop_checkpoints[saved_record].get("decision_verified"):
                                        result["confirmed_desktop_record"] = saved_record
                                    result["screen_notice"] = (
                                        "Đã ghi nhớ ảnh xem trước và trạng thái của bản ghi sau xác nhận. "
                                        "Đọc lại trạng thái rồi cập nhật báo cáo đang làm."
                                    )
                                    if credit_review:
                                        checkpoint = next(reversed(desktop_checkpoints.values()))
                                        if saved := confirmed_credit_order(checkpoint, credit_pending_orders):
                                            result["confirmed_credit_order"] = saved
                                            credit_order_readbacks[saved] = checkpoint["read_back_ocr"].partition(":")[2].strip()
                                if credit_review and (readback := observed_credit_readback(result, credit_pending_orders)):
                                    saved, status = readback
                                    result["confirmed_credit_order"] = saved
                                    result["credit_order_status"] = status
                                    credit_order_readbacks[saved] = status
                                    desktop_checkpoints.setdefault(saved, {"link_label": saved, "path": result["path"],
                                                                           "read_back_ocr": status})
                                if verified_credit_report and (record := result.get("confirmed_credit_order")):
                                    policy = "\n".join(entry["text"] for parts in desktop_policy_text.values() for entry in parts)
                                    if saved_decision := credit_report_decision(result, credit_order_readbacks[record], policy):
                                        credit_saved_decisions[record] = saved_decision
                            if result.get("region") and remote_view and (panel := remote_view.get("taskbar_top")) is not None:
                                result["taskbar_top"] = panel
                            observed_desktop_documents.update(
                                frame["document_label"] for frame in [*result.get("checkpoints", []), result]
                                if frame.get("document_label")
                            )
                            clicked = any(action["type"] in {"click", "click_label", "click_link", "click_control", "double_click"}
                                          for action in actions)
                            if clicked and (unchanged or same_page_controls(remote_view, result)):
                                desktop_unchanged_clicks += 1
                            elif not unchanged:
                                desktop_unchanged_clicks = 0
                            if matches := matching_task_labels(instruction, result.get("labels", []), result.get("link_labels", ())):
                                result["task_label_matches"] = matches
                            if approval_department:
                                remember_approval_detail(approval_details, result, approval_department)
                                if approval_attempted is not None:
                                    attempted = attempted_approval_records(approval_details, before_action, result, actions)
                                    if attempted is None:
                                        approval_attempted = None
                                    else:
                                        approval_attempted.update(attempted)
                                approval_report_readback(approval_details, approval_readbacks, before_action, result,
                                                         actions, desktop_confirmed)
                                if approval_readbacks and deadline - clock() > 8:
                                    report = approval_checkpoint_report(approval_readbacks)
                                    if report != saved_approval_report:
                                        script = approval_checkpoint_script(json_outputs[0], report, saved_approval_report)
                                        writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                            'script': script, 'timeout_sec': 5,
                                        }))
                                        _, written = await run_tool(environment, writer, json_outputs=json_outputs,
                                                                    json_requirements=output_requirements)
                                        if written.get('ok'):
                                            saved_approval_report = report
                                            if 'HARNESS_APPROVAL_REPORT_EXISTS' not in written.get('stdout', ''):
                                                result['approval_report_readback'] = report
                                                result['approval_report_notice'] = (
                                                    'Đã ghi báo cáo tạm từ các quyết định đã đọc lại. '
                                                    'Tiếp tục xử lý mọi phiếu còn chờ đúng phòng ban.'
                                                )
                            if (unchanged and (result.get("steps_applied", result.get("actions_applied"))
                                               or result.get("action_error"))
                                    and not result.get("checkpoints")
                                    and any(action.get("type") != "wait" for action in actions)):
                                unchanged_remote_actions = actions
                                result["screen_notice"] = REMOTE_NO_CHANGE
                            elif not unchanged:
                                unchanged_remote_actions = None
                            remote_view = result
                        elif (approval_department and remote_call and result.get('error') not in {
                            'invalid_arguments', 'outside_viewport', 'desktop_taskbar',
                        }):
                            approval_attempted = None
                        if approval_department and call.function.name in {'run_shell', 'write_outputs'}:
                            approval_attempted = None
                        if x11_call and result.get("form_readback"):
                            x11_form_edited = True
                        if local_desktop and result.get('ok'):
                            if x11_call and x11_form_save_readback(result, x11_view, arguments):
                                x11_form_saved = True
                                x11_form_resave_required = False
                            elif x11_form_saved and (
                                x11_call and not result.get('action_error')
                                and bool(arguments.get('fields') or arguments.get('fill'))
                                or shell_call and x11_shell_form_edit(arguments)
                            ):
                                x11_form_resave_required = True
                        if irreversible_menu and call.function.name == 'view_screen' and isinstance(pointer, dict):
                            if (result.get('action_error') and 'commit_click' in pointer and result.get('ok')
                                    and not result.get('commit_click')):
                                x11_pending_reason = {'display': pointer['display'], 'commit_click': pointer['commit_click']}
                                result['reason_commit_notice'] = ('Chưa lưu quyết định. Dùng lại option và commit_click '
                                                                  'sau khi xác định đúng ô chọn lý do và nút ghi.')
                            elif (x11_pending_reason and pointer.get('display') == x11_pending_reason['display']
                                  and not result.get('action_error')
                                  and (result.get('option_read_back') or result.get('selected_option'))):
                                x11_pending_reason = None
                        if x11_call and result.get("frame_sha256"):
                            unchanged = x11_view and x11_view.get("frame_sha256") == result["frame_sha256"]
                            if not unchanged and (table := observed_x11_table_maximum(result, instruction)):
                                if table not in x11_table_maxima:
                                    x11_table_maxima = [*x11_table_maxima[-2:], table]
                                result['visible_table_maximum'] = table
                            if (x11_action and unchanged and not result.get("action_error")
                                    and (result.get("form_readback") or x11_view.get("region") == result.get("region"))):
                                x11_unchanged_action = x11_action
                                result["screen_notice"] = (
                                    "Các ô chưa đổi trên ảnh. Kiểm giá trị hiện tại và chọn lại điểm bên trong ô nếu cần."
                                    if result.get("form_readback")
                                    else "Nội dung chưa đổi. Kiểm tra lại mục và tọa độ trước khi bấm tiếp."
                                )
                            elif not unchanged:
                                x11_unchanged_action = None
                            x11_view = result
                        if web_workflow and len(images) < 8:
                            source = web_ocr_visual_source(call.function.name, arguments, result)
                            if source and (source['path'], source.get('page')) not in web_image_paths:
                                view = SimpleNamespace(name='view_image', arguments=json.dumps(source))
                                _, frame = await run_tool(environment, view)
                                if frame.get('image_base64'):
                                    result['visual'] = frame
                        result["duration_ms"] = round((clock() - started) * 1000)
                        if service_write and (write_responses := result.get("http_write_responses")):
                            context.metadata["service_write_responses"] = (
                                context.metadata.get("service_write_responses", 0) + write_responses["total"]
                            )
                            if result.get("ok") and context.metadata.get("source_document_batch_size", 0) > 1:
                                batch_write_confirmed = True
                            elif not result.get("ok"):
                                pending_reminder = (
                                    "Script vừa lỗi sau khi ít nhất một yêu cầu ghi đã nhận HTTP 2xx. Đọc lại trạng thái "
                                    "đích theo từng bản ghi trước khi gửi thêm. Áp dụng chỉ các thay đổi còn thiếu từ kế hoạch "
                                    "và tạo báo cáo từ kết quả đã đối soát."
                                )
                        if (call.function.name in {'submit_web_json', 'submit_web_form'} and result.get('ok')
                                and not result.get('captured_page') and not result.get('http_write_responses')
                                and not result.get('http_write_replays')):
                            context.metadata['service_write_responses'] = context.metadata.get('service_write_responses', 0) + 1
                        frames = []
                        if x11_call or call.function.name in {
                            "view_image", "view_screen", "view_remote_screen", "view_pdf_matches", "index_pdfs",
                        }:
                            frames = [*result.get("checkpoints", []), result]
                            if remote_call and customer_correspondence:
                                previews = [frame["certificate_preview"] for frame in frames if "certificate_preview" in frame]
                                frames.extend(previews)
                        elif result.get('visual'):
                            frames = [result['visual']]
                        if frames:
                            for number, frame in enumerate(frames, 1):
                                encoded = frame.pop("image_base64", None)
                                if not encoded:
                                    continue
                                image_observed = True
                                last_image_turn = turn
                                frame_path = frame.get("path") or result.get("index_path") or arguments.get("path")
                                region = frame.get("region")
                                if (plan_writer == "summarize_logs" or config_source) and frame_path and not region:
                                    observed_tree_sources.add(frame_path)
                                    observed_tree_sources.update(name for name, _ in contact_sheets.get(frame_path, ()))
                                if web_workflow and frame_path and not region and not frame.get("panels"):
                                    web_image_paths.add((frame_path, frame.get('page')))
                                if (handwritten and call.function.name == "view_image" and frame_path
                                        and not region and frame_path not in opened_handwritten_images):
                                    opened_handwritten_images.add(frame_path)
                                    transcription_requested = False
                                if (retail_receipts and call.function.name == "view_image" and frame_path in retail_images
                                        and frame_path not in read_retail_images):
                                    read_retail_images.add(frame_path)
                                    transcription_requested = False
                                description = f"Ảnh từ {call.function.name} {call.id}"
                                if frame_path:
                                    description += f": {frame_path}"
                                description += f", vùng {region or 'toàn ảnh'}."
                                if handwritten and frame.get('size'):
                                    description += f" Kích thước gốc {frame['size'][0]} × {frame['size'][1]} pixel."
                                if frame.get("panels"):
                                    description += " Số trên ảnh ứng với từng tệp và trang trong panels."
                                if "after_action" in frame:
                                    description += f" Chụp sau {frame['after_action']} thao tác trong lô."
                                if target := frame.get("target_label"):
                                    description += f" Chi tiết đã mở từ nhãn {target}."
                                if remote_call and frame is result and frame.get("link_labels"):
                                    links = [f"{link['text'][:64]} tại {link['center']}" for link in frame["link_labels"][:10]]
                                    description += " Liên kết đang thấy: " + " | ".join(links)
                                if remote_call and frame.get("controls"):
                                    controls = [f"{item.get('text') or ('Ô nhập' if item['kind'] == 'field' else 'Nút')} "
                                                f"tại {item['center']}" for item in frame["controls"][:12]]
                                    description += " Tâm điều khiển trong ảnh này: " + " | ".join(controls)
                                if remote_call and self.options.desktop_trace_frames and (turn <= 3 or turn % 4 == 0):
                                    name = f"{turn:03}-{len(step['tool_calls']) + 1:02}-{number:02}"
                                    preserve_desktop_frame(self.logs_dir, frame, encoded, name=name)
                                if frame.get("coordinates"):
                                    description += " Các vạch ở mép ghi tọa độ pixel gốc của nội dung."
                                image_part = {"type": "image_url", "image_url": {"url": f"data:{frame['media_type']};base64,{encoded}"}}
                                if remote_call and customer_correspondence and frame.get("target_label") == "Giấy chứng nhận":
                                    correspondence_previews[frame_path] = image_part
                                frame_parts = [
                                    {"type": "text", "text": description},
                                    image_part,
                                ]
                                images.extend(frame_parts)
                                if (refine_payers and frame_path in refine_payers and region
                                        and call.function.name == 'view_image'):
                                    receipt_refined_crops[frame_path] = frame_parts
                                if (refine_reasons and frame_path in refine_reasons and region
                                        and call.function.name == 'view_image'):
                                    receipt_reason_crops[frame_path] = frame_parts
                                    receipt_reason_regions[frame_path] = {'path': frame_path, 'region': region,
                                                                          **({'page': frame['page']} if frame.get('page') else {})}
                                if (handwritten and not document_review_used
                                        and frame_path in opened_handwritten_images and call.function.name == "view_image"):
                                    frame_key = frame_path, frame.get("page"), tuple(region or ())
                                    document_review_frames[frame_key] = frame_parts
                                    if receipt_name_review and not region and frame.get('size'):
                                        receipt_image_sizes[frame_key[:2]] = frame['size']
                                    if handwritten_names and region and (frame_path, frame.get('page'), ()) in crop_candidates:
                                        document_name_crops[frame_key[:2]] = frame_key
                        if call.function.name == "run_shell":
                            truncation_streak = truncation_streak + 1 if result.get("truncated") else 0
                            if web_workflow and result.get("ok"):
                                saved = SAVED_JSON_LINE.findall(result.get("stdout", ""))
                                if not saved:
                                    saved = JSON_WRITE_TARGET.findall(arguments.get("command", ""))
                                if saved:
                                    recent_web_json = saved[-1]
                                    result["json_write_target"] = recent_web_json
                        if call.function.name in WEB_READ_TOOLS and result.get("ok"):
                            web_helper = result["helper_dir"]
                            cookie_file = result.get("cookie_file", arguments.get("cookie_file"))
                            if inbox_day and call.function.name == 'read_web' and deadline - clock() >= 80:
                                if scoped_rows := inbox_day_rows(result['pages'], inbox_day, attachments=web_attachment_rows):
                                    prefetched_inbox = await prefetch_inbox_day(
                                        environment, result, scoped_rows, cookie_file,
                                        index_attachments=deadline - clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 180,
                                    )
                                    inbox_day = None
                            web_tables.update(page["url"] for page in result["pages"] if page.get("tables"))
                            web_sources.update(saved_web_sources(result["pages"], cookie_file, web_sources))
                            if xml_reconciliation:
                                remember_script_routes(reconciliation_routes, result['pages'])
                            if xml_reconciliation and isinstance(report_shape, dict):
                                if 'listing_scope' not in report_shape:
                                    if scope := pending_report_scope(instruction, report_shape, result['pages']):
                                        report_shape['listing_scope'] = scope
                                        output_check_current = False
                                        outputs_changed = True
                                reconciliation_stock_listing = json_stock_listing(result['pages']) or reconciliation_stock_listing
                            if web_workflow and service_write and not result.get("reused_prefetch"):
                                remember_web_batch(web_record_batches, result)
                            if web_workflow and not result.get("reused_prefetch") and 'inbox_batch' not in result:
                                if batch_path := result.get('batch_index', {}).get('path'):
                                    web_page_batches[batch_path] = {'arguments': arguments, 'result': result}
                            if batch := web_pdf_batch(result):
                                web_pdf_batches[batch['directory']] = batch
                        if call.function.name == 'index_pdfs' and web_pdf_batches:
                            if result.get('ok'):
                                batch = web_pdf_batches.get(result.get('path', arguments.get('path')))
                                if linked := await link_web_pdf_index(
                                    environment, batch, result,
                                    recognize_images=deadline - clock() >= SERVICE_OUTPUT_RESERVE_SECONDS + 30,
                                ):
                                    result['attachment_index'] = linked
                                    result['duration_ms'] = round((clock() - started) * 1000)
                            elif result.get('error') in {'invalid_arguments', 'not_found'}:
                                result['downloaded_pdf_batches'] = [
                                    {'directory': directory, 'count': batch['count']}
                                    for directory, batch in list(web_pdf_batches.items())[-6:]
                                ]
                        if call.function.name == 'record_web_plan' and result.get('ok'):
                            web_plan_path = result['path']
                            context.metadata['web_plan_recorded'] = True
                        elif (mail_plan_day and call.function.name == 'record_web_plan'
                              and not context.metadata.get("mail_plan_repair_requested")
                              and result.get('error') in {'invalid_mail_fields', 'mail_scope_incomplete', 'outdated_mail_reply'}):
                            mail_plan_needs_repair = True
                        if (package_path and call.function.name == 'read_document' and result.get('ok')
                                and (catalog := document_package_catalog(result))):
                            package_names.update(catalog.items())
                            output_check_current = False
                            outputs_changed = True
                            result['package_catalog'] = catalog
                        if call.function.name in {"build_json", "build_reconciliation_report"}:
                            if call.function.name == 'build_reconciliation_report':
                                reconciliation_rules_attempts += 1
                            context.metadata["json_builder_used"] = True
                            if xml_reconciliation and result.get('ok'):
                                web_state_update_requested = False
                            json_builder_succeeded |= result.get("ok", False)
                        if (approval_department and call.function.name == 'build_json' and result.get('ok')
                                and approval_readbacks and approval_attempted == approval_readbacks.keys()
                                and deadline - clock() > 8):
                            report = approval_checkpoint_report(approval_readbacks)
                            writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                'script': approval_report_cleanup_script(json_outputs[0], report), 'timeout_sec': 5,
                            }))
                            _, checked = await run_tool(environment, writer, json_outputs=json_outputs,
                                                        json_requirements=output_requirements)
                            if checked.get('ok') and 'HARNESS_APPROVAL_SCOPE_RESTORED' in checked.get('stdout', ''):
                                saved_approval_report = report
                                result['approval_report_readback'] = report
                                result['approval_report_notice'] = 'Đã ghi lại báo cáo theo các phiếu được xử lý trong phiên này.'
                        if call.function.name in {"build_json", "update_web_state"} and not result.get("ok"):
                            if script_path := result.get("script_path"):
                                pending_reminder = (
                                    f"Script vừa chạy được lưu ở {script_path}. Dùng traceback sửa đúng dòng lỗi. "
                                    "Nếu đã có phản hồi ghi, GET kiểm trạng thái trước khi chạy phần còn thiếu. "
                                    "Có thể dùng lại Python đã sửa trong cùng công cụ bằng "
                                    f"exec(compile(open({script_path!r}, encoding='utf-8').read(), {script_path!r}, 'exec'))."
                                )
                        if call.function.name == "record_rules" and result.get("ok"):
                            rules_recorded = True
                            context.metadata["rules_recorded"] = True
                            recorded_desktop_documents.update(observed_desktop_documents)
                            observed_desktop_documents.clear()
                        if call.function.name == "record_image_text" and result.get("ok"):
                            image_text_paths.append(result["path"])
                            context.metadata["image_transcription_saved"] = True
                            if plan_writer == "summarize_logs" or config_source:
                                tree_transcriptions.update((entry["path"], entry["text"]) for entry in arguments["sources"]
                                                           if entry["path"] in observed_tree_sources)
                            if config_source and config_note:
                                config_candidates = config_assignment_candidates(tree_transcriptions, config_source,
                                                                                 index["text_files"])
                            if receipt_reason_review and not (document_visual_review or resolve_payers or reason_read_sources):
                                for item in arguments['sources']:
                                    if number := receipt_number_observation(item['text']):
                                        receipt_source_numbers.setdefault(item['path'], number)
                                        if (receipt_source_numbers[item['path']] == number
                                                and (reason := receipt_reason_observation(item['text']))):
                                            receipt_initial_reasons.setdefault(item['path'], reason)
                            if reason_read_sources:
                                readings = receipt_reason_confirmations if confirm_reasons else receipt_reasons
                                for item in arguments['sources']:
                                    source = item['path']
                                    number = receipt_source_numbers.get(source)
                                    if (source in reason_read_sources and number and (reason := receipt_reason_observation(item['text']))
                                            and receipt_number_observation(item['text']) in (None, number)):
                                        readings.setdefault(source, set()).add(reason)
                            elif receipt_name_review:
                                confirmed = {}
                                for entry in arguments["sources"]:
                                    source = entry["path"]
                                    observed = receipt_payer_observation(entry["text"])
                                    previous = receipt_payer_sources.get(source)
                                    if (resolve_payers and source in pending_payers and previous and observed
                                            and observed['receipt'] in (None, previous['receipt'])):
                                        confirmed.setdefault(previous['receipt'], set()).add(observed['name'])
                                    elif document_visual_review and previous and (
                                        not observed or observed["name"] != previous["name"]
                                    ):
                                        disputed_payers[source] = {**previous, "crop_read": observed and observed["name"]}
                                    elif not document_visual_review and not resolve_payers and observed and observed["receipt"]:
                                        receipt_payer_sources[source] = observed
                                corrections = {number: next(iter(names)) for number, names in confirmed.items() if len(names) == 1}
                                if corrections:
                                    command = receipt_payer_update_command(expected_outputs[0], corrections)
                                    writer = SimpleNamespace(name="write_outputs", arguments=json.dumps({
                                        "command": command, "timeout_sec": 12,
                                    }))
                                    _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                               json_requirements=json_requirements)
                                    result["receipt_payer_readback"] = {"numbers": sorted(corrections), "result": written}
                                    if written.get("ok"):
                                        context.metadata["output_checks"] = written["output_checks"]
                                        output_check_current = True
                                        receipt_review_written.update(corrections)
                                        if (all(entry['receipt'] in receipt_review_written for entry in disputed_payers.values())
                                                and not receipt_source_numbers.keys() - receipt_reason_attempted):
                                            context.metadata["stop_reason"] = "receipt_payer_verified"
                            if retail_receipts:
                                retail_transcriptions.update(
                                    (entry["path"], entry["text"]) for entry in arguments.get("sources", ())
                                    if entry["path"] in read_retail_images
                                )
                                if deadline - clock() > 45 and (
                                    rows := receipt_workbook_rows(retail_receipts, retail_images, retail_transcriptions)
                                ):
                                    command = receipt_workbook_command(expected_outputs[0], retail_receipts, rows)
                                    writer = SimpleNamespace(name="write_outputs", arguments=json.dumps({
                                        "command": command, "timeout_sec": 40,
                                    }))
                                    _, written = await run_tool(environment, writer, expected_outputs=expected_outputs)
                                    result["retail_receipt_workbook"] = written
                                    if written.get("ok"):
                                        context.metadata["output_checks"] = written["output_checks"]
                                        output_check_current = True
                                        context.metadata["stop_reason"] = "workbook_values_verified"
                            if (delivery_receipts and not context.metadata.get('service_write_responses')
                                    and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS):
                                observed_pages = [page for entry in prepared if entry['tool'] == 'read_web'
                                                  for page in entry['result'].get('pages', ())]
                                if lookup := observed_receipt_lookup(observed_pages, web_sources):
                                    loaded = await collect_web_pages(environment, {
                                        'receipt_lookup': lookup, 'receipt_transcriptions': image_text_paths[-8:],
                                        'cookie_file': COOKIE_PATH.search(instruction)[1],
                                    })
                                    if loaded.get('ok') and loaded.get('pages'):
                                        web_sources.update(saved_web_sources(loaded['pages'], COOKIE_PATH.search(instruction)[1],
                                                                             web_sources))
                                        remember_receipt_decisions(loaded, receipt_plans, receipt_rejections)
                                        result['receipt_order_read'] = loaded
                                if (receipt_routes and not receipt_api_attempted and web_helper
                                        and (api_script := receipt_api_script(
                                            receipt_sources, receipt_plans, receipt_rejections, receipt_codes, refusal_codes,
                                            receipt_routes, COOKIE_PATH.search(instruction)[1]))):
                                    receipt_api_attempted = True
                                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                        'script': api_script, 'timeout_sec': 55,
                                    }))
                                    _, batch = await run_tool(environment, writer, json_outputs=json_outputs, web_helper=web_helper,
                                                              json_requirements=output_requirements)
                                    result['receipt_api_batch'] = batch
                                    if writes := batch.get('http_write_responses'):
                                        context.metadata['service_write_responses'] = writes['total']
                                    if batch.get('ok'):
                                        context.metadata['stop_reason'] = 'receipt_api_batch_verified'
                                        output_check_current = False
                                    elif batch.get('http_write_responses'):
                                        pending_reminder = ('Lô nhập API đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, '
                                                            'rồi ghi báo cáo dựa trên các số lượng đã kiểm.')
                            if document_visual_review or handwritten and verified_outputs:
                                output_review_used = False
                                pending_reminder = (
                                    f"Đối chiếu bản chép nguồn mới {result['path']} với tệp đã lưu. "
                                    "So đúng trường và đúng chứng từ. Sửa trường có khác biệt đã được nét chữ xác nhận "
                                    "rồi mở lại tệp đích. Nếu bản đọc mới còn mơ hồ, kiểm vùng đó trước khi sửa."
                                )
                        if (delivery_receipts and web_helper and not receipt_html_attempted and not receipt_api_attempted
                                and not context.metadata.get('service_write_responses') and deadline - clock() > 85
                                and call.function.name in {'read_web', 'read_web_rows', 'record_image_text'}
                                and (cookie := COOKIE_PATH.search(instruction))
                                and (receipt_script := receipt_html_script(
                                    receipt_sources, receipt_plans, receipt_rejections, receipt_codes, refusal_codes,
                                    cookie[1], prepared,
                                ))):
                            receipt_html_attempted = True
                            writer = SimpleNamespace(name='build_json', arguments=json.dumps({
                                'script': receipt_script, 'timeout_sec': 60,
                            }))
                            _, batch = await run_tool(environment, writer, json_outputs=json_outputs, web_helper=web_helper,
                                                      json_requirements=output_requirements)
                            result['receipt_html_batch'] = batch
                            if writes := batch.get('http_write_responses'):
                                context.metadata['service_write_responses'] = writes['total']
                            if batch.get('ok'):
                                context.metadata['stop_reason'] = 'receipt_html_batch_verified'
                                output_check_current = False
                            elif batch.get('http_write_responses'):
                                pending_reminder = ('Lô form nhập đã có phản hồi ghi. Đọc lại từng đơn và chỉ gửi phiếu còn thiếu, '
                                                    'rồi ghi báo cáo dựa trên số lượng đã đọc lại.')
                        output = json.dumps(result, ensure_ascii=False)
                        model_result = (compact_prefetched_inbox(result)
                                        if web_workflow and call.function.name in WEB_READ_TOOLS else result)
                        model_output = output if model_result is result else json.dumps(model_result, ensure_ascii=False)
                        step["tool_calls"].append({
                            "tool_call_id": call.id, "function_name": call.function.name, "arguments": arguments,
                        })
                        step["observation"]["results"].append({
                            "source_call_id": call.id, "content": output, "extra": {"sent_chars": len(model_output)},
                        })
                        write_trajectory(path, trajectory, context, api_key)
                        messages.append({"role": "tool", "tool_call_id": call.id, "content": model_output})
                        if context.metadata.get("stop_reason") in {"receipt_payer_verified", "receipt_api_batch_verified",
                                                                    "receipt_html_batch_verified", "stock_count_verified"}:
                            break
                        if result.get("retail_receipt_workbook", {}).get("ok"):
                            break
                        if (call.function.name == 'write_outputs' and workbook_plan in arguments and result.get('ok')
                                and any(check.get('workbook_values_verified') for check in result.get('output_checks', ()))):
                            context.metadata['output_checks'] = result['output_checks']
                            output_check_current = True
                            if expansion_review:
                                context.metadata['numeric_expansion_review'] = 'verified'
                            elif workbook_plan == 'numeric_expansion' and remaining and deadline - clock() >= 50:
                                expansion_review = numeric_expansion_review(arguments[workbook_plan], result)
                                if expansion_review:
                                    break
                            if not workbook_merged_group_steps:
                                context.metadata['stop_reason'] = 'workbook_values_verified'
                                break
                        if (call.function.name == 'build_reconciliation_report' and result.get('ok')
                                and deadline - clock() > SERVICE_OUTPUT_RESERVE_SECONDS
                                and (reply := reconciliation_reply_options(instruction, report_shape['key_prefix']))):
                            entries = f"report[{report_shape['container_key']!r}]"
                            listing = report_shape['listing_scope']
                            if listing.get('format') == 'json_items':
                                url = listing['url']
                                routes = sorted(reconciliation_routes.get(urlsplit(url)[:2], ()))
                                script = (
                                    'from task_web import apply_reviewed_json_approvals\n'
                                    f'verified_records = apply_reviewed_json_approvals({entries}, {url!r}, {routes!r})'
                                )
                            else:
                                labels, value = reply
                                form_pages = [url for url, source in web_sources.items()
                                              if source.get('data_path') and any(f['method'] == 'POST'
                                                                                for f in source.get('forms', ()))]
                                script = (
                                    'from task_web import apply_reviewed_forms\n'
                                    f'pages = {{url: load_page(url) for url in {form_pages!r}}}\n'
                                    f"verified_records = apply_reviewed_forms({entries}, pages, "
                                    f"source_data['invoices'], {labels!r}, {value!r})"
                                )
                            operation = SimpleNamespace(name='update_web_state', arguments=json.dumps({'script': script}))
                            submitted, execution = await run_tool(
                                environment, operation, json_outputs=json_outputs, web_helper=web_helper,
                                web_sources=web_sources, json_requirements=json_requirements,
                                reconciliation_sources=reconciliation_sources,
                            )
                            add_step(trajectory, 'system', 'Thực thi báo cáo đã kiểm qua giao diện đã quan sát.', extra={
                                'tool': operation.name, 'arguments': submitted, 'result': execution,
                            })
                            updates = execution.get('http_write_responses', {}).get('total', 0)
                            if updates:
                                context.metadata['service_write_responses'] = (
                                    context.metadata.get('service_write_responses', 0) + updates
                                )
                            if execution.get('verified_report_records'):
                                context.metadata['verified_report_records'] = execution['verified_report_records']
                                reconciliation_verified = True
                            else:
                                pending_reminder = (
                                    'Đã thử form từ báo cáo. Đọc lại trạng thái và thư đã gửi trước khi thử phần thiếu. '
                                    + (execution.get('stderr') or execution.get('stdout') or '')[-650:]
                                )
                            write_trajectory(path, trajectory, context, api_key)
                            if reconciliation_verified:
                                break
                        if (xml_reconciliation and call.function.name == 'update_web_state'
                                and result.get('verified_report_records') and context.metadata.get('service_write_responses')):
                            context.metadata['verified_report_records'] = result['verified_report_records']
                            reconciliation_verified = True
                            break
                    if context.metadata.get('stop_reason') == 'workbook_values_verified':
                        break
                    if context.metadata.get('stop_reason') in {'receipt_payer_verified', 'receipt_api_batch_verified',
                                                               'receipt_html_batch_verified', 'stock_count_verified'}:
                        break
                    if reviewing_expansion:
                        context.metadata['numeric_expansion_review'] = 'write_failed'
                        context.metadata['stop_reason'] = 'workbook_values_verified'
                        break
                    if reconciliation_verified:
                        context.metadata['stop_reason'] = 'web_records_verified'
                        break
                    if approval_terminal:
                        context.metadata['stop_reason'] = 'approval_state_mismatch'
                        break
                    if order_terminal:
                        context.metadata['stop_reason'] = 'order_state_mismatch'
                        break
                    if shop_terminal:
                        context.metadata['stop_reason'] = f'{shop_kind}_state_mismatch'
                        break
                    if images:
                        messages.append({"role": "user", "content": images})
                if stock_basis_path and context.metadata.get('stop_reason') != 'stock_count_verified' and deadline - clock() > 4:
                    restore_report = SimpleNamespace(name='build_json', arguments=json.dumps({
                        'script': ('import json\nfrom pathlib import Path\n'
                                   f'result = json.loads(Path({stock_basis_path!r}).read_text(encoding="utf-8"))'),
                        'timeout_sec': 3,
                    }))
                    _, restored = await run_tool(environment, restore_report, json_outputs=json_outputs,
                                                 json_requirements=output_requirements)
                    add_step(trajectory, 'system', 'Lưu báo cáo theo chênh lệch đã tính trước khi ghi phiếu.',
                             extra={'stock_report_basis': stock_basis_path, 'ok': restored.get('ok')})
                    output_check_current = False
                if delivery_receipts and web_helper and deadline - clock() > 8 and (script := receipt_report_script(
                        receipt_sources, receipt_plans, receipt_rejections, saved_delivery_receipts,
                        receipt_codes, refusal_codes)):
                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({'script': script, 'timeout_sec': 6}))
                    _, written = await run_tool(environment, writer, json_outputs=json_outputs, web_helper=web_helper,
                                                json_requirements=output_requirements)
                    add_step(trajectory, 'system', 'Đối chiếu các dòng phiếu đã lưu và ghi báo cáo nhập kho.',
                             extra={'receipt_report': {'receipts': len(saved_delivery_receipts), 'ok': written.get('ok')}})
                    output_check_current = False
                if (verified_credit_report and deadline - clock() > 8 and (script := credit_readback_report_script(
                        json_outputs[0], credit_pending_orders, credit_saved_decisions,
                ))):
                    writer = SimpleNamespace(name='build_json', arguments=json.dumps({'script': script, 'timeout_sec': 5}))
                    _, written = await run_tool(environment, writer, json_outputs=json_outputs,
                                                json_requirements=output_requirements)
                    add_step(trajectory, 'system', 'Đối chiếu trạng thái đã lưu và báo cáo công nợ.',
                             extra={'credit_report_readback': {'records': sorted(credit_saved_decisions), 'ok': written.get('ok'),
                                                               'written': written.get('ok') and 'HARNESS_PENDING_CREDIT_REPORT_REVIEW'
                                                               not in written.get('stdout', '')}})
                    output_check_current = False
                if receipt_reasons and deadline - clock() > 15:
                    numbers = list(receipt_source_numbers.values())
                    corrections = {
                        number: reason for source, values in receipt_reasons.items()
                        if numbers.count(number := receipt_source_numbers[source]) == 1
                        and (reason := confirmed_receipt_reason(receipt_initial_reasons.get(source), values,
                                                               receipt_reason_confirmations.get(source, ())))
                    }
                    if corrections:
                        command = receipt_field_update_command(expected_outputs[0], 'ly_do', corrections)
                        writer = SimpleNamespace(name='write_outputs', arguments=json.dumps({'command': command, 'timeout_sec': 10}))
                        _, written = await run_tool(environment, writer, expected_outputs=expected_outputs,
                                                    json_requirements=json_requirements)
                        add_step(trajectory, 'system', 'Đối chiếu lý do nộp trên ảnh và đọc lại CSV.',
                                 extra={'receipt_reason_readback': {'numbers': sorted(corrections), 'ok': written.get('ok')}})
                        output_check_current = False
                if expected_outputs and not output_check_current and deadline - clock() > 8:
                    await inspect_outputs(environment, expected_outputs, output_requirements, context, trajectory,
                                          package=package_output)
        except TimeoutError:
            if not timeout.expired():
                raise
            context.metadata["stop_reason"] = "time_budget"
        finally:
            if wall_watcher is not None:
                wall_watcher.cancel()
                await asyncio.gather(wall_watcher, return_exceptions=True)
            context.metadata["elapsed_wall_seconds"] = round(time() - wall_started, 3)
            write_trajectory(path, trajectory, context, api_key)
