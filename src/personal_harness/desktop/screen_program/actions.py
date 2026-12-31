"""Apply supported actions and return refreshed evidence."""

SOURCE = r"""def send_screen_action(opener, origin, headers, action, timeout):
    request = Request(origin + '/v1/action', data=json.dumps(action).encode('utf-8'),
                      headers={**headers, 'Content-Type': 'application/json'})
    with opener.open(request, timeout=timeout) as response:
        received = json.loads(response.read(8192))
    return isinstance(received, dict) and received.get('ok') is True


def prepare_remote_ocr(compose_fields):
    started = time.monotonic()
    try:
        ensure_ocr('vie+eng', update_timeout=48 if compose_fields else 20,
                   install_timeout=55 if compose_fields else 58, skip_metadata=True)
    except (ReadError, OSError, subprocess.TimeoutExpired) as error:
        message = 'Chuẩn bị OCR gặp lỗi. Dùng ảnh và OCR sẵn có: ' + str(error)[-200:]
        quick_failure = time.monotonic() - started <= 35 and not shutil.which('tesseract')
        if not isinstance(error, subprocess.TimeoutExpired) or not (quick_failure or compose_fields):
            return message
        try:
            ensure_ocr('vie+eng', update_timeout=25, install_timeout=30, skip_metadata=True)
        except (ReadError, OSError, subprocess.TimeoutExpired) as retry_error:
            return message + ' Thử lại một lần: ' + str(retry_error)[-150:]
        return 'OCR đã sẵn sàng sau một lần thử lại cập nhật gói.'
    return None


def remote_desktop(origin, token_path, actions=(), region=None, delay_ms=450, prepare_ocr=False, reference_tables=False,
                   locate_page=False, compose_fields=False):
    token_file = safe_path(token_path)
    if not token_file.is_relative_to('/app') or token_file.stat().st_size > 4096:
        raise ReadError('invalid_token', 'Tệp token desktop không hợp lệ.')
    token = token_file.read_text(encoding='utf-8').strip()
    if not token or '\n' in token or '\r' in token:
        raise ReadError('invalid_token', 'Tệp token desktop không có token một dòng.')
    label_error = prepare_remote_ocr(compose_fields) if prepare_ocr else None
    language = 'eng'
    if shutil.which('tesseract'):
        try:
            if 'vie' in execute(['tesseract', '--list-langs'], timeout=2).splitlines():
                language = 'vie+eng'
        except (ReadError, OSError, subprocess.TimeoutExpired):
            pass
    opener = build_opener(ProxyHandler({}), NoRedirect())
    headers = {'Authorization': 'Bearer ' + token}
    applied = 0
    action_error = None
    failed_menu_selection = False
    checkpoints = []
    resolved_clicks = []
    ambiguous_labels = []
    list_link = None
    before_select = None
    next_action_by = time.monotonic() + 32
    aliases = {'minus': '-', 'plus': '+', 'return': 'enter', 'esc': 'escape', 'control': 'ctrl'}
    for action in actions:
        left = next_action_by - time.monotonic()
        if left < 1:
            action_error = 'Hết thời gian lô thao tác. Kiểm tra màn hình trước khi tiếp tục.'
            break
        if action['type'] == 'wait':
            sleep(min(left, action.get('ms', 450) / 1000))
            applied += 1
            continue
        if action['type'] == 'capture':
            if applied == len(actions) - 1 and action.get('region') == region:
                applied += 1  # The final screenshot also serves as this capture.
                continue
            try:
                sleep(0.25)
                capture_options = {'max_labels': 128} if reference_tables and action.get('label') else {}
                if compose_fields and action.get('label'):
                    capture_options['compose_fields'] = True
                frame = capture_frame(opener, origin, headers, language, action.get('region'), min(5, left), **capture_options)
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                action_error = 'Không chụp được ảnh giữa lô. Kiểm tra màn hình trước khi tiếp tục.'
                break
            checkpoint = {'after_action': applied, **frame}
            if action.get('label'):
                checkpoint['target_label'] = action['label']
            checkpoints.append(checkpoint)
            applied += 1
            continue
        if action['type'] in ('restore_browser', 'focus_address'):
            try:
                png = fetch_screen(opener, origin, headers, min(4, left))
                seen = visible_task_browser(png, next_action_by)
                if not seen and next_action_by - time.monotonic() > 3:
                    switch = {'type': 'key', 'keys': ['alt', 'tab']}
                    if send_screen_action(opener, origin, headers, switch, 3):
                        sleep(0.30)
                        png = fetch_screen(opener, origin, headers, 3)
                        seen = visible_task_browser(png, next_action_by)
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                seen = False
            if not seen:
                action_error = 'Chưa thấy thanh địa chỉ ứng dụng trong cửa sổ hiện tại. Kiểm tra ảnh và thanh tác vụ.'
                break
            if action['type'] == 'restore_browser':
                applied += 1
                continue
            width = unpack('!I', png[16:20])[0]
            action = {'type': 'click', 'x': min(500, width // 2), 'y': 63}
        if action['type'] == 'back':
            action = {'type': 'key', 'keys': ['alt', 'left']}
        elif action['type'] == 'switch_tab':
            action = {'type': 'key', 'keys': ['ctrl', str(action['index'])]}
        elif action['type'] in ('focus_field', 'focus_select'):
            point = [action['x'], action['y']]
            native_select = action['type'] == 'focus_select'
            if native_select:
                before_select = None
            try:
                png = fetch_screen(opener, origin, headers, min(4, left))
                snapped = move_focus_into_field(png, point, native_select=native_select)
                if native_select:
                    before_select = png
            except (OSError, ValueError, subprocess.TimeoutExpired):
                snapped = None
            if snapped:
                resolved_clicks.append({'action': applied + 1, 'text': 'Ô chọn' if native_select else 'Ô nhập', 'center': snapped})
            x, y = snapped or point
            action = {'type': 'click', 'x': x, 'y': y}
        elif action['type'] in ('click_label', 'click_link', 'require_label', 'require_record', 'click_control',
                                'focus_label', 'select_label'):
            must_see = action['type'] in ('require_label', 'require_record')
            displaced_labels = []
            try:
                if must_see:
                    sleep(0.20)
                png = fetch_screen(opener, origin, headers, min(5, left))
                args = (png, action['text'], language, action.get('region'), min(next_action_by, time.monotonic() + 7))
                if action['type'] in ('click_control', 'focus_label'):
                    matches = control_matches(png, action, language, args[-1])
                else:
                    matches = find_screen_labels(*args, link_only=action['type'] == 'click_link')
                if (not matches and action['type'] == 'click_label' and action.get('list_link')
                        and re.fullmatch(r'[A-Z][A-Z0-9]{0,9}-[0-9]{2,16}', action['text'])
                        and next_action_by - time.monotonic() >= 2):
                    matches = find_screen_labels(*args[:-1], min(next_action_by, time.monotonic() + 5), link_only=True)
                if action['type'] in ('click_link', 'click_label', 'click_control') and 'x' in action:
                    detected = matches
                    matches = [match for match in matches if near_screen_label(match, action['x'], action['y'])]
                    if not matches:
                        displaced_labels = detected[:8]
                if action['type'] == 'select_label':
                    if before_select is None:
                        matches = []
                    else:
                        before_deadline = min(next_action_by, time.monotonic() + 5)
                        old_labels = find_screen_labels(before_select, *args[1:4], before_deadline)
                        matches = popup_labels(matches, old_labels)
                if (action['type'] == 'require_label' and not action.get('region') and not matches and list_link
                    and next_action_by - time.monotonic() >= 2):
                    label, (x, y) = list_link
                    parent_region = [max(0, x - 40), max(0, y - 8), 80, 16]
                    matches = find_screen_labels(png, label, language, parent_region,
                                                 min(next_action_by, time.monotonic() + 4))
            except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                action_error = 'Không đọc được nhãn tại màn hình hiện tại. Dùng tọa độ đã quan sát.'
                break
            if must_see:
                if not matches:
                    action_error = 'Chưa thấy nhãn cần xác nhận ở trang mới. Kiểm tra ảnh trước khi tiếp tục.'
                    break
                applied += 1
                continue
            if len(matches) != 1:
                ambiguous_labels = matches[:8]
                action_error = f'Có {len(matches)} vị trí khớp nhãn. Dùng region hoặc tâm của đúng nhãn trong ảnh.'
                if displaced_labels:
                    ambiguous_labels = displaced_labels
                    points = ', '.join(str(label['center']) for label in displaced_labels)
                    target = 'liên kết' if action['type'] == 'click_link' else 'điều khiển'
                    action_error = (f'Tọa độ {target} đã đổi. Nhãn khớp đang ở {points}. '
                                    'Kiểm tra hàng và dùng tâm mới từ ảnh hiện tại.')
                if action['type'] == 'select_label':
                    failed_menu_selection = True
                    action_error = (f'Có {len(matches)} nhãn khớp trong menu. Đọc ảnh cận menu và bấm đúng lựa chọn '
                                    'đang mở. Nếu menu đã đóng, mở lại bằng tọa độ của ô chọn.')
                    remaining = next_action_by - time.monotonic()
                    if remaining > 1 and len(checkpoints) < 3:
                        try:
                            frame = capture_frame(opener, origin, headers, language, action['region'], min(4, remaining))
                            checkpoints.append({'after_action': applied, **frame})
                        except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
                            pass
                break
            x, y = matches[0]['center']
            if action.get('list_link'):
                list_link = (action['text'], (x, y))
            resolved_clicks.append({'action': applied + 1, **matches[0]})
            action = {'type': 'click', 'x': x, 'y': y}
        if action['type'] == 'key':
            action = {**action, 'keys': [aliases.get(key.lower(), key.lower()) for key in action['keys']]}
        try:
            if not send_screen_action(opener, origin, headers, action, min(5, left)):
                action_error = 'Dịch vụ chưa xác nhận thao tác.'
                break
        except HTTPError as error:
            action_error = f'Dịch vụ trả HTTP {error.code} cho thao tác {applied + 1}.'
            error.close()
            break
        except (OSError, ValueError):
            action_error = f'Chưa biết kết quả thao tác {applied + 1}. Kiểm tra ảnh trước khi gửi lại.'
            break
        applied += 1
    if actions:
        sleep(delay_ms / 1000)

    result = {'ok': not action_error, 'actions_applied': applied}
    if action_error:
        result['action_error'] = action_error
    if failed_menu_selection:
        result['error'] = 'menu_option_unresolved'
    if label_error:
        result['label_error'] = label_error
    if resolved_clicks:
        result['resolved_clicks'] = resolved_clicks
    if ambiguous_labels:
        result['matching_labels'] = ambiguous_labels
    if checkpoints:
        result['checkpoints'] = checkpoints
    try:
        capture_options = {'compose_fields': True} if compose_fields else {}
        result.update(capture_frame(opener, origin, headers, language, region, **capture_options))
        if (prepare_ocr or locate_page) and region is None and (location := browser_location(result)):
            result['initial_browser_url'] = location
    except (OSError, ValueError, ReadError, subprocess.TimeoutExpired):
        result.update(ok=False, error='screenshot_failed', message='Không đọc được ảnh desktop. Kiểm lại trạng thái.')
    return result


try:
    result = remote_desktop(**json.loads(sys.argv[1]))
except (OSError, ValueError, ReadError):
    result = {'ok': False, 'error': 'desktop_unavailable', 'message': 'Không đọc được cấu hình dịch vụ desktop.'}
print(json.dumps(result, ensure_ascii=False))
"""
