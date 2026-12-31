"""Observe and apply supported X11 actions."""

SOURCE = r"""def x11_label_matches(path, label, region, *, whole_label=False, menu_edge=False):
    retry = Path('/tmp/vnpt-x11-ocr-retried')
    if not shutil.which('tesseract') and not retry.exists():
        retry.touch()
        ensure_ocr('eng', update_timeout=24, install_timeout=30)
    command = ['tesseract', str(path), 'stdout', '-l', 'eng', '--psm', '11', 'tsv']
    match_options = {'whole_label': whole_label, 'include_line_text': True,
                     'menu_edge': menu_edge and bool(re.fullmatch(r'[A-Z0-9_]+', label)),
                     'allow_ocr_typo': not re.fullmatch(r'[A-Z0-9_]+', label)}
    tsv = execute(command, timeout=10)
    matches = screen_label_positions(tsv, label, search_region=region, **match_options)
    if matches or region is None:
        return matches
    try:
        crop = view_image(path, region=region)
        command[1] = 'stdin'
        tsv = execute(command, timeout=6, stdin=base64.b64decode(crop['image_base64']))
    except (OSError, ReadError, subprocess.TimeoutExpired):
        return []
    x, y, width, height = region
    scaled_width, scaled_height = map(int, display_geometry(width, height, zoom=3).split('x'))
    matches = screen_label_positions(tsv, label, **match_options)
    for match in matches:
        cx, cy = match['center']
        match['center'] = [x + cx * width // scaled_width, y + cy * height // scaled_height]
    return matches


def x11_clip_region(path, x0, y0, x1, y1):
    with path.open('rb') as stream:
        header = stream.read(24)
    width = int.from_bytes(header[16:20], 'big')
    height = int.from_bytes(header[20:24], 'big')
    left, top = max(0, x0), max(0, y0)
    return [left, top, min(x1, width) - left, min(y1, height) - top]


def x11_read_focused_code(path, code, anchor, option_center):
    if not re.fullmatch(r'[A-Z0-9_]+', code):
        return None
    x = option_center[0]
    y = anchor[1]
    half_width = max(34, min(180, len(code) * 5 + 4))
    left, top, width, height = x11_clip_region(path, x - half_width, y - 13, x + half_width + 32, y + 9)
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or min(width, height) <= 0:
        return None

    def crop(box):
        x0, y0, w, h = box
        return [converter, str(path), '-crop', f'{w}x{h}+{x0}+{y0}', '+repage']

    def recognize(box):
        binary = subprocess.run(
            [*crop(box), '-resize', '350%', '-colorspace', 'Gray', '-negate', '-threshold', '40%',
             '-bordercolor', 'white', '-border', '12', 'png:-'],
            timeout=4, capture_output=True, check=False,
        )
        if binary.returncode or not binary.stdout:
            return ''
        return execute(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', '7',
                        '-c', 'tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_'],
                       timeout=5, stdin=binary.stdout).strip()

    box = (left, top, width, height)
    try:
        if recognize(box) != code:
            pixels = subprocess.run([*crop(box), '-depth', '8', 'rgb:-'],
                                    timeout=3, capture_output=True, check=False)
            if pixels.returncode or len(pixels.stdout) != width * height * 3:
                return None
            rgb = list(zip(pixels.stdout[0::3], pixels.stdout[1::3], pixels.stdout[2::3], strict=True))
            colors = Counter(pixel for pixel in rgb if max(pixel) - min(pixel) > 25)
            common = colors.most_common(1)
            if not common or common[0][1] < max(18, width * height // 25):
                return None
            background = common[0][0]
            points = [(i % width, i // width) for i, pixel in enumerate(rgb)
                      if all(abs(channel - color) < 14 for channel, color in zip(pixel, background, strict=True))]
            xs, ys = zip(*points, strict=True)
            highlighted = (left + min(xs), top + min(ys), max(xs) - min(xs) + 1, max(ys) - min(ys) + 1)
            if min(highlighted[2:]) < 5 or recognize(highlighted) != code:
                return None
    except (OSError, ReadError, subprocess.TimeoutExpired):
        return None
    return {'text': code, 'center': [x, y], 'read_mode': 'focused_field_line'}


def x11_mark_matches(text, rules, *, clipped):
    found = []
    for line in text.splitlines():
        observed = ' '.join(screen_tokens(line))
        for rule in rules:
            words = screen_tokens(rule['text'])
            exact = ' '.join(words)
            partial = ' '.join(words[:-1])
            visible = bool(exact and f' {exact} ' in f' {observed} ')
            possible = clipped and len(words) >= 3 and len(partial) >= 6 and observed.startswith(partial)
            if visible or possible:
                evidence = {**rule, 'ocr': line[:100], 'clipped': not visible}
                if all(mark['text'] != rule['text'] for mark in found):
                    found.append(evidence)
    return found


def x11_document_marks(path, region, rules):
    if not region or not rules or not shutil.which('tesseract'):
        return []
    x, y, width, height = region
    converter = shutil.which('magick') or shutil.which('convert')
    if not converter or not 0 < width * height <= 1_300_000:
        return []
    try:
        mask = subprocess.run([converter, str(path), '-crop', f'{width}x{height}+{x}+{y}', '+repage',
                               '-colorspace', 'sRGB', '-fx', '(r-g>0.24 && r-b>0.24)?0:1',
                               '-colorspace', 'Gray', '-depth', '8', 'gray:-'],
                              capture_output=True, timeout=5, check=False)
        if mask.returncode or len(mask.stdout) != width * height:
            return []
        ink = [(i % width, i // width) for i, value in enumerate(mask.stdout) if value < 128]
        if len(ink) < 140:
            return []
        xs, ys = zip(*ink, strict=True)
        if max(xs) - min(xs) < 40 or max(ys) - min(ys) < 12:
            return []
        clipped = max(xs) >= width - 3 or min(xs) <= 2
        mask_image = f'P5\n{width} {height}\n255\n'.encode('ascii') + mask.stdout
        for angle in ('15', '-15', '0'):
            rendered = subprocess.run(
                [converter, 'pgm:-', '-trim', '+repage', '-background', 'white', '-bordercolor', 'white',
                 '-border', '24', '-rotate', angle, '-resize', '200%', 'png:-'],
                timeout=4, input=mask_image, capture_output=True, check=False,
            )
            if rendered.returncode or not rendered.stdout:
                continue
            text = execute(['tesseract', 'stdin', 'stdout', '-l', 'eng', '--psm', '11'],
                           timeout=5, stdin=rendered.stdout)
            if matches := x11_mark_matches(text, rules, clipped=clipped):
                return matches
    except (OSError, ReadError, subprocess.TimeoutExpired):
        pass
    return []


def view_screen(display, *, region=None, coordinates=False, labels=True, prepare_ocr=False,
                click=None, clicks=None, capture_each_click=False, click_label=None, whole_label=False, drag=None, fill=None,
                fields=None, keys=None, option=None, option_region=None, commit_click=None, reject_marks=None,
                full_height_marks=False):
    if not re.fullmatch(r':[0-9]{1,4}(?:\.[0-9]{1,2})?', display):
        raise ReadError('invalid_arguments', 'Display X11 phải dùng cú pháp cục bộ, ví dụ :99.')
    label_error = None
    if labels and prepare_ocr:
        try:
            ensure_ocr('eng')
        except (ReadError, OSError, subprocess.TimeoutExpired) as error:
            label_error = str(error)
    with tempfile.TemporaryDirectory(prefix='vnpt-screen-', dir=TEMP_DIR) as temporary:
        path = Path(temporary) / 'screen.png'
        capture = ['import', '-display', display, '-window', 'root', str(path)]
        x11 = ['env', f'DISPLAY={display}']

        def press(point):
            x, y = map(str, point)
            execute([*x11, 'xdotool', 'mousemove', x, y, 'click', '1'], timeout=5)
            time.sleep(0.25)

        def replace_value(value):
            execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'Home', 'shift+End', 'BackSpace'], timeout=5)
            if value:
                # Keep the background clipboard owner off the tool's output pipes.
                paste = subprocess.run([*x11, 'xclip', '-selection', 'clipboard', '-i'], input=value.encode('utf-8'),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
                if paste.returncode:
                    raise ReadError('clipboard_failed', 'Không đặt được nội dung clipboard X11.')
                execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'ctrl+v'], timeout=5)
                time.sleep(0.12)

        def read_pixels():
            try:
                return screen_pixels(path.read_bytes())
            except (OSError, subprocess.TimeoutExpired):
                return None

        def open_menu_anchor(region, target):
            try:
                cursor = execute([*x11, 'xdotool', 'getmouselocation', '--shell'], timeout=3)
            except (ReadError, OSError, subprocess.TimeoutExpired):
                return None
            position = dict(re.findall(r'^([XY])=(\d+)$', cursor, re.M))
            if len(position) != 2:
                return None
            x, y = int(position['X']), int(position['Y'])
            left, top, width, height = region
            if (abs(x - target[0]) <= 300 and 14 <= abs(y - target[1]) <= 220
                    and not (left <= x < left + width and top <= y < top + height)):
                return [x, y]
            return None

        def locate(label, search_region, *, anchor=None, whole=False, menu_edge=False):
            try:
                matches = x11_label_matches(path, label, search_region, whole_label=whole, menu_edge=menu_edge)
                if anchor and search_region is None:
                    x, y = anchor
                    matches = [item for item in matches if abs(item['center'][0] - x) <= 450
                               and 12 <= abs(item['center'][1] - y) <= 250]
                    # Retry on a smaller image if the original OCR missed a short menu label.
                    if not matches:
                        nearby = x11_clip_region(path, x - 250, y - 210, x + 250, y + 210)
                        matches = [item for item in x11_label_matches(path, label, nearby, whole_label=whole, menu_edge=menu_edge)
                                   if abs(item['center'][1] - y) >= 12]
                matches = [item for item in matches if 'line_text' not in item] or matches
                if len(matches) == 1:
                    return matches[0]
                action['action_error'] = 'label_ambiguous' if matches else 'label_not_found'
                action['label_candidates'] = matches[:6]
            except (ReadError, OSError, ValueError, subprocess.TimeoutExpired) as error:
                action.update(action_error='label_unavailable', label_error=str(error))
            return None

        pointer_actions = [click] if click is not None else clicks or ()
        action = {}
        if click_label:
            execute(capture, timeout=10)
            if target := locate(click_label, region, whole=whole_label):
                pointer_actions = [target['center']]
                action['clicked_label'] = target
            else:
                fill = keys = None
        checkpoints = []
        option_anchor = None
        for index, point in enumerate(pointer_actions, 1):
            if option and index == len(pointer_actions):
                if not click_label:
                    execute(capture, timeout=10)
                    if pixels := read_pixels():
                        if snapped := nearby_text_field(*pixels, *point, native_select=True, arrow=True):
                            action['option_open_point'] = {'requested': point, 'point': snapped}
                            point = snapped
                option_anchor = point
            press(point)
            if capture_each_click and index < len(pointer_actions):
                execute(capture, timeout=10)
                frame = screen_image(path, region=region, coordinates=False, labels=labels, crop_labels=True)
                if marks := x11_document_marks(path, region, reject_marks):
                    frame['document_marks'] = marks
                checkpoints.append({**frame, 'after_action': index})
        if drag:
            (x0, y0), (x1, y1) = (tuple(map(str, point)) for point in drag)
            execute([*x11, 'xdotool', 'mousemove', x0, y0, 'mousedown', '1', 'sleep', '0.15',
                     'mousemove', x1, y1, 'sleep', '0.15', 'mouseup', '1'], timeout=5)
        if option:
            execute(capture, timeout=10)
            anchor = option_anchor
            if target := locate(option, option_region, anchor=anchor, menu_edge=bool(commit_click)):
                if commit_click and anchor is None and option_region:
                    anchor = open_menu_anchor(option_region, target['center'])
                press(target['center'])
                action['selected_option'] = target
                if commit_click and anchor is None:
                    action['action_error'] = 'selected_option_unverified'
                elif commit_click:
                    # Leave the filled control so its focus highlight does not obscure the value for OCR.
                    execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'Tab'], timeout=5)
                    time.sleep(0.15)
                    execute(capture, timeout=10)
                    x, y = anchor
                    field = x11_clip_region(path, x - 240, y - 12, x + 180, y + 14)
                    selection = (locate(option, field, whole=True)
                                 or x11_read_focused_code(path, option, anchor, target['center']))
                    if selection:
                        for key in ('action_error', 'label_candidates', 'label_error'):
                            action.pop(key, None)
                        action['option_read_back'] = selection
                        press(commit_click)
                        action['commit_click'] = commit_click
                    else:
                        action['action_error'] = 'selected_option_unverified'
        for index, value in enumerate(fill or ()):
            if index:
                execute([*x11, 'xdotool', 'key', '--clearmodifiers', 'Tab'], timeout=5)
            replace_value(value)
        if fields:
            execute(capture, timeout=10)
            width, height = map(int, execute(['identify', '-format', '%w %h', str(path)], timeout=3).split())
            points = [field['point'] for field in fields]
            if any(not (0 <= x < width and 0 <= y < height) for x, y in points):
                raise ReadError('invalid_arguments', 'Tọa độ ô nhập phải nằm trong màn hình gốc.')
            if pixels := read_pixels():
                proposed = [nearby_text_field(*pixels, *point, form_labels=True) or point for point in points]
                if region:
                    x, y, box_width, box_height = region
                    proposed = [point if x <= point[0] < x + box_width and y <= point[1] < y + box_height else original
                                for original, point in zip(points, proposed, strict=True)]
                if len({tuple(point) for point in proposed}) == len(points):
                    moves = [{'requested': original, 'point': corrected}
                             for original, corrected in zip(points, proposed, strict=True) if original != corrected]
                    if moves:
                        action['field_points'] = moves
                        points = proposed
            for field, point in zip(fields, points, strict=True):
                press(point)
                replace_value(field['value'])
            action['form_readback'] = 'Đối chiếu các giá trị trên ảnh này, rồi gọi riêng để lưu và đọc trạng thái.'
        if keys:
            execute([*x11, 'xdotool', 'key', '--clearmodifiers', '--delay', '120', *keys], timeout=8)
        if pointer_actions or drag or fill or fields or keys:
            time.sleep(0.25)
        if not (click_label or option) or 'clicked_label' in action or 'selected_option' in action:
            execute(capture, timeout=10)
        image = screen_image(path, region=region, coordinates=coordinates, labels=labels, crop_labels=True)
        mark_region = region
        if full_height_marks and reject_marks and region:
            x, _, width, _ = region
            mark_region = x11_clip_region(path, x, 0, x + width, 20_000)
        if marks := x11_document_marks(path, mark_region, reject_marks):
            image['document_marks'] = marks
        if label_error:
            image['label_error'] = label_error
        try:
            signature = execute(['identify', '-format', '%#', str(path)], timeout=3)
        except (ReadError, OSError, subprocess.TimeoutExpired):
            pass
        else:
            if isinstance(signature, str) and re.fullmatch(r'[0-9a-f]{64}', signature):
                image['frame_sha256'] = signature
        if checkpoints:
            image['checkpoints'] = checkpoints
            image['after_action'] = len(pointer_actions)
        return {'display': display, **image, **action}


def missing_document_field(labels, rule):
    field = ' '.join(screen_tokens(rule['field']))
    for label in labels:
        text = ' '.join(screen_tokens(label['text']))
        if field not in text:
            continue
        x, y = label['center']
        values = [label] + [value for value in labels if value['center'][0] > x and abs(value['center'][1] - y) <= 6]
        for value in values:
            if re.search(r'\bkh[aoe]ng c[oe]\b', ' '.join(screen_tokens(value['text']))):
                return {'field': rule['field'], 'ocr': value['text'], 'reason': rule['reason']}
    return None


def apply_screen_decisions(display, *, region, list_region, items, approve=None, reason_control=None, reject=None,
                           reject_marks=None, required_document_field=None):
    left, top, width, height = list_region
    detail_left, detail_top, detail_width, detail_height = region

    def list_row(frame, y):
        return [label['text'] for label in frame.get('labels', ())
                if left <= label['center'][0] < left + width
                and max(top, y - 7) <= label['center'][1] < min(top + height, y + 8)]

    def matches_id(text, wanted):
        return bool(wanted and f" {wanted} " in f" {' '.join(screen_tokens(text))} ")

    def matches_detail(frame, wanted):
        return any(matches_id(label['text'], wanted)
                   and not (left <= label['center'][0] < left + width and top <= label['center'][1] < top + height)
                   for label in frame.get('labels', ()))

    side_by_side = left + width <= detail_left
    if side_by_side:
        width = detail_left - left
        list_region = [left, top, width, height]
    detail_region = region
    outcomes = []
    for item in items:
        record_id, row = item['id'], item['row']
        wanted = ' '.join(screen_tokens(record_id))
        rows = view_screen(display, region=list_region)
        candidates = [label['center'] for label in rows.get('labels', ()) if matches_id(label['text'], wanted)]
        if len(candidates) == 1:
            row = candidates[0]
        mark_options = {'reject_marks': reject_marks, 'full_height_marks': True} if reject_marks else {}
        detail = view_screen(display, click=row, region=detail_region, **mark_options)
        verified = matches_detail(detail, wanted)
        if not verified and side_by_side and detail_region == region and detail_top and detail.get('size'):
            # The document heading may be clipped at the top of the supplied crop.
            expanded_region = [detail_left, 0, detail_width, detail_top + detail_height]
            expanded = view_screen(display, region=expanded_region, **mark_options)
            if matches_detail(expanded, wanted):
                detail, detail_region, verified = expanded, expanded_region, True
        if not verified:
            return {**detail, 'action_error': 'record_unverified', 'next_record': record_id, 'outcomes': outcomes,
                    'message': 'Khung chi tiết chưa hiện đủ mã. Nếu đã kéo ngang, trả thanh cuộn về mép trái '
                               'và chụp lại khung chi tiết, sau đó chỉ thử lại các mục chưa lưu.'}
        if marks := detail.get('document_marks'):
            reasons = {mark['reason'] for mark in marks if mark.get('reason')}
            if not item.get('reason') or reasons and item['reason'] not in reasons:
                return {**detail, 'action_error': 'record_mark_conflict', 'next_record': record_id,
                        'message': 'Ảnh có chữ dấu màu khớp toàn bộ hoặc phần nhìn thấy của điều kiện từ chối. '
                                   'Kiểm dấu và mã lý do trước khi gửi lại mục này.',
                        'outcomes': outcomes}
        if required_document_field and item.get('amount') is not None:
            rule = required_document_field
            amount = item['amount']
            applies = amount > rule['threshold'] or rule['inclusive'] and amount == rule['threshold']
            if applies and (not item.get('reason') or item['reason'] in rule['lower_priority']):
                if evidence := missing_document_field(detail.get('labels', ()), rule):
                    return {**detail, 'action_error': 'required_document_missing', 'next_record': record_id,
                            'document_field': evidence, 'outcomes': outcomes,
                            'message': 'Ô chứng từ hiện giá trị phủ định và số tiền thỏa điều kiện cần chứng từ. '
                                       'Đối chiếu mã lý do ưu tiên rồi tiếp tục từ mục này.'}
        before = list_row(view_screen(display, region=list_region), row[1])
        if reason := item.get('reason'):
            frame = view_screen(display, click=reason_control, option=reason, commit_click=reject, region=list_region)
        else:
            frame = view_screen(display, click=approve, region=list_region)
        after = list_row(frame, row[1])
        outcome = {'id': record_id, 'before_row': before, 'after_row': after}
        outcomes.append(outcome)
        for field in ('selected_option', 'option_read_back', 'commit_click', 'action_error'):
            if field in frame:
                outcome[field] = frame[field]
        if frame.get('action_error') or not after or before == after:
            return {**view_screen(display), 'action_error': frame.get('action_error', 'read_back_inconclusive'),
                    'outcomes': outcomes}
    return {**frame, 'outcomes': outcomes}


"""
