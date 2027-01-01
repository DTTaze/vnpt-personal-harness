"""Identify labels and links from desktop captures."""

SOURCE = r'''def ruler_options(width, height):
    padding = RULER_PADDING
    ticks = []
    for x in range(0, width, 100):
        label_x = x + padding
        for y in (16, height + padding + 18):
            ticks.append(f'text {label_x - 5},{y} "{x}"')
        ticks.extend((f'line {label_x},27 {label_x},{padding - 1}',
                      f'line {label_x},{height + padding} {label_x},{height + padding + 8}'))
    for y in range(0, height, 50):
        label_y = y + padding
        ticks.extend((f'text 2,{label_y + 5} "{y}"',
                      f'line 29,{label_y} {padding - 1},{label_y}',
                      f'line {width + padding},{label_y} {width + padding + 8},{label_y}'))
    return ['-bordercolor', '#222222', '-border', str(padding), '-font', 'DejaVu-Sans', '-pointsize', '12',
            '-fill', 'white', '-stroke', 'white', '-strokewidth', '0.4', '-draw', ' '.join(ticks)]


def add_screen_rulers(path, destination, width, height):
    converter = shutil.which('magick') or shutil.which('convert')
    execute([converter, str(path), *ruler_options(width, height), str(destination)], timeout=10)


def screen_tokens(text):
    ascii_text = ''.join(char for char in unicodedata.normalize('NFD', text.casefold())
                         if not unicodedata.combining(char)).replace('đ', 'd')
    return re.findall(r'[^\W_]+', ascii_text)


def single_character_error(observed, expected):
    if len(observed) == len(expected):
        return sum(left != right for left, right in zip(observed, expected)) == 1
    if abs(len(observed) - len(expected)) != 1:
        return False
    short, long = sorted((observed, expected), key=len)
    index = next((index for index, char in enumerate(short) if long[index] != char), len(short))
    return short[index:] == long[index + 1:]


def screen_label_positions(tsv, query=None, *, allow_ocr_typo=False, max_labels=48, search_region=None,
                           include_bounds=False, whole_label=False, include_line_text=False, menu_edge=False):
    lines = {}
    for row in csv.DictReader(tsv.splitlines(), delimiter='\t', quoting=csv.QUOTE_NONE):
        word = row.get('text')
        if not word or float(row['conf']) < 25:
            continue
        key = (row['block_num'], row['par_num'], row['line_num'])
        x, y, width, height = (int(row[field]) for field in ('left', 'top', 'width', 'height'))
        lines.setdefault(key, []).append((word.strip(), x, y, x + width, y + height))
    labels = []
    near_labels = []
    wanted = screen_tokens(query) if query is not None else None
    term = ' '.join(wanted or ())
    allow_ocr_typo = (allow_ocr_typo and (len(term) >= 16 or len(term) >= 12 and len(wanted or ()) >= 2)
                      and not any(char.isdigit() for char in term))
    for words in lines.values():
        matches = [(words, labels)]
        if query is not None:
            matches = []
            located = [(token, word) for word in words for token in screen_tokens(word[0])]
            if whole_label and len(located) != len(wanted):
                continue
            if wanted:
                for index in range(len(located) - len(wanted) + 1):
                    window = located[index:index + len(wanted)]
                    observed = ' '.join(token for token, _ in window)
                    if observed == term:
                        matches.append((list(dict.fromkeys(word for _, word in window)), labels))
                    elif (allow_ocr_typo and single_character_error(observed, term)
                          or menu_edge and observed[:1] in ('i', 'l', '1') and observed[1:] == term):
                        matches.append((list(dict.fromkeys(word for _, word in window)), near_labels))
        for match, output in matches:
            x0 = min(word[1] for word in match)
            y0 = min(word[2] for word in match)
            x1 = max(word[3] for word in match)
            y1 = max(word[4] for word in match)
            center = [(x0 + x1) // 2, (y0 + y1) // 2]
            if search_region:
                x, y, width, height = search_region
                if not (x <= center[0] < x + width and y <= center[1] < y + height):
                    continue
            label = {'text': ' '.join(word[0] for word in match)[:140], 'center': center}
            if include_line_text and match != words:
                label['line_text'] = ' '.join(word[0] for word in words)[:140]
            if include_bounds:
                label['bounds'] = [x0, y0, x1, y1]
            output.append(label)
    if query is not None:
        return labels or near_labels
    if max_labels is not None and len(labels) > max_labels:
        labels.sort(key=lambda label: label['center'][1])
        if max_labels == 48:
            return labels[:32] + labels[-16:]
        return sample_desktop_labels(labels, max_labels)
    return labels


def sample_desktop_labels(labels, limit):
    ordered = sorted(labels, key=lambda label: label['center'][1])
    if len(ordered) <= limit:
        return ordered
    top = min(46, limit * 2 // 3)
    rest = limit - top
    sampled = [ordered[top + index * (len(ordered) - top - 1) // max(1, rest - 1)] for index in range(rest)]
    return ordered[:top] + sampled


def underlined_links(rgb, width, height, labels):
    link_labels = []
    for label in labels:
        x0, y0, x1, y1 = label['bounds']
        span = x1 - x0
        minimum_run = max(6, span * 3 // 5)
        for y in range(max(y0, label['center'][1] + 1, 0), min(y1 + 5, height)):
            run = 0
            longest = 0
            coverage = 0
            for x in range(max(x0, 0), min(x1, width)):
                offset = 3 * (y * width + x)
                red, green, blue = rgb[offset:offset + 3]
                blue_link = blue >= 110 and blue - green >= 32 and (blue - red >= 30 or red - green >= 25)
                teal_link = min(green, blue) >= 85 and abs(green - blue) <= 26 and min(green, blue) - red >= 55
                if blue_link or teal_link:
                    run += 1
                    coverage += 1
                    longest = max(longest, run)
                else:
                    run = 0
                if run >= minimum_run:
                    break
            if run >= minimum_run or coverage * 4 >= span * 3 and longest >= max(6, span // 8):
                link_labels.append({key: label[key] for key in ('text', 'center')})
                break
    return link_labels[:24]


def wrapped_link_codes(links):
    """Rejoin the prefix and numeric suffix of a short link wrapped at its hyphen."""
    prefixes = [label for label in links if re.fullmatch(r'[A-Z]{1,8}-', label['text'])]
    suffixes = [label for label in links if re.fullmatch(r'[0-9]{2,16}', label['text'])]
    pairs = []
    for prefix in prefixes:
        x, y = prefix['center']
        for suffix in suffixes:
            sx, sy = suffix['center']
            if abs(sx - x) <= 12 and 8 <= sy - y <= 24:
                pairs.append((prefix, suffix))
    return [{'text': prefix['text'] + suffix['text'], 'center': suffix['center'],
             'row_y': (prefix['center'][1] + suffix['center'][1]) // 2}
            for prefix, suffix in pairs if sum(a is prefix for a, _ in pairs) == 1 and sum(b is suffix for _, b in pairs) == 1]


def desktop_panel_top(rgb, width, height):
    """Recognize a bottom desktop panel with a border and colorful launcher icons."""
    if width < 360 or height < 200:
        return None

    def pixel(x, y):
        offset = 3 * (y * width + x)
        return rgb[offset:offset + 3]

    probes = (width // 2, width * 2 // 3, width * 3 // 4, width - 12)
    background = pixel(probes[0], height - 3)
    if min(background) < 225 or max(background) - min(background) > 12:
        return None
    for top in range(height - 52, height - 18):
        border = pixel(probes[0], top)
        if max(border) - min(border) > 25 or not 25 <= sum(background) // 3 - sum(border) // 3 <= 110:
            continue
        if any(pixel(x, top) != border for x in probes):
            continue
        if any(pixel(x, row) != background for x in probes for row in (top + 1, height - 10, height - 3)):
            continue
        icons = [pixel(x, row) for x in range(4, 85, 5) for row in range(top + 5, height - 4, 4)]
        if sum(max(color) - min(color) > 75 for color in icons) >= 8:
            return top
    return None


def screen_pixels(png):
    if len(png) < 24:
        return None
    width = int.from_bytes(png[16:20], 'big')
    height = int.from_bytes(png[20:24], 'big')
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or not 0 < width * height <= 3_000_000:
        return None
    rgb = subprocess.run([converter, 'png:-', '-background', 'white', '-alpha', 'remove',
                          '-colorspace', 'sRGB', '-depth', '8', 'rgb:-'], input=png, capture_output=True,
                         timeout=3, check=False)
    if rgb.returncode == 0 and len(rgb.stdout) == width * height * 3:
        return rgb.stdout, width, height
    return None


def nearby_text_field(rgb, width, height, x, y, *, native_select=False, arrow=False, form_labels=False):
    """Find a light input with a visible border at the requested row."""
    def pixel(column, row):
        offset = 3 * (row * width + column)
        return rgb[offset:offset + 3]

    def is_border_color(color):
        red, green, blue = color
        return (min(color) >= 105 and (110 if native_select else 150) <= (red + green + blue) / 3 <= 230
                and max(color) - min(color) <= 95 and red <= blue + 20)

    scan_left, scan_right = max(1, x - 100), min(width - 1, x + (520 if form_labels else 240))
    scan_top, scan_bottom = max(1, y - 34), min(height - 1, y + 35)
    edges = []
    for row in range(scan_top, scan_bottom):
        span_start = None
        for column in range(scan_left, scan_right + 1):
            color = pixel(column, row)
            if column < scan_right and is_border_color(color):
                span_start = column if span_start is None else span_start
            elif span_start is not None:
                if column - span_start >= (40 if native_select else 60):
                    edges.append((row, span_start, column - 1))
                span_start = None

    candidates = []
    for top, field_left, field_right in edges:
        if top >= y or not x - 24 <= field_left <= x + (380 if form_labels else 72):
            continue
        for bottom, bottom_left, bottom_right in edges:
            if (bottom <= y or not 15 <= bottom - top <= 58
                    or abs(bottom_left - field_left) > 3 or abs(bottom_right - field_right) > 5):
                continue
            middle = (top + bottom) // 2
            side_rows = (top + 4, middle, bottom - 4)
            if not all(is_border_color(pixel(field_left, row)) or is_border_color(pixel(field_left - 1, row))
                       for row in side_rows):
                continue
            if (arrow or (form_labels and field_left > x + 72)) and not all(
                is_border_color(pixel(field_right, row)) or is_border_color(pixel(field_right + 1, row))
                for row in side_rows
            ):
                continue
            if native_select:
                arrow_pixels = (pixel(column, row) for column in range(field_right - 13, field_right - 2)
                                for row in range(middle - 3, middle + 4))
                if sum(max(color) < 100 for color in arrow_pixels) < 4:
                    continue
            sample_columns = ((field_left + 6, (field_left + field_right) // 2, field_right - 5) if native_select
                              else (field_left + 6, field_left + 26, field_left + 53))
            interior_samples = [pixel(column, row) for column in sample_columns for row in (top + 3, bottom - 3)]
            if sum(min(color) >= 238 for color in interior_samples) < 5:
                continue
            if not arrow and field_left + 2 < x < field_right - 2:
                return None
            candidates.append((top, field_left, bottom, field_right))
    if not candidates:
        return None
    if form_labels:
        nearby = [box for box in candidates if box[1] <= x + 72]
        if nearby:
            candidates = nearby
        elif max(box[1] for box in candidates) >= min(box[3] for box in candidates):
            return None
    top, field_left, bottom, field_right = min(candidates, key=lambda box: (abs(box[1] - x), box[2] - box[0]))
    return [field_right - 8 if arrow else field_left + 12, (top + bottom) // 2]


def screen_image(path, *, region, coordinates, labels, label_language='eng', crop_labels=False, max_labels=48,
                 mark_links=False):
    image = view_image(path, region=region)
    if labels and (region is None or crop_labels) and shutil.which('tesseract'):
        try:
            source = 'stdin' if region else str(path)
            bitmap = base64.b64decode(image['image_base64']) if region else None
            tsv = execute(['tesseract', source, 'stdout', '-l', label_language, '--psm', '11', 'tsv'],
                          timeout=10, stdin=bitmap)
            inspect_links = mark_links and region is None
            positions = screen_label_positions(tsv, max_labels=None if inspect_links else max_labels,
                                               include_bounds=inspect_links)
            if region:
                x, y, width, height = region
                scaled_width, scaled_height = map(int, display_geometry(width, height, zoom=3).split('x'))
                for label in positions:
                    cx, cy = label['center']
                    label['center'] = [x + cx * width // scaled_width, y + cy * height // scaled_height]
            if inspect_links:
                width, height = image['size']
                converter = shutil.which('magick') or shutil.which('convert')
                if converter and 0 < width * height <= 3_000_000:
                    try:
                        rgb = subprocess.run([converter, str(path), '-background', 'white', '-alpha', 'remove',
                                              '-colorspace', 'sRGB', '-depth', '8', 'rgb:-'],
                                             capture_output=True, timeout=3, check=False)
                        if not rgb.returncode and len(rgb.stdout) == 3 * width * height:
                            clickable = sorted((label for label in positions if label['center'][1] >= 85),
                                               key=lambda label: label['center'][1])
                            links = underlined_links(rgb.stdout, width, height, clickable)
                            image['link_labels'] = sorted([*links, *wrapped_link_codes(links)],
                                                          key=lambda item: item.get('row_y', item['center'][1]))
                            if (panel := desktop_panel_top(rgb.stdout, width, height)) is not None:
                                image['taskbar_top'] = panel
                    except (OSError, subprocess.TimeoutExpired):
                        pass
                for label in positions:
                    label.pop('bounds')
                positions = sample_desktop_labels(positions, max_labels)
            image['labels'] = positions
        except (ReadError, OSError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
            image['label_error'] = str(error)
    if coordinates and region is None:
        ruler_path = path.with_name('coordinate-guide.png')
        try:
            add_screen_rulers(path, ruler_path, *image['size'])
            guide = view_image(ruler_path)
        except (ReadError, OSError, ValueError, subprocess.TimeoutExpired):
            pass
        else:
            image.update({key: guide[key] for key in ('image_base64', 'media_type')})
            image['coordinates'] = True
    return image


'''
