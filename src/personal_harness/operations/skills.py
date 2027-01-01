"""Reusable review rules. Only the current trial supplies evidence and state."""

import json
import re
from copy import deepcopy
from dataclasses import dataclass

from .tree.classification import classification_complete
from .tree.version_selection import version_cutoff_dates


def tree_intent(instruction):
    """Hints for indexing. Do not use filenames, task identifiers or report key counts."""
    text = " ".join(re.sub(r"/app/[^ `\n]+", "", instruction).casefold().split())
    if re.search(r"\b(?:khôi phục|phục hồi|dựng lại|restore|reconstruct)\b", text):
        return "restore_layers"
    if re.search(
        r"\b(?:cập nhật|sửa|thay đổi|update|edit) (?:tệp |file )?(?:cấu hình|config(?:uration)?)\b", text
    ):
        return None
    if re.search(r"\b(?:phiên bản|bản cũ|mới nhất|bản gần nhất|latest|newest|versions?)\b", text):
        return "select_versions"
    if re.search(
        r"\b(?:phân loại|gắn nhãn|gán nhãn|phân nhóm|đánh nhãn|classify|categorize|tag files)\b", text
    ):
        return "classify_tree"
    if re.search(r"\b(?:sao chép|copy|chép sang|lưu (?:các )?bản)\b", text):
        return "save_copies"
    return None


def tree_writer(hint, index, directories):
    """Use parsed records and manifest relationships when available."""
    if not directories:
        logs = index.get("logs")
        if logs and not logs.get("unparsed") and not index.get("partial") and not index.get("errors"):
            return "summarize_logs"
        return None
    if len(directories) != 1:
        return None
    if index.get("archive_timeline") or (hint == "restore_layers" and index.get("archives")):
        return "restore_layers"
    if hint == "restore_layers":
        return None
    if hint == "save_copies" and index.get("duplicates") and index.get("dated_groups"):
        return "choose_copy"
    if not hint and not index.get("text_files") and (index.get("joins") or index.get("dated_groups")):
        return "choose_copy"
    return hint


@dataclass(frozen=True)
class Skill:
    prepare: str
    review: str


SKILLS = {
    "select_versions": Skill(
        "Tách nhóm trùng byte, ngoại lệ chỉ giữ ở nguồn và bản được chọn. So ngày đúng nhãn "
        "với mốc từng nhóm trước khi chọn bản mới nhất. Không dùng ngày tạo thay ngày duyệt.",
        "Đối chiếu từng mục omit với ảnh. Nếu dấu bị gạch hoặc dòng khác được chọn, bỏ đường dẫn "
        "khỏi cả omit và danh sách giữ lại, bỏ cụm từ loại dựa trên dấu đó rồi gọi lại select_versions. "
        "Kiểm ngày chọn, mốc chốt, dấu còn hiệu lực và ngoại lệ. Không thay bản đã chọn bằng "
        "tệp sau mốc hoặc dùng ngày đầu tiên tìm thấy.",
    ),
    "classify_tree": Skill(
        "Với từng nhãn phải có ít nhất một giá trị còn hiệu lực. So nguyên giá trị đã chuẩn hóa "
        "với bảng loại trừ, kiểm dòng bị gạch và tên trường. Không suy nhãn từ riêng tiền tố.",
        "Đủ đường dẫn chưa chứng minh đúng nhãn. Kiểm riêng từng nhãn trong tệp nhiều nhãn, "
        "ưu tiên ảnh bị loại hoàn toàn. Với từng dòng ✓ còn hiệu lực, xét độ dài, tiền tố và "
        "bảng loại trừ sau chuẩn hóa. Tên trường không đủ để áp dụng ngoại lệ có điều kiện. "
        "Dòng ✗ không hủy dòng ✓ khác. Kiểm tra resolved_paths nếu có. "
        "Không gán nhãn điện thoại chỉ vì có chuỗi số trong mã dài hơn, "
        "mã số thuế hoặc dòng đã hủy. So lại ngày tra cứu và danh sách miễn trừ. "
        "Không chép giá trị nhạy cảm vào báo cáo.",
    ),
    "restore_layers": Skill(
        "Tách hiệu lực của bản cha và bản con. Chỉ nối một chuỗi hợp lệ. "
        "Tại mốc yêu cầu, bắt đầu từ quyền gốc, áp dụng phụ lục theo thứ tự hiệu lực. "
        "Cấp thêm là phép hợp, thu hồi chỉ loại phạm vi được nêu. Chỉ thay toàn bộ khi có lệnh thay thế. "
        "Đối chiếu từng thư mục được yêu cầu với tập quyền cuối trước khi ghi.",
        "Kiểm ngày, bản bị chặn, danh sách sai checksum và quyền gốc còn hiệu lực sau cấp bổ sung.",
    ),
    "summarize_logs": Skill(
        "So ánh xạ theo giờ địa phương với lịch bàn giao, gia hạn và hủy.",
        "Kiểm bí danh và lịch miễn trừ. Giờ trống thô trong audit chưa trừ miễn trừ.",
    ),
}

_WRITERS_WITH_READBACK = frozenset({"restore_layers", "summarize_logs"})


def duplicate_field(instruction, keys):
    """A unique nested path array in a duplicate report specifies the group field."""
    if not re.search(r"trùng|duplicat", instruction, re.IGNORECASE):
        return None
    groups = [k for k in keys if re.search(r'"' + re.escape(k) + r'"\s*:\s*\[\s*\[\s*"', instruction)]
    return groups[0] if len(groups) == 1 else None


def complete_plan(writer, index, result):
    if writer not in SKILLS or index.get("partial") or index.get("errors") or not result.get("ok"):
        return False
    if writer == "classify_tree":
        return classification_complete(index, result)
    if writer == "select_versions":
        try:
            audit = json.loads((result.get("stdout") or "").partition("\n")[0])
        except ValueError:
            return False
        return isinstance(audit, dict) and audit.get("review_unparsed") == [] and bool(audit.get("selection"))
    return writer in _WRITERS_WITH_READBACK


READ_ONLY = frozenset({"view_image", "read_document", "read_table", "ocr_image"})


@dataclass
class VerifiedPlan:
    writer: str
    arguments: dict

    def tools(self, available):
        result = []
        for tool in available:
            name = tool["function"]["name"]
            if name in READ_ONLY:
                result.append(tool)
            elif name == self.writer:
                tool = deepcopy(tool)
                schema = tool["function"]["parameters"]
                schema["properties"]["revision_evidence"] = {
                    "type": "string",
                    "description": "Nguồn, sai lệch cụ thể và tham số cần sửa.",
                }
                schema["required"] = [*schema.get("required", []), "revision_evidence"]
                result.append(tool)
        return result

    def rejection(self, name, args):
        if name in READ_ONLY:
            return ""
        if name != self.writer:
            return "Đã xác minh trên đĩa. Chỉ sửa qua " + self.writer
        if not isinstance(args, dict):
            return "Cần một kế hoạch hợp lệ."
        reason = args.get("revision_evidence")
        changes = {k: v for k, v in args.items() if k != "revision_evidence"}
        if not isinstance(reason, str) or not reason.strip() or changes == self.arguments:
            return "Giữ kết quả đã kiểm. Chỉ sửa nếu có bằng chứng cụ thể và tham số thay đổi."
        if args.get("script") or ("base" in args and self.writer != "restore_layers"):
            return "Không chạy script hoặc chuyển loại thao tác trên kết quả đã kiểm."
        if self.writer == "select_versions" and not _preserves_cutoff_dates(self.arguments, args):
            return "Giữ mỗi mốc chốt đã áp dụng hoặc dùng ngày sớm hơn, theo định dạng YYYY-MM-DD."
        return ""


def _preserves_cutoff_dates(previous: dict, revision: dict) -> bool:
    try:
        original = version_cutoff_dates(previous.get("cutoffs", {}))
        proposed = version_cutoff_dates(revision.get("cutoffs"))
    except (TypeError, ValueError):
        return False
    return original.keys() <= proposed.keys() and all(
        proposed[group] <= cutoff for group, cutoff in original.items()
    )
