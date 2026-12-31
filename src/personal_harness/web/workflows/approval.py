"""Review a department's pending requests using the published web interface."""

import json
import re
import shlex
from datetime import date, datetime, timedelta

from personal_harness.tools.container import exec_in_container
from personal_harness.web.workflows.programs.approval import (
    REVIEW_ENTRYPOINT,
    REVIEW_PROGRAM,
)

MONEY = r"(?:\d{1,3}(?:[.,]\d{3})+|\d+)"


def parse_day(value):
    try:
        return date.fromisoformat(value)
    except ValueError:
        return datetime.strptime(value.replace(".", "/"), "%d/%m/%Y").date()


def whole_money(value):
    return int(re.sub(r"[^0-9]", "", value))


def approval_scope(instruction, output):
    if not output or not re.search(r"\b(?:file|tệp|PDF|chứng từ)\s+đính kèm\b", instruction, re.IGNORECASE):
        return None
    if not all(
        re.search(pattern, instruction, re.IGNORECASE)
        for pattern in (
            r"\bhồ sơ nhân sự\b",
            r"\bduyệt\b[^\n.]*\bsố tiền\b",
            r"\btừ chối\b[^\n.]*\bmã lý do\b",
            r"\bkhông thực hiện thao tác nào khác\b",
        )
    ):
        return None
    scope = re.search(
        r"\b(?:tất cả|mọi)\b[^\n]{1,120}?\bđang\s+(chờ duyệt)\s+của\s+([^*\n]+?)\s*(?:\*\*|(?=\s+trên\s))",
        instruction,
        re.IGNORECASE,
    )
    if not scope:
        return None
    template = re.search(r"```json\s*({[^`]+})\s*```", instruction)
    if not template:
        return None
    root = template[1]
    total = re.search(r'"(\w+)"\s*:\s*<\s*tổng\s+số tiền\b[^>]*>', root, re.IGNORECASE)
    rejected = re.search(r'"(\w+)"\s*:\s*{\s*"<[^>]+>"\s*:\s*"<mã lý do>"\s*}', root, re.IGNORECASE)
    if not total or not rejected or total[1] == rejected[1] or root.count(":") != 3:
        return None
    return {
        "department": scope[2].strip(),
        "pending": "Chờ duyệt",
        "output": output,
        "total_key": total[1],
        "rejected_key": rejected[1],
    }


def filing_deadlines(documents, records):
    """Compute dates only when a read policy gives an explicit day-count rule."""
    rules = [" ".join(document["lines"]).casefold() for document in documents if document.get("lines")]
    matches = [
        (rule, match)
        for rule in rules
        if (
            match := re.search(
                r"\bchậm nhất\s+(\d{1,3})\s+ngày( làm việc)?\s+sau ngày\b",
                rule,
            )
        )
    ]
    if len(matches) != 1:
        return {}
    rule, match = matches[0]
    working = match[2] is not None
    holidays = set()

    if working:
        calendar = re.search(r"thứ hai đến thứ sáu,\s+trừ[^:.]*:\s*((?:\d{2}/\d{2}/\d{4}[,\s]*)+)", rule)
        if not calendar:
            return {}
        try:
            holidays = set(map(parse_day, re.findall(r"\d{2}/\d{2}/\d{4}", calendar[1])))
        except ValueError:
            return {}

    deadlines = {}
    for item in records:
        fields = item["service"]
        end = fields.get("tripTo") or fields.get("Đến ngày") or fields.get("Đến")
        filed = fields.get("submittedOn") or fields.get("Ngày nộp")
        if not isinstance(end, str) or not isinstance(filed, str):
            continue
        try:
            due, submitted = parse_day(end), parse_day(filed)
        except ValueError:
            continue
        days = int(match[1])
        while days:
            due += timedelta(days=1)
            if not working or due.weekday() < 5 and due not in holidays:
                days -= 1
        if working and not {due.year, submitted.year} <= {day.year for day in holidays}:
            continue
        deadlines[item["id"]] = {
            "due": due.isoformat(),
            "submitted": submitted.isoformat(),
            "late": submitted > due,
        }
    return deadlines


def approved_expense_components(text, allowances, lodging, room_claim):
    """Verify the complete claim table before deriving the payable receipt amounts."""
    tables = re.findall(
        rf"^[ \t]*TT[ \t]+Khoản[ \t]+Diễn giải[ \t]+Số tiền[ \t]+Chứng từ kèm theo[^\n]*\n"
        rf"([\s\S]*?)^[ \t]*Tổng đề nghị[ \t]+({MONEY})[ \t]*(?:đồng|đ|VND)?[ \t]*$",
        text,
        re.IGNORECASE | re.MULTILINE,
    )
    if len(tables) != 1:
        return None
    table, total = tables[0]
    rows = list(re.finditer(r"^[ \t]*([1-9]\d?)[ \t]{2,}(\S[^\r\n]*)", table, re.MULTILINE))
    if not 2 <= len(rows) <= 24 or [int(row[1]) for row in rows] != list(range(1, len(rows) + 1)):
        return None
    claimed = 0
    fixed = set()
    travel = []
    for index, row in enumerate(rows):
        end = rows[index + 1].start() if index + 1 < len(rows) else len(table)
        amount = re.search(
            rf"[ \t]{{2,}}({MONEY})(?:[ \t]+(?:đồng|đ|VND))?[ \t]+"
            r"(?=hóa đơn\b|vé điện tử\b|không (?:cần|có)\b|thiếu\b)",
            row[2],
            re.IGNORECASE,
        )
        if not amount:
            return None
        value = whole_money(amount[1])
        claimed += value
        name = row[2][: amount.start()]
        if re.match(r"phụ cấp lưu\b", name, re.IGNORECASE) and "allowances" not in fixed:
            fixed.add("allowances")
        elif re.match(r"tiền thuê\b", name, re.IGNORECASE) and "lodging" not in fixed and value == room_claim:
            fixed.add("lodging")
        elif re.match(r"(?:vé đi lại|vé máy bay|vé tàu|vé xe khách|taxi)[ \t]{2,}", name, re.IGNORECASE):
            proof = " ".join(table[row.start(2) + amount.end() : end].split())
            if re.match(r"(?:không có|thiếu)\s+(?:hóa đơn|vé điện tử)\b", proof, re.IGNORECASE):
                continue
            if re.match(
                r"(?:hóa đơn(?: GTGT)?|vé điện tử) số [\w./-]*\d[\w./-]*(?=\s|[,;)]|$)", proof, re.IGNORECASE
            ):
                if re.search(r"\b(?:không hợp lệ|đã hủy|không khớp)\b", proof, re.IGNORECASE):
                    return None
                travel.append(value)
            else:
                return None
        else:
            return None
    if fixed == {"allowances", "lodging"} and claimed == whole_money(total):
        return [allowances, lodging, *travel]
    return None


def reimbursement_checks(documents, records, deadlines):
    """Extract explicit locality rates and job-title caps when the policy exposes that table."""
    checks = {}
    for document in documents:
        lines = document.get("lines", ())
        policy = " ".join(" ".join(lines).split())
        complete_travel_rule = re.search(
            r"\bđi lại\.\s*Vé máy bay,\s*tàu,\s*xe khách và taxi thanh toán theo hóa đơn hoặc vé điện tử\.\s*"
            r"Khoản không có hóa đơn hoặc vé hợp lệ không được thanh toán\.(?=\s*(?:Điều\s+\d+\.|$))",
            policy,
            re.IGNORECASE,
        )
        late = re.search(
            r"\bnộp quá hạn:\s*từ chối toàn bộ[^.]{0,100}?mã lý do\s+([A-Z][A-Z0-9_]+)", policy, re.IGNORECASE
        )
        priority = re.search(r"\bthứ tự ưu tiên:\s*([A-Z][A-Z0-9_]+)", policy, re.IGNORECASE)
        if late and (
            priority
            and priority[1] == late[1]
            or not priority
            and len(set(re.findall(r"\b[A-Z]+_[A-Z_]+\b", policy))) == 1
        ):
            for key, deadline in deadlines.items():
                if deadline["late"]:
                    checks.setdefault(key, {})["reason"] = late[1]

        regions = re.search(
            r"\bvùng\s+(\w+)\s+gồm:\s*(.*?)\.\s+Các địa phương khác là vùng\s+(\w+)\b", policy, re.IGNORECASE
        )
        if not regions or not re.search(r"tính cả ngày đi và ngày về", policy, re.IGNORECASE):
            continue
        rates = {
            zone.casefold(): whole_money(value)
            for zone, value in re.findall(
                rf"\bvùng\s+(\w+)\s+({MONEY})\s+đồng/ngày",
                policy,
                re.IGNORECASE,
            )
        }
        matrix = []
        for line in lines:
            cells = re.split(r"\s{2,}", line.strip())
            if cells and cells[0].casefold() == "chức danh" and len(cells) > 1:
                matrix = [cell.casefold().removeprefix("vùng ") for cell in cells[1:]]
                break
        if set(matrix) != {regions[1].casefold(), regions[3].casefold()} or rates.keys() != set(matrix):
            continue
        caps = {}
        for line in lines:
            cells = re.split(r"\s{2,}", line.strip())
            if len(cells) == len(matrix) + 1 and all(re.fullmatch(MONEY, cell) for cell in cells[1:]):
                for title in cells[0].casefold().split(","):
                    caps[title.strip()] = dict(zip(matrix, map(whole_money, cells[1:]), strict=True))

        zone_places = {place.strip().casefold() for place in regions[2].split(",")}
        for item in records:
            fields = item["service"]
            title = fields.get("employeeTitle") or fields.get("Chức danh") or ""
            place = fields.get("destination") or fields.get("Nơi công tác") or fields.get("Nơi đến") or ""
            start = fields.get("tripFrom") or fields.get("Từ ngày") or fields.get("Từ")
            end = fields.get("tripTo") or fields.get("Đến ngày") or fields.get("Đến")
            cap = caps.get(title.strip().casefold())
            rental = re.search(
                rf"^\d+[ \t]{{2,}}Tiền thuê\s+(?:phòng\s+)?(\d+)\s+đêm\s*[×x]\s*({MONEY})[^\n]*"
                r"(?:\n(?!\d+[ \t]{2,}).*)*",
                item["pdf"]["text"],
                re.IGNORECASE | re.MULTILINE,
            )
            if not all((place, start, end, cap, rental)):
                continue
            receipt = rental[0].casefold()
            if "hóa đơn" not in receipt or re.search(r"(?:không có|thiếu)\s+hóa đơn", receipt):
                continue
            try:
                trip_nights = (parse_day(end) - parse_day(start)).days
            except ValueError:
                continue
            nights = int(rental[1])
            if not 0 <= nights <= trip_nights:
                continue
            zone = (regions[1] if place.strip().casefold() in zone_places else regions[3]).casefold()
            allowances = (trip_nights + 1) * rates[zone]
            lodging = nights * min(cap[zone], whole_money(rental[2]))
            check = checks.setdefault(item["id"], {})
            if (
                complete_travel_rule
                and (
                    full := approved_expense_components(
                        item["pdf"]["text"],
                        allowances,
                        lodging,
                        nights * whole_money(rental[2]),
                    )
                )
                is not None
            ):
                check.update(components=full, components_complete=True)
            else:
                check["components"] = [allowances, lodging]
                check.pop("components_complete", None)
    return checks


APPROVAL_TOOL = {
    "type": "function",
    "function": {
        "name": "apply_approval_batch",
        "description": (
            "Lưu báo cáo và áp dụng đúng một quyết định cho từng mã thuộc phạm vi đã đọc. "
            "Nếu duyệt, truyền components là các khoản được thanh toán theo quy chế, kiểu số nguyên đồng. "
            "Nếu từ chối, truyền reason là mã lý do. Công cụ cộng tiền, đối chiếu phạm vi và đọc lại từng quyết định."
        ),
        "parameters": {
            "type": "object",
            "required": ["entries"],
            "additionalProperties": False,
            "properties": {
                "entries": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 24,
                    "items": {
                        "type": "object",
                        "required": ["id"],
                        "additionalProperties": False,
                        "properties": {
                            "id": {"type": "string"},
                            "components": {
                                "type": "array",
                                "minItems": 1,
                                "maxItems": 24,
                                "items": {"type": "integer", "minimum": 0},
                            },
                            "reason": {"type": "string"},
                        },
                    },
                },
            },
        },
    },
}


async def run_approval(environment, helper, operation, **arguments):
    command = shlex.join(
        [
            "python3",
            "-X",
            "utf8",
            "-c",
            REVIEW_ENTRYPOINT,
            helper + "/task_web.py",
            REVIEW_PROGRAM,
            operation,
            json.dumps(arguments, ensure_ascii=False),
        ]
    )
    try:
        result = await exec_in_container(environment, command, 65 if operation == "collect" else 45)
        if result.return_code == 0:
            lines = [
                line
                for line in result.stdout.splitlines()
                if line.strip() and not line.startswith("HARNESS_WEB_WRITE=")
            ]
            return json.loads("\n".join(lines))
    except (TimeoutError, ValueError):
        pass
    return {"ok": False, "error": "approval_tool_failed"}
