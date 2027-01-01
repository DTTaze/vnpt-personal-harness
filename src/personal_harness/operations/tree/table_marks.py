"""Extract evidence from the rightmost checkbox column of ruled document scans."""

MARK_PROGRAM = r'''
def mark_matrix(rows):
    """Read isolated boxed/circled marks on aligned rows, ignoring the grid itself."""
    if not rows or len(rows[0]) > 2400 or len(rows) > 2400 or sum(row.count(0) for row in rows) > 350000:
        return []
    return _aligned_matrix_marks(_matrix_mark_candidates(rows))


def _matrix_mark_candidates(rows):
    candidates = []
    visited = set()
    for row_index, row in enumerate(rows):
        for ink_run in re.finditer(rb'[\x00-\x88]{4,36}', row):
            seed = (ink_run.start(), row_index)
            if seed in visited:
                continue
            if len(visited) > 200000:
                return []
            component = _visit_dark_component(rows, seed, visited)
            if component is None:
                return []
            if mark := _boxed_matrix_mark(rows, component):
                candidates.append(mark)
    return candidates


def _visit_dark_component(rows, seed, visited):
    width, height = len(rows[0]), len(rows)
    pending = [seed]
    component = set()
    while pending:
        pixel = pending.pop()
        column, row_index = pixel
        if (pixel in visited or not (0 <= column < width and 0 <= row_index < height)
                or rows[row_index][column] > 136):
            continue
        visited.add(pixel)
        component.add(pixel)
        if len(component) > 80000:
            return None
        pending.extend(((column + 1, row_index), (column - 1, row_index),
                        (column, row_index - 1), (column, row_index + 1),
                        (column - 1, row_index + 1), (column + 1, row_index + 1),
                        (column - 1, row_index - 1), (column + 1, row_index - 1)))
    return component


def _boxed_matrix_mark(rows, component):
    if not 28 <= len(component) <= 500:
        return None
    columns, row_indices = zip(*component)
    box_left, box_top = min(columns), min(row_indices)
    box_right, box_bottom = max(columns), max(row_indices)
    box_width, box_height = box_right - box_left + 1, box_bottom - box_top + 1
    if not 13 <= box_height <= 40 or not .9 <= box_width / box_height <= 1.1:
        return None
    boundary_pixels = sum(column in (box_left, box_right) or row in (box_top, box_bottom)
                          for column, row in component)
    if boundary_pixels < box_width * .45:
        return None

    def count_ink(left, top, right, bottom):
        scan_rows = range(box_top + round(box_height * top), box_top + round(box_height * bottom))
        scan_columns = range(box_left + round(box_width * left), box_left + round(box_width * right))
        return sum(rows[row][column] < 145 for row in scan_rows for column in scan_columns)

    upper_left_ink = count_ink(.21, .21, .45, .43)
    upper_right_ink = count_ink(.55, .21, .79, .46)
    if upper_right_ink < 2 or count_ink(.25, .45, .55, .70) < 2:
        return None
    sign = '-' if upper_left_ink >= max(2, upper_right_ink * .35) else '+'
    return box_top + box_height // 2, box_left + box_width // 2, sign


def _aligned_matrix_marks(candidates):
    image_rows = []
    for row_center, column_center, sign in sorted(candidates):
        if not image_rows or row_center - image_rows[-1][0][0] > 4:
            image_rows.append([])
        image_rows[-1].append((row_center, column_center, sign))
    groups = {}
    for row_marks in image_rows:
        ordered_marks = sorted(row_marks, key=lambda mark: mark[1])
        columns = tuple(column for _, column, _ in ordered_marks)
        aligned_columns = next((previous for previous in groups if len(previous) == len(columns)
                                and all(abs(left - right) <= 4 for left, right in zip(previous, columns))), columns)
        groups.setdefault(aligned_columns, []).append(''.join(sign for _, _, sign in ordered_marks))
    return max((matrix for matrix in groups.values() if len(matrix) >= 2),
               key=lambda matrix: len(matrix) * len(matrix[0]), default=[])


def read_matrix(path):
    return mark_matrix(_read_grayscale_rows(path, '2200x2200>'))


def _read_grayscale_rows(path, maximum_size):
    raw = subprocess.run(['convert', str(path), '-resize', maximum_size, '-depth', '8', 'pgm:-'],
                         timeout=4, capture_output=True, check=True).stdout
    header = re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\s', raw)
    if header:
        width, height = map(int, header.groups())
        pixels = raw[header.end():]
        if width > 0 and height > 0 and len(pixels) == width * height:
            return [pixels[offset:offset + width] for offset in range(0, len(pixels), width)]
    return []


def checkbox_rows(rows):
    width = len(rows[0])
    line = re.compile(rb'[\x00-\xca]{%d,}' % max(50, width // 2))
    rules = []
    for row_index, row in enumerate(rows):
        match = line.search(row)
        if match and (not rules or row_index - rules[-1][0] > 4):
            rules.append((row_index, match.start(), match.end()))
    results = []
    for (top, left, right), (bottom, bottom_left, bottom_right) in zip(rules, rules[1:]):
        height = bottom - top
        if height < 12 or height > width // 5 or abs(left - bottom_left) + abs(right - bottom_right) > 8:
            continue
        interior = rows[top + 3:bottom - 2]
        borders = [column for column in range(right - width // 4, right)
                   if sum(row[column] < 205 for row in interior) > len(interior) * .85]
        # A two-column table without a checkbox still carries a field label.
        if not borders or right - borders[-1] > 5:
            results.append((top, bottom, left, right, 'plain'))
            continue
        checkbox_left = max((column for column in borders if column < right - 12), default=right)
        if not height * .45 < right - checkbox_left < height * 6:
            results.append((top, bottom, left, right, 'plain'))
            continue
        ink = [(column, row_index) for row_index, row in enumerate(interior)
               for column in range(checkbox_left + 3, right - 3) if row[column] < 135]
        if not ink:
            continue
        ink_columns, ink_rows = zip(*ink)
        ink_left, ink_top = min(ink_columns), min(ink_rows)
        ink_width, ink_height = max(ink_columns) - ink_left + 1, max(ink_rows) - ink_top + 1
        if not .78 <= ink_width / ink_height <= 1.24 or not 9 <= ink_height <= height * .85:
            continue
        points = [((column - ink_left + .5) / ink_width, (row - ink_top + .5) / ink_height)
                  for column, row in ink]
        boundary_pixels = sum(x < .14 or x > .86 or y < .14 or y > .86 for x, y in points)
        if boundary_pixels < ink_width * 1.3:
            continue
        upper_left_ink = sum(.2 < x < .44 and .2 < y < .41 for x, y in points)
        upper_right_ink = sum(.55 < x < .83 and .18 < y < .47 for x, y in points)
        middle_ink = sum(.2 < x < .48 and .43 < y < .77 for x, y in points)
        if upper_right_ink and middle_ink:
            mark = 'cross' if upper_left_ink >= max(2, .25 * upper_right_ink) else 'tick'
            results.append((top, bottom, left, checkbox_left, mark))
    return results


def read_marked_rows(path, *, include_cross_text=False):
    rows = _read_grayscale_rows(path, '1700x1300>')
    if not rows:
        return []
    result = []
    for top, bottom, left, right, mark in checkbox_rows(rows)[:15]:
        if mark == 'cross' and not include_cross_text:
            result.append([mark, ''])
            continue
        # Strip the grid without erasing strokes that occupy only part of the row.
        crop = [bytearray(row[left + 4:right - 3]) for row in rows[top + 4:bottom - 3]]
        crop_width = len(crop[0])
        for column in range(crop_width):
            if sum(row[column] < 195 for row in crop) > .92 * len(crop):
                for row in crop:
                    row[column] = 255
        padding = b'\xff' * (8 * crop_width)
        pgm = b'P5\n%d %d\n255\n' % (crop_width, len(crop) + 16) + padding + b''.join(crop) + padding
        text = execute(['tesseract', 'stdin', 'stdout', '-l', 'vie+eng', '--psm', '7'],
                       stdin=pgm, timeout=3).strip()
        result.append([mark, text])
    return result
'''
