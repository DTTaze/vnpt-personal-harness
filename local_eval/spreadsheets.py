"""Host rubric for public tasks that deliver Excel workbooks."""

from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
import subprocess
from zipfile import BadZipFile

from inventory import SnapshotError


GROUP = 'spreadsheets'
PAYROLL = 'bang-cong-luong'
OUTPUT = Path('app/output')
ATTENDANCE = Path('app/files/cham_cong.xlsx')
TASKS = {f'd2.{family}.s{variant}': family
         for family in ('dien-gia-tri', 'tach-thanh-dong', 'max-theo-nhom', 'cong-theo-thang', PAYROLL)
         for variant in ('0100', '0101')}
PAYROLL_HEADERS = ('Mã NV', 'Lương theo công', 'Làm thêm', 'Phụ cấp', 'Khấu trừ', 'Thực lĩnh')
CALC_IMAGE = 'vnptaihackathon/track2-env-base@sha256:3737df3e0e3b27601753ce36c12c8a294d7f513aca2f153b4983cfc2410f2c41'


@dataclass(frozen=True)
class Sheet:
    cells: dict
    merges: frozenset


def output_path(task):
    return OUTPUT / ('bang_luong.xlsx' if TASKS[task] == PAYROLL else 'data.xlsx')


def read_workbook(source, *, data_only=False):
    # Keep the optional host dependency out of the submission and other scoring groups.
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError as error:
        raise SnapshotError('Cần cài openpyxl trên host để chấm XLSX.') from error
    try:
        workbook = load_workbook(source, data_only=data_only, keep_links=False)
        try:
            sheets = {}
            for name in workbook.sheetnames:
                sheet = workbook[name]
                # A chart sheet still occupies a tab, including when it is first.
                sheets[name] = Sheet(
                    {(cell.row, cell.column): (cell.data_type, cell.value)
                     for cell in sheet._cells.values() if cell.value is not None},
                    frozenset(str(area) for area in sheet.merged_cells.ranges),
                ) if hasattr(sheet, 'merged_cells') else Sheet({}, frozenset())
            return sheets
        finally:
            workbook.close()
    except (BadZipFile, SyntaxError, InvalidFileException, IndexError) as error:
        raise ValueError('Tệp XLSX không hợp lệ.') from error


def recalculate(path):
    # Pass only the workbook on stdin. Calc has no task, key or host mounts.
    command = [
        'docker', 'run', '--rm', '--pull=never', '-i', '--network=none', '--read-only',
        '--tmpfs', '/tmp:rw,size=128m', '--user', '65534:65534', '--cap-drop=ALL',
        '--security-opt', 'no-new-privileges', '--env', 'HOME=/tmp', '--entrypoint', 'sh', CALC_IMAGE,
        '-c', 'cat > /tmp/input.xlsx && mkdir /tmp/result && '
        'timeout 30s soffice -env:UserInstallation=file:///tmp/profile --headless '
        '--convert-to "xlsx:Calc MS Excel 2007 XML" --outdir /tmp/result /tmp/input.xlsx >&2 '
        '&& cat /tmp/result/input.xlsx',
    ]
    try:
        result = subprocess.run(command, input=path.read_bytes(), capture_output=True, timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SnapshotError('Không chạy được LibreOffice cách ly để tính lại công thức.') from error
    if result.returncode or not result.stdout:
        raise SnapshotError(f'LibreOffice cách ly không xuất được workbook (mã {result.returncode}).')
    return read_workbook(BytesIO(result.stdout), data_only=True)


def edit_area(task, expected):
    family = TASKS[task]
    if family == 'dien-gia-tri':
        return 'Bảng điểm', range(2, max(r for r, c in expected['Bảng điểm'].cells if c == 1) + 1), range(4, 7)
    if family == 'tach-thanh-dong':
        return 'Kết quả', range(1, max(r for r, c in expected['Kết quả'].cells) + 1), range(1, 3)
    if family == 'max-theo-nhom':
        return 'Doanh thu', range(2, max(r for r, c in expected['Doanh thu'].cells if c == 1) + 1), range(5, 6)
    last_row = 8 if task.endswith('s0100') else 7
    return 'Sổ chi', range(2, last_row + 1), range(3, 7)


def workbook_diff(path, task, expected):
    actual = read_workbook(path)
    if actual.keys() != expected.keys():
        return {'missing_sheets': sorted(expected.keys() - actual.keys()),
                'unexpected_sheets': sorted(actual.keys() - expected.keys())}
    sheet, rows, columns = edit_area(task, expected)
    formulas = [position for position, (kind, _) in actual[sheet].cells.items()
                if kind == 'f' and position[0] in rows and position[1] in columns]
    if formulas:
        updated = recalculate(path)[sheet].cells
        for position in formulas:
            cell = updated.get(position)
            if cell is None or cell == ('s', ''):
                actual[sheet].cells.pop(position)
            else:
                actual[sheet].cells[position] = cell
    differences = {}
    for title, reference in expected.items():
        candidate = actual[title]
        cells = [f'R{r}C{c}' for r, c in sorted(reference.cells.keys() | candidate.cells.keys())
                 if reference.cells.get((r, c)) != candidate.cells.get((r, c))]
        if cells or reference.merges != candidate.merges:
            differences[title] = {'different_cell_count': len(cells), 'cells': cells[:30],
                                  'merged_ranges_match': reference.merges == candidate.merges}
    return {'sheets': differences} if differences else {}


def payroll(path):
    workbook = read_workbook(path, data_only=True)
    if not workbook:
        raise ValueError('Thiếu sheet bảng lương.')
    sheet = next(iter(workbook.values()))
    cells = sheet.cells
    original = next(iter(read_workbook(path).values()))
    if any(kind == 'f' and position not in cells for position, (kind, _) in original.cells.items()):
        raise ValueError('Bảng lương có công thức chưa lưu giá trị đã tính.')
    last_row = max((row for row, _ in cells), default=0)
    if tuple(cells.get((1, col)) for col in range(1, 7)) != tuple(('s', label) for label in PAYROLL_HEADERS):
        raise ValueError('Tiêu đề bảng lương sai hoặc thiếu cột.')
    if sheet.merges or any(col > 6 for _, col in cells):
        raise ValueError('Sheet bảng lương có ô gộp hoặc cột ngoài yêu cầu.')
    if last_row < 2 or len(cells) != last_row * 6:
        raise ValueError('Bảng lương thiếu dòng hoặc ô giá trị đã tính.')
    result = {}
    for row in range(2, last_row + 1):
        kind, code = cells[row, 1]
        if kind != 's' or not code.strip() or code in result:
            raise ValueError(f'Mã NV thiếu, sai kiểu hoặc trùng ở dòng {row}.')
        money = tuple(cells[row, col] for col in range(2, 7))
        if any(kind != 'n' or type(value) not in (int, float) or not float(value).is_integer()
               for kind, value in money):
            raise ValueError(f'Các khoản tiền ở dòng {row} phải là số nguyên đồng.')
        result[code] = tuple(value for _, value in money)
    return result


def read_reference(path, task):
    if TASKS[task] == PAYROLL:
        return payroll(path)
    workbook = read_workbook(path)
    edit_area(task, workbook)
    return workbook


def compare(path, task, expected):
    if TASKS[task] != PAYROLL:
        return workbook_diff(path, task, expected)
    actual = payroll(path)
    employees = sorted(code for code in actual.keys() | expected.keys() if actual.get(code) != expected.get(code))
    return {'employee_ids': employees} if employees else {}
