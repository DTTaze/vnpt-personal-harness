"""Add evidence and workflow instructions to the current model request."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from personal_harness.desktop.workflows.approval_reports import (
    approval_checkpoint_report,
)
from personal_harness.desktop.workflows.progress import (
    desktop_progress_message,
    document_text_message,
)
from personal_harness.documents.tool_schema import IMAGE_TEXT_TOOL
from personal_harness.operations.skills import SKILLS
from personal_harness.operations.tree.configuration import (
    check_config_assignments,
    check_config_changes,
)
from personal_harness.operations.tree.overlap import check_report_overlap
from personal_harness.web.transport.tool_schemas import WEB_STATE_TOOL
from personal_harness.web.turn_guidance import pending_web_update_prompt

from ..settings import SERVICE_OUTPUT_RESERVE_SECONDS
from ..trajectory import add_step
from .prompts import (
    DOCUMENT_REVIEW,
    OUTPUT_REVIEW,
    WORKBOOK_REVIEW,
)

if TYPE_CHECKING:
    from personal_harness.agent.run_state import RunState, TurnState


def add_workflow_evidence(run: RunState, turn: TurnState) -> None:
    correspondence = run.correspondence
    credit = run.credit
    desktop = run.desktop
    task = run.task
    tree = run.tree
    if run.quotations.evidence:
        turn.request_messages.insert(
            2,
            {
                "role": "user",
                "content": (
                    "Thư yêu cầu, quy chế đọc từ PDF và báo giá trong ảnh đã đối chiếu theo mã. "
                    "Mã nhà cung cấp ở trường supplier là đúng nguyên văn tiêu đề, giữ y nguyên mã. "
                    + json.dumps(run.quotations.evidence, ensure_ascii=False)
                    + (
                        "\nDữ kiện đọc rõ đối chiếu theo mã: "
                        + json.dumps(run.quotations.facts, ensure_ascii=False)
                        if run.quotations.facts
                        else ""
                    )
                ),
            },
        )
    if correspondence.frames:
        turn.request_messages.insert(
            2,
            {
                "role": "user",
                "content": (
                    "Các chi tiết phiếu và thư đã đọc theo mã. Dùng ảnh đã lưu để xác minh dấu hoặc chữ còn mơ hồ. "
                    "Đọc các mục còn thiếu rồi thực hiện thay đổi và kiểm lại trên giao diện. "
                    + json.dumps(list(correspondence.frames.values())[-8:], ensure_ascii=False)
                ),
            },
        )
    if correspondence.tickets:
        turn.request_messages.insert(
            2,
            {
                "role": "user",
                "content": (
                    "Phạm vi đã OCR từ các phiếu đang mở và thư mới nhất nhận diện được cho từng khách. "
                    "Đối chiếu với ảnh nếu thiếu người gửi hoặc MST. Dùng mã thư gốc này khi soạn. "
                    + json.dumps(
                        {
                            "tickets": list(correspondence.tickets.values()),
                            "latest_inbox": list(correspondence.inbox.values()),
                            "sent_readback": correspondence.sent,
                        },
                        ensure_ascii=False,
                    )
                ),
            },
        )
    if (task.credit_review or task.remote_json_workflow and not run.outputs.rules_recorded) and (
        policy_text := document_text_message(desktop.policy_text)
    ):
        turn.request_messages.insert(2, policy_text)
    if credit.pending_orders:
        queue_rows = [
            {**entry, "saved_status": credit.order_readbacks[record]}
            if record in credit.order_readbacks
            else entry
            for record, entry in credit.pending_orders.items()
        ]
        turn.request_messages.insert(
            2,
            {
                "role": "user",
                "content": (
                    "Các đơn đã đọc từ hàng đợi ban đầu và trạng thái đã kiểm lại sau lưu, nếu có. "
                    "Hoàn thành các đơn còn chờ và ghi JSON theo bằng chứng. "
                    + json.dumps(queue_rows, ensure_ascii=False)
                ),
            },
        )
    if (task.remote_json_workflow or task.local_desktop) and (
        progress := desktop_progress_message(desktop.progress)
    ):
        turn.request_messages.insert(2, progress)
    if desktop.x11_decision_panel:
        observations = json.dumps(desktop.x11_decision_panel["observed_controls"], ensure_ascii=False)
        turn.reminders.append(
            "Tọa độ OCR thấy trong khung quyết định trước thao tác là "
            + observations
            + ". Kiểm lại các tọa độ từ ảnh và dùng apply_screen_decisions với mã bản ghi hiện trong chi tiết. "
            "Nếu một điều khiển chưa có tọa độ OCR, xem ảnh toàn màn hình hoặc phóng riêng khu vực đó."
        )
    if desktop.x11_running_balance:
        turn.reminders.append(
            "Quy chế yêu cầu xét theo thứ tự với số dư còn lại. Trước khi lưu, dùng số nguyên "
            "và kiểm số dư ngay trước từng hàng theo thứ tự trong tài liệu. Đưa vào apply_screen_decisions "
            "balance={remaining: số dư đọc lại trước lô, insufficient_reason: mã quy chế nếu thiếu số dư}, "
            "và amount cho mọi mục. Mục từ chối giữ nguyên số dư. Chỉ dùng mã thiếu số dư khi tiền mục "
            "lớn hơn số dư ngay trước mục đó và các điều kiện ưu tiên cao hơn đều đạt."
        )
    if desktop.x11_reject_marks:
        turn.reminders.append(
            "Đọc dấu trên từng ảnh trước khi kết luận hợp lệ. document_marks cho biết dấu màu "
            "đã nhận dạng, kèm clipped nếu mép ảnh khuất chữ. Đối chiếu ảnh và quy chế trước khi lưu. "
            + json.dumps(desktop.x11_reject_marks, ensure_ascii=False)
        )
    if desktop.x11_document_field:
        turn.reminders.append(
            "Kiểm ô chứng từ của từng phiếu trên ảnh trước khi áp dụng lý do thiếu số dư. "
            "Khi nhiều điều kiện vi phạm cùng lúc, áp thứ tự ưu tiên trong quy chế. "
            + json.dumps(desktop.x11_document_field, ensure_ascii=False)
        )
    turn.request_tools = run.history.available_tools
    if turn.web_state_update:
        turn.request_tools = [*run.history.available_tools, WEB_STATE_TOOL]
    if task.image_transcription and run.documents.image_observed:
        turn.request_tools = [*turn.request_tools, IMAGE_TEXT_TOOL]
    if run.gateway.pending_reminder:
        turn.reminders.append(run.gateway.pending_reminder)
    if turn.stock_adjustments_without_ack:
        turn.reminders.append(
            "Báo cáo kiểm kê đã lưu. Phản hồi các form đã gửi chưa xác nhận những mã và lượng này: "
            + json.dumps(turn.stock_adjustments_without_ack, ensure_ascii=False)
            + ". Đọc lại phiếu cùng số biên bản, gửi các điều chỉnh thực sự còn thiếu trên đúng trang "
            "của từng mã, rồi đối chiếu đủ các phiếu. Một form chỉ lưu các ô của trang đó."
        )
    if credit.calculation_for and turn.remaining >= 3:
        turn.reminders.append(
            f"Hai ảnh bảng nguồn của {credit.calculation_for} vừa được chụp và giữ theo mã khách. "
            "Gọi check_credit_ledger với hóa đơn, phân bổ, ngày và các đơn đã đối chiếu trên ảnh. "
            "Khai báo theo dữ liệu đọc được để công cụ kiểm độ đầy đủ trước khi xét."
        )
        if (ocr_rows := credit.source_rows.get(credit.calculation_for)) is not None:
            turn.reminders.append(
                "OCR đã nối các dòng nguồn. Kiểm số trên ảnh và dùng các dòng này. "
                "Công cụ sẽ điền hóa đơn và phân bổ theo mã khách đã đọc. "
                + json.dumps(ocr_rows, ensure_ascii=False)
            )
        if (base_limit := credit.profile_limits.get(credit.calculation_for)) is not None:
            turn.reminders.append(
                f"Hạn mức đọc trên hồ sơ khách là {base_limit} đồng. "
                "Dùng mức đã đọc hoặc trích điều khoản cho phép điều chỉnh."
            )
    if (tree.version_groups and turn.index <= 5) or (
        tree.archive_manifest and (tree.plan_saved or turn.index <= 5)
    ):
        turn.request_tools = [
            tool
            for tool in turn.request_tools
            if tool["function"]["name"] not in ("run_shell", "write_outputs")
        ]
    if tree.archive_manifest and tree.plan_saved and turn.verified_outputs:
        turn.reminders.append(
            "Đã kiểm hash toàn cây sau khi khôi phục. Đối chiếu cutoff, blocked, "
            "directories và report. Nếu đúng thì kết thúc, chỉ gọi lại restore_layers "
            "khi có bằng chứng tham số sai."
        )
    if tree.plan_writer == "summarize_logs" and tree.plan_saved and turn.verified_outputs:
        turn.request_tools = [
            tool for tool in run.history.available_tools if tool["function"]["name"] == tree.plan_writer
        ]
        turn.reminders.append(
            "Công cụ đã đối chiếu JSON trên đĩa. Kiểm lại tham số với tài liệu, audit liệt kê "
            "giờ trống thô trước miễn trừ. Nếu đúng thì kết thúc, chỉ gọi lại khi có bằng chứng "
            "cần đổi quy tắc. Không chạy parser khác."
        )


async def add_tree_guidance(run: RunState, turn: TurnState) -> None:
    tree = run.tree
    if turn.repeated_root:
        turn.reminders.append(
            "Chỉ có một thư mục con trùng tên thư mục đích. Kiểm tra ngay bằng run_shell. "
            "Nếu lồng thừa một cấp, chuyển nội dung lên đúng cấp và bỏ thư mục con rỗng, "
            "giữ nguyên các bản đã chọn."
        )
    if (
        run.task.tree_workflow
        and turn.index in (4, 7)
        and not turn.verified_outputs
        and not (tree.protected_plan or ((tree.version_groups or tree.archive_manifest) and turn.index <= 5))
    ):
        turn.reminders.append(
            "Nếu còn nhiều tệp cùng mẫu, xử lý cả nhóm bằng một script Python lưu ở /tmp. "
            "Ghi ngay phần đã xác minh vào đích, in số lượng theo định dạng và danh sách "
            "chưa xử lý để bổ sung. Dành lượt xem ảnh cho dấu và dòng không đọc chắc."
        )
    turn.require_labels = (
        tree.direct_labels and not tree.protected_plan and not tree.plan_saved and turn.index <= 5
    )
    if tree.partial_labels or turn.require_labels:
        turn.request_tools = [
            t for t in turn.request_tools if t["function"]["name"] not in ("run_shell", "write_outputs")
        ]
    if tree.partial_labels:
        turn.reminders.append(
            "Bổ sung visual_labels cho các tệp chưa xét bằng classify_tree. "
            "Nhãn trước được giữ tự động, dùng [] cho tệp đã xét cần loại."
        )
    if tree.protected_plan:
        turn.request_tools = tree.protected_plan.tools(turn.request_tools)
        turn.reminders.append(
            "Đã đọc lại và xác minh đầu ra trên đĩa. "
            + SKILLS[tree.plan_writer].review
            + " Nếu đúng thì kết thúc. Chỉ sửa qua "
            + tree.plan_writer
            + " khi có revision_evidence nêu nguồn, sai lệch và thay đổi. Không viết lại bằng script."
        )
    turn.general_review = (
        turn.review_now
        and not tree.protected_plan
        and tree.plan_writer != "summarize_logs"
        and not tree.archive_manifest
    )
    if (
        run.task.tree_workflow
        and turn.review_now
        and tree.plan_writer == "select_versions"
        and turn.seconds_left > 45
    ):
        overlap = await check_report_overlap(
            run.environment,
            tree.copy_index,
            tree.roots,
            run.sources.directories[0],
            run.outputs.json_outputs[0],
        )
        if overlap:
            turn.reminders.append(overlap)
            add_step(run.history.trajectory, "system", overlap)
    if (
        run.task.tree_workflow
        and tree.config_note
        and (turn.general_review or (turn.config_written and turn.verified_outputs))
    ):
        if tree.config_source and turn.seconds_left > 45:
            diff = await check_config_changes(
                run.environment, tree.config_source, run.sources.directories[0], tree.inventory["text_files"]
            )
            if diff and diff != tree.last_config_diff:
                turn.reminders.append(diff)
                add_step(run.history.trajectory, "system", diff)
            tree.last_config_diff = diff
            if tree.config_candidates:
                pending = await check_config_assignments(
                    run.environment, run.sources.directories[0], tree.config_candidates
                )
                if pending is not None:
                    tree.config_pending = pending
                    add_step(
                        run.history.trajectory,
                        "system",
                        "Đối chiếu khóa và giá trị từ phụ lục với cấu hình đích.",
                        extra={"config_assignment_pending": pending},
                    )
        if turn.general_review:
            turn.reminders.append(tree.config_note)
    if tree.config_pending or (tree.config_candidates and not turn.verified_outputs):
        turn.reminders.append(
            "Đối chiếu các ứng viên cập nhật có dấu tích dưới đây. Xác minh quyền người ký, "
            "hiệu lực và quy tắc an toàn, rồi ghi đúng khóa và giá trị khi đủ điều kiện. "
            "Nếu đã lưu cây đích, danh sách chỉ gồm các hàng chưa khớp đọc lại. "
            + json.dumps(tree.config_pending or tree.config_candidates, ensure_ascii=False)
        )
    if run.task.tree_workflow and turn.general_review:
        turn.reminders.append(
            "Kiểm tra độc lập trên đĩa: so tập đường dẫn thực với kế hoạch theo cả hai chiều, "
            "đối soát số liệu trong JSON với từng nguồn và kiểm tra các ngoại lệ theo phụ lục."
        )


def add_output_guidance(run: RunState, turn: TurnState) -> None:
    delivery = run.delivery
    desktop = run.desktop
    task = run.task
    if turn.general_review:
        turn.reminders.append(
            WORKBOOK_REVIEW
            if task.workbook.reads
            else DOCUMENT_REVIEW
            if task.document_task.enabled
            else OUTPUT_REVIEW
        )
        if turn.web_write_review:
            turn.reminders.append(
                "Gọi công cụ để đọc lại trạng thái đã cam kết qua giao diện. Đối chiếu từng thao tác "
                "bắt buộc với trạng thái thật, kể cả khi báo cáo đã đúng. Thực thi phần còn thiếu đã có "
                "đủ căn cứ và cập nhật lại báo cáo nếu cần."
            )
        if task.document_task.handwritten:
            turn.reminders.append(
                "Mở vùng có họ tên và đọc lại từng tiếng, dấu và nét cuối. Đối chiếu riêng dãy chữ số "
                "của mã và từng từ trong lý do đã lưu với chính ảnh nguồn. Mở vùng có nhãn tương ứng "
                "nếu một từ khiến lý do khó hiểu hoặc thiếu nghĩa. "
                "Chép đủ cả cụm theo ảnh và sửa tệp nếu lệch."
            )
        if task.remote_desktop:
            turn.reminders.append(
                "Kiểm cả giao diện desktop. So từng thao tác đề yêu cầu với giá trị đã lưu hoặc thư đã gửi. "
                "Hoàn tất phần còn thiếu trước khi kết thúc."
            )
        if task.app_write and not run.context.metadata.get("service_write_responses"):
            turn.reminders.append(
                "Tiện ích web chưa ghi nhận phản hồi HTTP cho thao tác ghi. Dùng GET đọc lại các bản ghi "
                "trong phạm vi đề và đối chiếu với kế hoạch. Áp dụng phần thay đổi còn thiếu nếu có. "
                "Nếu nguồn dẫn tới không có thay đổi hợp lệ, kiểm lại từng bản ghi làm căn cứ."
            )
    if (
        run.outputs.expected_outputs
        and not turn.verified_outputs
        and (turn.index in {4, max(2, run.agent.max_turns // 2)} or turn.local_build and turn.index >= 6)
    ):
        turn.reminders.append(
            "Tệp đích cần tạo: " + ", ".join(run.outputs.expected_outputs) + ". "
            "Nếu đã có dữ liệu và quy tắc, chuyển sang script thực thi ngay. Script phải ghi tệp, "
            "mở lại để kiểm tra và in số liệu đối soát. Với nguồn còn thiếu, lấy các nguồn còn lại cùng lượt."
        )
    if (
        task.remote_json_workflow
        and turn.index in (7, max(8, run.agent.max_turns // 2))
        and not desktop.progress
    ):
        turn.reminders.append(
            "Ghi dữ kiện đã đọc theo mã bằng record_desktop_progress. Ngay trong lượt này có thể gọi "
            "thêm công cụ desktop để tiếp tục thao tác đang làm."
        )
    if desktop.initial_scoped_review_rows and not desktop.progress:
        turn.reminders.append(
            "Kiểm trạng thái trên ảnh của các hàng cùng phòng ban ở danh sách ban đầu trước khi cuộn. "
            "Nếu OCR trạng thái thiếu nét, chụp cận đúng ô của hàng đó. Chỉ mở để xử lý và đưa vào "
            "báo cáo phiếu đã xác minh chờ duyệt khi bắt đầu. Ghi các mã đầu tiên qua "
            "record_desktop_progress và mở chi tiết trong cùng lượt. Hàng và trạng thái đọc trên ảnh đầu: "
            + json.dumps(desktop.initial_scoped_review_rows, ensure_ascii=False)
        )
    if desktop.approval_readbacks:
        turn.reminders.append(
            "Các quyết định vừa thực hiện đã được đọc lại trên giao diện. Dùng chúng làm mốc kiểm báo cáo: "
            + json.dumps(approval_checkpoint_report(desktop.approval_readbacks), ensure_ascii=False)
            + ". Với mỗi mã bổ sung, đối chiếu trạng thái chờ duyệt trước thao tác và trạng thái đã lưu "
            "sau thao tác trong phiên này. Tính tổng từ đúng các phiếu vừa được duyệt."
        )
    if desktop.x11_table_maxima:
        turn.reminders.append(
            "Các dòng số liệu đã thấy cho yêu cầu tìm giá trị cao nhất: "
            + json.dumps(desktop.x11_table_maxima, ensure_ascii=False)
            + ". Đối chiếu số và nguyên văn tên trên cùng dòng của ảnh. Nếu OCR thiếu tên, "
            "quay về trang chứa bảng rồi mở candidate_region để đọc rõ trước khi điền hoặc đổi đáp án."
        )
    if (
        task.remote_json_workflow
        and turn.index % 6 == 0
        and any(note.get("to_do") for note in desktop.progress.values())
    ):
        turn.reminders.append(
            "Đối chiếu các mục to_do với dữ kiện đã ghi. Nếu một mục độc lập đã đủ căn cứ, dùng lượt "
            "này để đi tới điều khiển lưu của mục đó, ghi và kiểm lại trước khi mở lại các nguồn đã đọc."
        )
    if turn.remaining <= 2 or turn.seconds_left <= 75:
        turn.reminders.append(
            f"Còn {turn.remaining + 1} lượt gọi model kể cả lượt này và khoảng {turn.seconds_left} giây. "
            "Ưu tiên lưu và kiểm tra kết quả đã xác minh."
        )
    if task.remote_desktop and (turn.remaining <= 6 or turn.seconds_left <= SERVICE_OUTPUT_RESERVE_SECONDS):
        turn.reminders.append(
            "Ưu tiên dùng các lượt còn lại để lưu, đọc lại trạng thái và ghi báo cáo cho các kết quả đã "
            "xác minh. Với form hoặc thư nhiều ô, gộp các thao tác nhập đã biết trong một lô, rồi kiểm "
            "nội dung trước khi bấm nút ghi hoặc gửi."
        )
    if turn.remaining <= 2 and run.outputs.output_issues:
        turn.reminders.append(
            "Kiểm tra tệp đầu ra phát hiện "
            + json.dumps(run.outputs.output_issues, ensure_ascii=False)
            + ". Tính, ghi và kiểm tra tệp cần thiết ngay trong lượt gọi kế tiếp."
        )
    if task.web_task.service_write and (turn.index in (4, 8) or turn.review_now):
        turn.reminders.append(
            "Kiểm tiến độ cập nhật dịch vụ. Nếu dữ liệu nguồn và trường gửi đã rõ, thực thi "
            "ngay nhóm thay đổi đã xác minh, đọc lại trạng thái, rồi lưu báo cáo tương ứng."
        )
        if task.web_task.stock_count_window and not run.context.metadata.get("service_write_responses"):
            turn.reminders.append(
                "Đối soát theo ngày kiểm kê trước khi ghi phiếu. Đọc đủ lịch sử cho kho đã chọn, "
                "ghép theo mã hàng, giữ chứng từ làm căn cứ và kiểm các dòng có chênh lệch bằng 0 "
                "sau khi quy ngược. Gộp lập phiếu và ghi JSON từ cùng danh sách đã kiểm."
            )
    if task.web_task.delivery_receipts and run.context.metadata.get("service_write_responses"):
        turn.reminders.append(
            "Nếu còn bước đóng đơn, đọc lại các dòng đã nhập và ghi chú phiếu giao của đúng đơn. "
            "Dùng close_reason từ check_receipt_close cho ô lý do dạng văn bản, rồi xác minh trạng thái đã lưu."
        )
    if delivery.plans:
        turn.reminders.append(
            "Đối chiếu phiếu giao, kho và trạng thái đơn theo quy trình trước khi dùng bản tính sau. "
            "Nếu đã khớp và có form_arguments, gọi submit_web_form với các tham số đó. "
            "So từng dòng trên phiếu nhập đã lưu với to_receive. Số còn phải giao sau khi nhập là phần "
            "chưa nhận. Giữ phiếu đã khớp và ghi cả damaged, excess, shortage dương theo mã quy chế. "
            + json.dumps(list(delivery.plans.values()), ensure_ascii=False)
        )
    if delivery.rejections and any(delivery.refusal_codes.values()):
        observed_refusals = [
            {**entry, "ma_ly_do": code}
            for entry in delivery.rejections.values()
            if (code := delivery.refusal_codes.get(entry.get("reason", "invalid_order")))
        ]
        turn.reminders.append(
            "Đối chiếu quy chế cho từng phiếu giao bị từ chối. "
            "Ghi các phiếu dưới đây vào báo cáo và chuyển sang lập phiếu cho đơn đủ điều kiện. "
            + json.dumps(observed_refusals, ensure_ascii=False)
        )
    if delivery.preview:
        turn.reminders.append(
            "Còn bản xem trước phiếu nhập. So mã đơn, số phiếu giao, kho và từng dòng với bản tính nguồn. "
            "Nếu khớp, xác nhận bằng submit_web_form ngay và đọc lại phiếu đã lưu. "
            + json.dumps(delivery.preview, ensure_ascii=False)
        )


def install_turn_system_prompt(run: RunState, turn: TurnState) -> None:
    _add_build_reminders(run, turn)
    base = pending_web_update_prompt(run, turn) if turn.app_state_pending else run.history.system_prompt
    if turn.app_state_pending or turn.reminders:
        turn.request_messages[0] = {"role": "system", "content": " ".join([base, *turn.reminders])}


def _add_build_reminders(run: RunState, turn: TurnState) -> None:
    task = run.task
    if turn.build_now:
        turn.reminders.append(
            f"Đã có mẫu các bảng. Hoàn thành {run.outputs.json_outputs[0]} bằng build_json ngay lượt này. "
            "Dùng load_page(url) trong script cho bảng đã biết và các trang chi tiết cần thiết. "
            "Script phải gán result bằng toàn bộ kết quả đã tính, chỉ in số liệu đối soát. "
            "Khi có đặc tả, triển khai từng nhánh, giữ phạm vi của từng chỉ tiêu độc lập và kiểm tra "
            "bằng dữ liệu thực. Tận dụng các kết quả khám phá trước đó trong chính script tính."
        )
        if task.planned_keys:
            turn.reminders.append(f"result phải chứa các khóa {list(task.planned_keys)}.")
    if turn.plan_now:
        turn.reminders.append(
            "Trước khi viết script, dùng record_rules để tóm tắt cách tính theo từng khóa, dựa trên tài liệu gốc. "
            "Nêu rõ từng phạm vi, bộ lọc và từng nhánh phân kỳ. Đối chiếu các khóa dùng bộ lọc khác nhau."
        )
    if run.gateway.truncation_streak >= 2:
        turn.reminders.append(
            "Các lượt shell liên tiếp bị cắt đầu ra. Dùng script lọc theo trường ngay trong container "
            "và in một bản tóm tắt đủ nhỏ để tiếp tục."
        )
