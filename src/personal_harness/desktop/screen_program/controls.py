"""Locate controls by visible geometry and text."""

SOURCE = r'''def color_runs(rgb, width, y):
    line = rgb[3 * y * width:3 * (y + 1) * width]
    right = 0
    for color, pixels in groupby(zip(line[::3], line[1::3], line[2::3])):
        left, right = right, right + sum(1 for _ in pixels)
        yield left, right, color


def pixel_color(rgb, width, x, y):
    offset = 3 * (y * width + x)
    return tuple(rgb[offset:offset + 3])


def filled_control_boxes(rgb, width, height, *, start_y=86):
    """Locate small solid-color rectangles that may contain light button text."""
    candidates = []
    for y in range(start_y, height - 26, 4):
        for left, right, color in color_runs(rgb, width, y):
            if not (37 <= right - left <= 275 and min(color) <= 175 and max(color) - min(color) >= 48):
                continue
            inner_left, inner_right = left + 5, right - 6
            top = bottom = y
            def solid_edges(row):
                return all(pixel_color(rgb, width, x, row) == color for x in (inner_left, inner_right))

            while top > 85 and y - top < 52 and solid_edges(top - 1):
                top -= 1
            while bottom < height - 27 and bottom - y < 52 and solid_edges(bottom + 1):
                bottom += 1
            if top > 87 and 16 <= bottom - top + 1 <= 48:
                outside = [probe for probe in (left - 4, right + 3) if 0 <= probe < width]
                if sum(any(pixel_color(rgb, width, probe, row) == color for probe in outside)
                       for row in (top + 4, (top + bottom) // 2, bottom - 4)) < 2:
                    candidates.append((left, top, right, bottom + 1, color))

    boxes = []
    for box in sorted(candidates, key=lambda item: item[2] - item[0], reverse=True):
        left, top, right, bottom, _ = box
        x, y = (left + right) // 2, (top + bottom) // 2
        if not any(x0 <= x < x1 and y0 <= y < y1 for x0, y0, x1, y1, _ in boxes):
            boxes.append(box)
    return sorted(boxes, key=lambda item: (item[1], item[0]))[:8]


def outlined_control_boxes(rgb, width, height, *, start_y=87, max_height=48, min_width=35,
                           end_y=None, max_edge=218):
    """Locate light controls bounded by a short rectangular border."""
    def color_at(x, y):
        return pixel_color(rgb, width, x, y)

    boxes = []
    for top in range(start_y, min(end_y if end_y is not None else height, height - 42)):
        for left, right, edge in color_runs(rgb, width, top):
            if not (min_width <= right - left <= 620 and 95 <= min(edge) <= max_edge and max(edge) - min(edge) <= 65):
                continue
            x = (left + right) // 2
            background = color_at(left + 6, top + 4)
            if min(background) < 226 or color_at(x, top - 2) == edge:
                continue
            bottom = next((row for row in range(top + 14, min(height - 26, top + max_height + 1))
                           if all(color_at(probe, row) == edge for probe in (left + 6, x, right - 7))), None)
            if bottom is None or color_at(x, bottom + 2) == edge:
                continue
            middle = (top + bottom) // 2
            inset = min(8, (bottom - top) // 3)
            probes = (top + inset, middle, bottom - inset)
            start = next((start for start in range(max(0, left - 8), left + 1)
                          if all(color_at(start, row) == edge for row in probes)), None)
            end = next((end for end in range(min(width - 1, right + 7), right - 2, -1)
                        if all(color_at(end, row) == edge for row in probes)), None)
            if start is None or end is None:
                continue
            # Adjacent parallel strokes usually belong to a table cell border.
            if ((start > 1 and color_at(start - 2, middle) == edge)
                    or (end + 2 < width and color_at(end + 2, middle) == edge)):
                continue
            boxes.append((start, top, end + 1, bottom + 1, background))
            if len(boxes) == 24:
                return boxes
    return boxes


def control_bitmap(rgb, width, box):
    left, top, right, bottom, color = box
    padding = 10
    image_width = (right - left - 8) * 2 + padding * 2
    white = b'\xff' * image_width
    rows = [white] * padding
    for y in range(top + 3, bottom - 3):
        line = bytearray(b'\xff' * padding)
        for x in range(left + 4, right - 4):
            offset = 3 * (y * width + x)
            contrast = max(abs(value - background) for value, background in zip(rgb[offset:offset + 3], color))
            line.extend([255 - min(255, contrast * 2)] * 2)
        line.extend(b'\xff' * padding)
        rows.extend((bytes(line), bytes(line)))
    rows.extend([white] * padding)
    return f'P5\n{image_width} {len(rows)}\n255\n'.encode('ascii') + b''.join(rows)


def visible_controls(png, language, *, start_y=None, field_height=48, small_buttons=False):
    try:
        pixels = screen_pixels(png)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    if not pixels:
        return []
    rgb, width, height = pixels
    command = ['tesseract', 'stdin', 'stdout', '-l', language, '--psm', '7']
    deadline = time.monotonic() + 3
    can_read = bool(shutil.which('tesseract'))
    controls = []
    filled = filled_control_boxes(rgb, width, height, start_y=86 if start_y is None else start_y)
    outlined = outlined_control_boxes(rgb, width, height, start_y=87 if start_y is None else start_y,
                                       max_height=field_height, min_width=26 if small_buttons else 35)
    for box in [*filled, *outlined]:
        left, top, right, bottom, background = box
        control = {'center': [(left + right) // 2, (top + bottom) // 2],
                   'bounds': [left, top, right, bottom],
                   'kind': 'button' if max(background) - min(background) >= 48 or min(background) < 252 else 'field'}
        if can_read and (not small_buttons or control['kind'] == 'button') and (remaining := deadline - time.monotonic()) > 0.3:
            try:
                text = execute(command, timeout=min(1.2, remaining), stdin=control_bitmap(rgb, width, box))
                if text.strip():
                    control['text'] = ' '.join(text.split())[:100]
            except (ReadError, OSError, subprocess.TimeoutExpired):
                pass
        controls.append(control)
    return controls


def control_matches(png, action, language, deadline):
    controls = visible_controls(png, language)
    region = action.get('region')
    text = action['text']
    if action['type'] == 'click_control':
        if region:
            x, y, width, height = region
            controls = [item for item in controls if x <= item['center'][0] < x + width and y <= item['center'][1] < y + height]
        wanted = ' '.join(screen_tokens(text))
        candidates = [(' '.join(screen_tokens(item.get('text', ''))), item)
                      for item in controls if item['kind'] == 'button' and item.get('text')]
        exact = [item for label, item in candidates if label == wanted]
        if exact:
            return exact
        counted = [item for _, item in candidates
                   if (match := re.fullmatch(r'(.+?)\s*[(\[{]\s*\d{1,4}\s*[)\]}]', item['text']))
                   and ' '.join(screen_tokens(match[1])) == wanted]
        if counted or len(wanted) < 9 or any(char.isdigit() for char in wanted):
            return counted
        return [item for label, item in candidates if single_character_error(label, wanted)]

    labels = find_screen_labels(png, text, language, region, deadline)
    matches = []
    for label in labels:
        x, y = label['center']
        fields = [item for item in controls if item['kind'] == 'field'
                  and 5 <= item['bounds'][0] - x <= 360 and item['bounds'][1] <= y < item['bounds'][3]]
        if fields:
            matches.append({**min(fields, key=lambda item: item['bounds'][0]), 'text': label['text']})
            continue
        stacked = [item for item in controls if item['kind'] == 'field'
                   and 0 <= x - item['bounds'][0] <= 90 and 3 <= item['bounds'][1] - y <= 25]
        if len(stacked) == 1:
            matches.append({**stacked[0], 'text': label['text']})
    if not matches and len(labels) == 1 and screen_tokens(labels[0]['text']) == screen_tokens(text):
        label, = labels
        x, y = label['center']
        if data := screen_pixels(png):
            boxes = outlined_control_boxes(*data, start_y=max(87, y - 30), end_y=y,
                                          min_width=60, max_edge=235)
            matches = [{'text': label['text'], 'kind': 'field', 'bounds': [left, top, right, bottom],
                        'center': [(left + right) // 2, (top + bottom) // 2]}
                       for left, top, right, bottom, _ in boxes
                       if top <= y < bottom and 5 <= left - x <= 360]
    return matches


def popup_labels(matches, previous):
    """Exclude the same labels already visible before the selection menu opened."""
    return [match for match in matches if not any(
        abs(match['center'][0] - label['center'][0]) <= 12
        and abs(match['center'][1] - label['center'][1]) <= 6 for label in previous
    )]


def move_focus_into_field(png, point, *, native_select=False):
    if data := screen_pixels(png):
        return nearby_text_field(*data, *point, native_select=native_select)
    return None


'''
