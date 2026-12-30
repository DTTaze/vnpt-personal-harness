from http.server import BaseHTTPRequestHandler, HTTPServer
import base64
import json
from pathlib import Path
from shlex import quote, split
from struct import pack
from subprocess import TimeoutExpired
from tempfile import TemporaryDirectory, mkdtemp
from threading import Thread
from time import monotonic
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, Mock, patch
import zlib

from personal_harness.container_reader import READER_PROGRAM
from personal_harness.minimal_harness import bounded_messages, initial_reads, preserve_desktop_frame, requires_web_write
from personal_harness.remote_desktop import (
    REMOTE_PROGRAM, declared_body_enums, declared_desktop, desktop_action_arguments, matching_task_labels,
    normalize_action, pending_queue_action, physical_actions, remote_action_list, remote_python_command,
    run_remote_screen, same_page_controls,
    stop_before_preview_history, valid_action,
    visible_start_url, wrapped_record_open,
)


INSTRUCTION = ('Use token `/app/.desktop_token` as Authorization: Bearer. '
               'GET http://desktop.local/v1/screenshot, POST http://desktop.local/v1/action')


class DesktopToolTests(IsolatedAsyncioTestCase):
    async def test_long_detail_batch_reports_the_link_limit_before_clicking(self):
        endpoint = declared_desktop(INSTRUCTION)
        environment = SimpleNamespace(exec=AsyncMock())
        data = {'type': 'visit_links', 'text': 'Danh sách', 'values': ['R-39', 'R-15'], 'scroll_detail': True}
        result = await run_remote_screen(environment, endpoint, {'actions': [data]})
        self.assertEqual(result['error'], 'invalid_arguments')
        self.assertIn('một liên kết', result['message'])
        environment.exec.assert_not_awaited()

        alias = normalize_action({**data, 'scroll_detail': False, 'labels': data['values']})
        self.assertTrue(valid_action(alias))
        self.assertNotIn('labels', alias)
        conflict = normalize_action({**data, 'scroll_detail': False, 'labels': ['R-95']})
        self.assertFalse(valid_action(conflict))

    async def test_binds_declared_endpoints_and_rejects_bad_actions_before_exec(self):
        endpoint = declared_desktop(INSTRUCTION)
        self.assertEqual(endpoint, {'origin': 'http://desktop.local', 'token_path': '/app/.desktop_token'})
        self.assertIsNone(declared_desktop(INSTRUCTION.replace('desktop.local/v1/action', 'other.local/v1/action')))
        self.assertIsNone(declared_desktop(INSTRUCTION.replace('/v1/action', '/v1/action-data')))
        environment = AsyncMock()
        for action in ({'action': 'click', 'x': 1, 'y': 2}, {'type': 'click', 'x': True, 'y': 2},
                       {'type': 'scroll', 'x': 2, 'y': 2, 'dy': 0}, {'type': 'key', 'key': 'Tab'}):
            result = await run_remote_screen(environment, endpoint, {'actions': [action]})
            self.assertEqual(result['error'], 'invalid_arguments')
        actions = [{'type': 'choose_option', 'text': 'Chờ đối chiếu'}, {'type': 'click_control', 'text': 'Lưu'}]
        result = await run_remote_screen(environment, endpoint, {'actions': actions})
        self.assertEqual((result['error'], result['invalid_action']), ('invalid_arguments', 1))
        self.assertIn('x và y hoặc center của ô chọn', result['message'])
        self.assertIn('Nếu menu đang mở', result['message'])
        environment.exec.assert_not_called()

    def test_recognizes_gui_root_without_opening_other_task_links(self):
        instruction = ('Dùng màn hình desktop ảo (`http://screen.local:8040`, token nằm ở `/app/.screen_token`). '
                       'Tài liệu có tại http://docs.local:8000.')
        endpoint = {'origin': 'http://screen.local:8040', 'token_path': '/app/.screen_token'}
        self.assertEqual(declared_desktop(instruction), endpoint)
        self.assertIsNone(declared_desktop(instruction.replace('desktop ảo', 'trang web')))
        self.assertIsNone(declared_desktop(instruction + ' GET http://screen.local:8040/v1/screenshot'))
        self.assertIsNone(declared_desktop(instruction + ' Dùng lại `/app/.other_token`.'))
        self.assertIsNone(declared_desktop(instruction.replace('/app/.screen_token', '/app/../.screen_token')))

    def test_normalizes_coordinates_without_accepting_out_of_range_points(self):
        self.assertEqual(normalize_action({'type': 'click', 'x': ['12', '21']}), {'type': 'click', 'x': 12, 'y': 21})
        self.assertFalse(valid_action(normalize_action({'type': 'click', 'x': '-1', 'y': 20})))
        self.assertFalse(valid_action(normalize_action({'type': 'click', 'x': '1.5', 'y': 20})))
        self.assertEqual(remote_action_list([{'keys': ['alt', 'left']}]), [{'type': 'key', 'keys': ['alt', 'left']}])
        option = normalize_action({'type': 'choose_option', 'center': [135, 240], 'text': 'Đã duyệt'})
        self.assertEqual(option, {'type': 'choose_option', 'x': 135, 'y': 240, 'text': 'Đã duyệt'})
        self.assertTrue(valid_action(option))
        fill = {'type': 'fill_label', 'label': 'Mã lý do', 'value': 'MISSING_DOC'}
        self.assertEqual(normalize_action(fill), {'type': 'fill_label', 'text': 'Mã lý do', 'values': ['MISSING_DOC']})
        self.assertFalse(valid_action(normalize_action({**fill, 'text': 'OTHER_REASON'})))

    def test_find_and_fill_only_use_native_browser_input(self):
        search = physical_actions({'type': 'find_text', 'text': 'Chờ duyệt'})
        self.assertEqual(search[0], {'type': 'key', 'keys': ['ctrl', 'f']})
        self.assertEqual(search[2], {'type': 'type', 'text': 'Chờ duyệt'})
        self.assertEqual(search[-1], {'type': 'key', 'keys': ['escape']})
        fill = physical_actions({'type': 'fill', 'x': 55, 'y': 65, 'values': ['Hồ sơ', 'Dòng 1\nDòng 2']})
        self.assertEqual(fill, [
            {'type': 'focus_field', 'x': 55, 'y': 65}, {'type': 'key', 'keys': ['ctrl', 'a']},
            {'type': 'type', 'text': 'Hồ sơ'}, {'type': 'key', 'keys': ['tab']},
            {'type': 'key', 'keys': ['ctrl', 'a']}, {'type': 'type', 'text': 'Dòng 1\nDòng 2'},
        ])
        option = {'type': 'choose_option', 'x': 55, 'y': 65, 'text': 'Đóng', 'region': [50, 70, 100, 150]}
        self.assertTrue(valid_action(option))
        self.assertEqual(physical_actions(option), [
            {'type': 'focus_select', 'x': 55, 'y': 65}, {'type': 'wait', 'ms': 250},
            {'type': 'select_label', 'text': 'Đóng', 'region': [50, 70, 100, 150]},
        ])
        equivalent = {key: value for key, value in option.items() if key != 'text'}
        equivalent['values'] = ['Đóng']
        self.assertEqual(normalize_action(equivalent), option)
        equivalent['values'].append('Mở')
        self.assertFalse(valid_action(normalize_action(equivalent)))
        inspect = {key: value for key, value in option.items() if key != 'text'}
        self.assertTrue(valid_action(inspect))
        self.assertEqual(physical_actions(inspect), [
            {'type': 'focus_select', 'x': 55, 'y': 65}, {'type': 'wait', 'ms': 250},
            {'type': 'capture', 'region': [50, 70, 100, 150]},
        ])

    def test_fill_can_clear_an_input_but_link_batches_reject_empty_ids(self):
        fill = {'type': 'fill', 'x': 55, 'y': 65, 'values': ['', 'reviewed']}
        self.assertTrue(valid_action(fill))
        self.assertEqual(physical_actions(fill), [
            {'type': 'focus_field', 'x': 55, 'y': 65},
            {'type': 'key', 'keys': ['ctrl', 'a']},
            {'type': 'key', 'keys': ['backspace']},
            {'type': 'key', 'keys': ['tab']},
            {'type': 'key', 'keys': ['ctrl', 'a']},
            {'type': 'type', 'text': 'reviewed'},
        ])
        self.assertFalse(valid_action({'type': 'visit_links', 'values': [''], 'text': 'Records'}))

    def test_visiting_related_links_checks_the_parent_before_the_next_link(self):
        actions = physical_actions({'type': 'visit_links', 'values': ['AA-11', 'AA-12'],
                                    'text': 'Danh sách hồ sơ', 'region': [55, 110, 300, 450]})
        self.assertEqual([step['type'] for step in actions], ['click_label', 'capture', 'back', 'require_label'] * 2)
        self.assertEqual(actions[3], {'type': 'require_label', 'text': 'Danh sách hồ sơ'})
        self.assertEqual(actions[5], {'type': 'capture', 'label': 'AA-12'})
        self.assertFalse(valid_action({'type': 'visit_links', 'values': ['A', 'B', 'C', 'D'], 'text': 'Danh sách'}))
        public_args = '{"labels":["HS-14","HS-23"],"list_label":"Danh sách hồ sơ","tab_index":1}'
        self.assertEqual(desktop_action_arguments('inspect_visible_links', public_args), {'actions': [
            {'type': 'visit_links', 'values': ['HS-14', 'HS-23'], 'text': 'Danh sách hồ sơ', 'index': 1},
        ]})
        expanded = desktop_action_arguments('inspect_visible_links',
                                           '{"labels":["REF-7"],"list_label":"Danh sách","scroll_detail":true}')
        scroll = physical_actions(expanded['actions'][0])
        self.assertEqual([step['type'] for step in scroll],
                         ['click_label', 'capture', 'key', 'capture', 'back', 'require_label'])
        self.assertEqual(scroll[2], {'type': 'key', 'keys': ['end']})
        self.assertEqual(scroll[3]['label'], 'REF-7 (cuối trang)')
        self.assertFalse(valid_action({**expanded['actions'][0], 'values': ['REF-7', 'REF-8']}))
        self.assertEqual(normalize_action({'type': 'fill', 'x': 12, 'y': 14, 'text': 'Mã'}),
                         {'type': 'fill', 'x': 12, 'y': 14, 'values': ['Mã']})
        key = json.dumps({'keys': '["alt", "left"]'})
        self.assertEqual(desktop_action_arguments('key_press', key), {'actions': [
            {'type': 'key', 'keys': ['alt', 'left']},
        ]})

    def test_diagnostic_frame_stores_pixels_separately_from_trajectory(self):
        frame = {'media_type': 'image/png'}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            preserve_desktop_frame(root, frame, 'iVBORw0KGgpzY3JlZW4=', name='initial')
            self.assertEqual((root / 'desktop-initial.png').read_bytes(), b'\x89PNG\r\n\x1a\nscreen')
            self.assertEqual(frame['diagnostic_frame'], 'desktop-initial.png')
            preserve_desktop_frame(root, {}, 'invalid bytes', name='bad')
            self.assertFalse((root / 'desktop-bad.png').exists())

    def test_open_detail_respects_screen_bounds_and_uses_a_heading_guard(self):
        action = {'type': 'open_detail', 'x': 180, 'y': 300, 'text': 'REQ-18'}
        self.assertTrue(valid_action(action))
        self.assertEqual(physical_actions(action), [
            {'type': 'click', 'x': 180, 'y': 300},
            {'type': 'require_record', 'text': 'REQ-18', 'region': [0, 87, 1280, 130]},
            {'type': 'capture', 'label': 'REQ-18'},
            {'type': 'key', 'keys': ['end']},
        ])
        heading_region = [12, 230, 240, 50]
        self.assertEqual(physical_actions({**action, 'region': heading_region})[1]['region'], heading_region)
        for scroll in (True, False):
            explicit = {**action, 'scroll_detail': scroll}
            self.assertTrue(valid_action(explicit))
            self.assertEqual(physical_actions(explicit)[-1]['type'], 'key' if scroll else 'capture')
        self.assertFalse(valid_action({**action, 'region': [0, 87, 0, 130]}))
        self.assertEqual(normalize_action({'type': 'click_link', 'x': 12, 'y': 14}),
                         {'type': 'click', 'x': 12, 'y': 14})
        self.assertEqual(normalize_action({'type': 'click_control', 'label': 'Save'}),
                         {'type': 'click_control', 'text': 'Save'})
        self.assertEqual(normalize_action({'type': 'click_link', 'center': [12, 14], 'label': 'Link'}),
                         {'type': 'click_link', 'x': 12, 'y': 14, 'text': 'Link'})
        self.assertFalse(valid_action(normalize_action({'type': 'click_link', 'x': 12, 'text': 'Link'})))

    async def test_save_checks_the_new_screen_before_browser_history_navigation(self):
        save = {'type': 'click_control', 'text': 'Lưu (2)'}
        outgoing = []
        environment = AsyncMock()
        reply = SimpleNamespace(return_code=0, stdout='{"ok":true,"actions_applied":1}')
        endpoint = declared_desktop(INSTRUCTION)
        for history in ({'type': 'back'}, {'type': 'key', 'keys': ['Alt', 'Left']}):
            with patch('personal_harness.remote_desktop.exec_in_container', new_callable=AsyncMock,
                       return_value=reply) as execute:
                result = await run_remote_screen(environment, endpoint, {'actions': [save, history]})
                outgoing.append(json.loads(split(execute.call_args.args[1])[-1])['actions'])
                self.assertIn('history_navigation_deferred', result)
        self.assertEqual(outgoing, [[save], [save]])

        edit = {'type': 'fill', 'x': 288, 'y': 604, 'values': ['OUTSIDE_WINDOW']}
        with patch('personal_harness.remote_desktop.exec_in_container', new_callable=AsyncMock,
                   return_value=reply) as execute:
            await run_remote_screen(environment, endpoint, {'actions': [edit, {'type': 'capture'}, save, {'type': 'back'}]})
            steps = json.loads(split(execute.call_args.args[1])[-1])['actions']
            self.assertEqual(steps[-1], {**save, 'allow_updated_save_count': True})
            self.assertEqual(steps[-2], {'type': 'capture'})

    def test_visible_confirmation_click_defers_browser_toolbar_navigation(self):
        confirm = {'type': 'click', 'x': 320, 'y': 240}
        old_page = {'type': 'click', 'x': 23, 'y': 63}
        screen = {'labels': [{'text': 'Xác nhận thao tác', 'center': [320, 145]}],
                  'controls': [{'kind': 'button', 'text': 'Xác nhận', 'bounds': [300, 223, 340, 252]}]}
        args = json.dumps({'actions': [confirm, {'type': 'wait', 'ms': 400}, old_page]})
        self.assertEqual(stop_before_preview_history(args, screen), {'actions': [confirm]})
        self.assertIsNone(stop_before_preview_history(args, {**screen, 'labels': []}))
        self.assertIsNone(stop_before_preview_history(json.dumps({'actions': [confirm, {
            'type': 'click', 'x': 350, 'y': 300}]}), screen))
        approve = {**screen, 'controls': [{**screen['controls'][0], 'text': 'Duyệt'}]}
        fill = {'type': 'fill', 'x': 230, 'y': 205, 'values': ['Đã đối chiếu']}
        self.assertEqual(stop_before_preview_history(json.dumps({'actions': [fill, confirm, old_page]}), approve),
                         {'actions': [fill, confirm]})

    def test_matches_task_phrases_to_live_labels(self):
        state = {'text': 'Danh sach cho xac nhan', 'center': [143, 268]}
        heading = {'text': 'Tất cả hồ sơ', 'center': [280, 323]}
        self.assertEqual(matching_task_labels('Xử lý **hồ sơ ở trạng thái "Chờ xác nhận"**.', [heading, state]),
                         [{'phrase': 'Chờ xác nhận', **state}])
        self.assertEqual(matching_task_labels('Xử lý "Chờ xác nhận".', [heading, state], [state]),
                         [{'phrase': 'Chờ xác nhận', **state, 'link': True}])

    def test_task_label_match_includes_the_aligned_table_cells(self):
        row = [{'text': text, 'center': point} for text, point in [
            ('HS-42', [200, 310]), ('Lê An', [310, 308]), ('Tổ Kỹ thuật', [417, 312]), ('Mở', [640, 309]),
        ]]
        other = {'text': 'HS-43', 'center': [200, 341]}
        matches = matching_task_labels('Xử lý các hồ sơ của **Tổ Kỹ thuật** đang mở.', [other, *reversed(row)])
        self.assertEqual(matches, [{'phrase': 'Tổ Kỹ thuật', **row[2], 'same_row': row}])

    def test_queue_shortcut_requires_a_quoted_status_and_a_control_before_visible_rows(self):
        state = {'text': 'Chờ kiểm tra', 'center': [840, 150]}
        link = {'text': 'HF-101', 'center': [100, 341]}
        screen = {'labels': [state, link], 'link_labels': [link],
                  'controls': [{'bounds': [770, 136, 910, 165]}]}
        instruction = 'Xét mọi hồ sơ ở trạng thái "Chờ kiểm tra".'
        self.assertEqual(pending_queue_action(instruction, screen), {'type': 'click', 'x': 840, 'y': 150})
        self.assertIsNone(pending_queue_action(instruction, {**screen, 'controls': []}))
        self.assertIsNone(pending_queue_action(instruction.replace('"', ''), screen))
        shortcut = {'text': 'Hồ sơ chờ kiểm tra', 'center': [310, 230]}
        linked = {**screen, 'link_labels': [shortcut, link]}
        self.assertEqual(pending_queue_action(instruction, linked), {'type': 'click', 'x': 310, 'y': 230})
        selected = {'text': 'Trạng thái Chờ kiểm tra', 'center': [420, 280]}
        self.assertIsNone(pending_queue_action(instruction, {**linked, 'labels': [state, link, selected]}))
        visible = [link, {'text': 'Nguyễn An', 'center': [240, 341]},
                   {'text': '20.000 đ', 'center': [540, 341]}, {**state, 'center': [840, 341]}]
        self.assertIsNone(pending_queue_action(instruction, {**linked, 'labels': [state, *visible]}))

    def test_split_queue_shortcut_uses_only_a_uniquely_identified_link(self):
        instruction = 'Xét hồ sơ ở trạng thái "Chờ xác nhận nội bộ".'
        left = {'text': 'Danh sách chờ xác n)', 'center': [290, 234]}
        right = {'text': 'nội bộ.', 'center': [385, 236]}
        record = {'text': 'HS-721', 'center': [270, 420]}
        screen = {'size': [1280, 720], 'link_labels': [left, right, record]}

        self.assertEqual(pending_queue_action(instruction, screen), {'type': 'click', 'x': 290, 'y': 234})
        self.assertIsNone(pending_queue_action(instruction, {**screen, 'link_labels': [left, record]}))
        unrelated = {**right, 'center': [385, 265]}
        self.assertIsNone(pending_queue_action(instruction, {**screen, 'link_labels': [left, unrelated, record]}))
        selected = {'text': 'Trạng thái Chờ xác nhận nội bộ', 'center': [430, 310]}
        self.assertIsNone(pending_queue_action(instruction, {**screen, 'labels': [selected]}))
        second_pair = [{**item, 'center': [item['center'][0], item['center'][1] + 35]} for item in (left, right)]
        self.assertIsNone(pending_queue_action(instruction, {**screen, 'link_labels': [left, right, *second_pair, record]}))

    def test_link_layout_recognizes_a_stable_list_despite_one_ocr_change(self):
        links = [{'text': f'HS-{i}', 'center': [110, 80 + 30 * i]} for i in range(4)]
        before = {'link_labels': links}
        changed = {**links[-1], 'text': 'H5-3'}
        self.assertTrue(same_page_controls(before, {'link_labels': [*links[:-1], changed]}))
        self.assertFalse(same_page_controls(before, {'link_labels': links[:2]}))
        self.assertFalse(same_page_controls(before, {'link_labels': links, 'region': [0, 0, 100, 100]}))

    async def test_remote_coordinate_validation_uses_the_latest_screen_size(self):
        actions = '[{"type":"click","x":"32","y":720}]'
        self.assertEqual(remote_action_list(actions), [{'type': 'click', 'x': 32, 'y': 720}])
        env = AsyncMock()
        endpoint = {**declared_desktop(INSTRUCTION), 'viewport': [1280, 720]}
        result = await run_remote_screen(env, endpoint, {'actions': actions})
        self.assertEqual(result['error'], 'outside_viewport')
        env.exec.assert_not_awaited()

    async def test_remote_scroll_keeps_large_nonzero_moves_within_the_wheel_limit(self):
        endpoint = {**declared_desktop(INSTRUCTION), 'viewport': [960, 640], 'taskbar_top': 600}
        env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true,"actions_applied":3}',
        )))
        actions = [{'type': 'scroll', 'dy': -360}, {'type': 'scroll', 'center': [385, 222], 'dy': '725'},
                   {'type': 'capture'}]
        result = await run_remote_screen(env, endpoint, {'actions': actions})
        self.assertTrue(result['ok'])
        wire = json.loads(split(env.exec.await_args.args[0])[-1])
        self.assertEqual(wire['actions'], [
            {'type': 'scroll', 'x': 480, 'y': 300, 'dy': -10},
            {'type': 'scroll', 'x': 385, 'y': 222, 'dy': 10},
            {'type': 'capture'},
        ])
        self.assertEqual(actions[0], {'type': 'scroll', 'dy': -360})
        env.exec.reset_mock()
        point_missing = {'type': 'scroll', 'x': 22, 'dy': 1}
        result = await run_remote_screen(env, endpoint, {'actions': [point_missing]})
        self.assertEqual(result['error'], 'invalid_arguments')
        env.exec.assert_not_awaited()

    async def test_remote_coordinates_reject_clicks_that_would_minimize_a_visible_browser(self):
        endpoint = {**declared_desktop(INSTRUCTION), 'viewport': [1280, 720], 'taskbar_top': 691}
        env = AsyncMock()
        result = await run_remote_screen(env, endpoint, {'actions': [{'type': 'click', 'x': 275, 'y': 715}]})
        self.assertEqual(result['error'], 'desktop_taskbar')
        self.assertEqual(result['taskbar_top'], 691)
        env.exec.assert_not_awaited()

    async def test_remote_click_with_screen_center_and_bounded_wait_reaches_the_environment(self):
        endpoint = {**declared_desktop(INSTRUCTION), 'viewport': [960, 640]}
        env = SimpleNamespace(exec=AsyncMock(return_value=SimpleNamespace(
            return_code=0, stdout='{"ok":true,"actions_applied":2}',
        )))
        actions = [{'type': 'click', 'center': [211, 370]}, {'type': 'wait', 'ms': '2900'}]
        self.assertTrue((await run_remote_screen(env, endpoint, {'actions': actions}))['ok'])
        wire = json.loads(split(env.exec.await_args.args[0])[-1])
        self.assertEqual(wire['actions'], [
            {'type': 'click', 'x': 211, 'y': 370}, {'type': 'wait', 'ms': 2000},
        ])
        env.exec.reset_mock()
        actions[1]['ms'] = -20
        result = await run_remote_screen(env, endpoint, {'actions': actions})
        self.assertEqual((result['error'], result['invalid_action']), ('invalid_arguments', 2))
        self.assertIn('wait', result['message'])
        env.exec.assert_not_awaited()

    async def test_partial_fill_reports_physical_steps_without_counting_the_unfinished_action(self):
        environment = AsyncMock()
        environment.exec.return_value = SimpleNamespace(return_code=0, stdout='{"ok":false,"actions_applied":2}')
        result = await run_remote_screen(environment, declared_desktop(INSTRUCTION), {'actions': [
            {'type': 'fill', 'x': 10, 'y': 20, 'values': ['Giá trị mới']}, {'type': 'capture'},
        ]})
        self.assertEqual(result, {'ok': False, 'actions_applied': 0, 'steps_applied': 2})

    async def test_failed_menu_selection_reports_fields_from_the_current_layout(self):
        environment = AsyncMock()
        field = {'kind': 'field', 'bounds': [74, 330, 126, 354], 'center': [100, 342], 'text': 'WAIT'}
        reason = {'kind': 'field', 'bounds': [530, 330, 660, 354], 'center': [595, 342], 'text': ''}
        frame = {'ok': False, 'actions_applied': 3, 'error': 'menu_option_unresolved',
                 'region': None, 'controls': [field, reason]}
        endpoint = declared_desktop(INSTRUCTION)
        for y, expected in ((502, [field]), (342, None)):
            actions = [{'type': 'click', 'x': 54, 'y': 196},
                       {'type': 'choose_option', 'x': 100, 'y': y, 'text': 'DECLINED'},
                       {'type': 'fill', 'x': 595, 'y': y, 'values': ['MISSING_APPROVAL']}]
            environment.exec.return_value = SimpleNamespace(return_code=0, stdout=json.dumps(frame))
            result = await run_remote_screen(environment, endpoint, {'actions': actions})
            self.assertEqual(result['actions_applied'], 1)
            self.assertEqual(result.get('menu_position_hint', {}).get('visible_fields'), expected)
            if expected:
                self.assertIn('(100, 342)', result['action_error'])

    async def test_exact_enum_codes_are_checked_before_any_form_actions(self):
        text = '  - `Trạng thái: HOAN_TAT | CHO_XU_LY`\n  - `Mã kiểm tra: <KHONG_CO | NHAP_LAI>`\n'
        enums = declared_body_enums(text)
        self.assertEqual(enums, {'Trạng thái': ['HOAN_TAT', 'CHO_XU_LY'], 'Mã kiểm tra': ['KHONG_CO', 'NHAP_LAI']})
        environment = AsyncMock()
        endpoint = {**declared_desktop(INSTRUCTION), 'body_enums': enums}
        action = {'type': 'fill', 'x': 10, 'y': 20, 'values': ['Trạng thái: HOAN_TAT\nMã kiểm tra: Không có']}
        result = await run_remote_screen(environment, endpoint, {'actions': [{'type': 'click', 'x': 5, 'y': 5}, action]})
        self.assertEqual(result['error'], 'body_enum_mismatch')
        self.assertEqual(result['expected'], ['KHONG_CO', 'NHAP_LAI'])
        environment.exec.assert_not_awaited()

        environment.exec.return_value = SimpleNamespace(return_code=0, stdout='{"ok":true,"actions_applied":3}')
        body = 'Trạng thái: Hoàn_Tất\r\nMã kiểm tra: NHAP_LAI\r\nGhi chú: Hẹn lúc 08:00'
        action['values'] = [body]
        result = await run_remote_screen(environment, endpoint, {'actions': [action]})
        self.assertTrue(result['ok'])
        self.assertTrue(result['body_enum_normalized'])
        actions = json.loads(split(environment.exec.call_args.args[0])[-1])['actions']
        self.assertEqual(actions[-1], {'type': 'type', 'text': body.replace('Hoàn_Tất', 'HOAN_TAT')})
        self.assertEqual(action['values'], [body])
        environment.exec.assert_awaited_once()

    async def test_returning_to_start_accepts_only_a_valid_observed_address(self):
        url = 'http://work.local:8040/records?view=open'
        self.assertEqual(visible_start_url(url), url)
        queue = 'http://work.local:8040/#/records/pending'
        self.assertEqual(visible_start_url(queue), queue)
        for invalid in ('https://elsewhere.example/dashboard', 'http://work.local.other.com/',
                        'http://work.local/access?session=temporary', 'http://work.local/doc.pdf',
                        'http://work.local/#/records?token=secret', 'http://work.local/#/https://elsewhere.example/'):
            self.assertIsNone(visible_start_url(invalid))
        action = {'type': 'return_to_start'}
        self.assertEqual(physical_actions(action, start_url=url), [
            {'type': 'focus_address'}, {'type': 'key', 'keys': ['ctrl', 'l']},
            {'type': 'type', 'text': url}, {'type': 'key', 'keys': ['enter']},
        ])
        env = AsyncMock()
        result = await run_remote_screen(env, declared_desktop(INSTRUCTION), {'actions': [action]})
        self.assertEqual(result['error'], 'start_page_unknown')
        env.exec.assert_not_awaited()


class DesktopProtocolTests(TestCase):
    def test_desktop_program_and_arguments_fit_the_container_process_limit(self):
        program = READER_PROGRAM.rsplit("if __name__ == '__main__':", 1)[0] + REMOTE_PROGRAM
        arguments = {'actions': [{'type': 'click_label', 'text': 'Danh sách'}]}
        command = remote_python_command(program, arguments)
        _, _, _, _, _, payload, params = split(command)
        self.assertEqual(zlib.decompress(base64.b64decode(payload)).decode(), program)
        self.assertEqual(json.loads(params), arguments)
        self.assertLess(len(quote(command).encode()), 120_000)

    def test_pdf_screenshot_text_stays_above_the_taskbar_and_recovers_visible_labels(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        rule = 'Nếu hồ sơ thiếu chữ ký thì giữ lại để đối chiếu.'
        labels = [
            {'text': 'desk.local/handbook.pdf', 'center': [250, 62]},
            {'text': 'Recent documents shown in the browser taskbar', 'center': [310, 702]},
        ]
        for visible_rules in ([], [{'text': rule, 'center': [300, 360]}]):
            with self.subTest(visible=bool(visible_rules)), TemporaryDirectory() as temporary:
                frame = {'size': [1280, 720], 'taskbar_top': 690, 'labels': [*labels, *visible_rules]}
                read = Mock(return_value='PDF preview')
                with patch.dict(scope, fetch_screen=Mock(return_value=b'fixture'),
                                screen_image=Mock(return_value=frame), visible_controls=Mock(return_value=[]),
                                image_text=read), patch('tempfile.mkdtemp', return_value=temporary):
                    result = scope['capture_frame'](None, 'http://desktop.local', {}, 'vie+eng', None)
                self.assertEqual(read.call_args.args[3], (0, 130, 1280, 560))
                self.assertEqual(result['document_text'], rule if visible_rules else 'PDF preview')
                self.assertEqual(result.get('document_text_unreadable', False), not visible_rules)

    def test_open_detail_preserves_top_and_bottom_and_stops_at_the_wrong_heading(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 10
        token.read_text.return_value = 'fixture'
        action = normalize_action({'type': 'open_detail', 'center': [184, 308], 'text': 'DOC-742',
                                   'region': [150, 296, 100, 30]})
        record = action['text']
        for matched in (True, False):
            heading = {'text': record, 'center': [110, 175]}
            find = Mock(side_effect=lambda png, text, lang, region, deadline, **kwargs:
                        [heading] if matched and region == [0, 87, 1280, 130] else [])
            frames = [{'path': '/tmp/detail-top.png'}, {'path': '/tmp/detail-bottom.png'}] if matched else [
                {'path': '/tmp/other-page.png'}]
            send = Mock(return_value=True)
            with (patch('shutil.which', return_value=None),
                  patch.dict(scope, safe_path=Mock(return_value=token), fetch_screen=Mock(return_value=b'page'),
                             send_screen_action=send, find_screen_labels=find,
                             capture_frame=Mock(side_effect=frames), sleep=Mock())):
                result = scope['remote_desktop']('http://screen.local', '/app/.token', actions=physical_actions(action))
            self.assertEqual(result['ok'], matched)
            self.assertEqual(find.call_args.args[1:4], (record, 'eng', [0, 87, 1280, 130]))
            expected = [{'type': 'click', 'x': 184, 'y': 308}]
            if matched:
                expected.append({'type': 'key', 'keys': ['end']})
                self.assertEqual(result['checkpoints'], [{'after_action': 2, **frames[0], 'target_label': record}])
                self.assertEqual(result['path'], frames[1]['path'])
            else:
                self.assertNotIn('checkpoints', result)
                self.assertEqual(result['path'], frames[0]['path'])
            self.assertEqual([call.args[3] for call in send.call_args_list], expected)

        earlier_link = {'type': 'click_label', 'text': 'REQ-17', 'list_link': True}
        old_match = {'text': 'REQ-17', 'center': [180, 290]}
        find = Mock(side_effect=[[old_match], []])
        send = Mock(return_value=True)
        with (patch('shutil.which', return_value=None),
              patch.dict(scope, safe_path=Mock(return_value=token), fetch_screen=Mock(return_value=b'page'),
                         send_screen_action=send, find_screen_labels=find,
                         capture_frame=Mock(return_value={'path': '/tmp/other-page.png'}), sleep=Mock())):
            result = scope['remote_desktop']('http://screen.local', '/app/.token',
                                             actions=[earlier_link, *physical_actions(action)])
        self.assertFalse(result['ok'])
        self.assertEqual([call.args[1] for call in find.call_args_list], ['REQ-17', record])
        self.assertEqual([call.args[3]['type'] for call in send.call_args_list], ['click', 'click'])

    def test_native_select_recognizes_a_gray_control_next_to_a_label(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        width, height = 240, 160
        rgb = bytearray(bytes([243, 244, 246]) * width * height)

        def draw_pixel(col, row, color):
            offset = 3 * (row * width + col)
            rgb[offset:offset + 3] = bytes([color]) * 3

        for row in range(60, 79):
            for col in range(82, 200):
                edge = row in (60, 78) or col in (82, 199)
                draw_pixel(col, row, 118 if edge else 255)
        for col, row in ((189, 68), (190, 69), (191, 70), (192, 69), (193, 68)):
            draw_pixel(col, row, 0)
        snap = scope['nearby_text_field']
        self.assertIsNone(snap(rgb, width, height, 66, 69))
        self.assertEqual(snap(rgb, width, height, 66, 69, native_select=True), [94, 69])
        self.assertIsNone(snap(rgb, width, height, 105, 69, native_select=True))

    def test_native_select_search_does_not_click_a_matching_code_in_the_page_legend(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        popup = physical_actions({'type': 'choose_option', 'x': 1190, 'y': 348, 'text': 'XS'})[-1]
        tsv = ('block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
               '1\t1\t1\t1175\t352\t17\t12\t99\tXS\n'
               '2\t1\t1\t118\t470\t17\t12\t99\tXS')
        matches = scope['screen_label_positions'](tsv, popup['text'], search_region=popup['region'])
        self.assertEqual(matches, [{'text': 'XS', 'center': [1183, 358]}])

    def test_native_select_targets_new_option_when_page_already_shows_the_same_code(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 10
        token.read_text.return_value = 'fixture'
        actions = physical_actions({'type': 'choose_option', 'x': 62, 'y': 410, 'text': 'XS'})
        legend = {'text': 'XS', 'center': [215, 439]}
        option = {'text': 'XS', 'center': [56, 465]}
        for visible, expected in (([legend, option], [{'type': 'click', 'x': 56, 'y': 465}]), ([legend], [])):
            send = Mock(return_value=True)
            labels = Mock(side_effect=[visible, [legend]])
            capture = Mock(side_effect=lambda *args: {'region': args[4]})
            with (patch('shutil.which', return_value=None),
                  patch.dict(scope, safe_path=Mock(return_value=token), fetch_screen=Mock(side_effect=[b'form', b'menu']),
                             move_focus_into_field=Mock(return_value=None), send_screen_action=send,
                             find_screen_labels=labels, capture_frame=capture, sleep=Mock())):
                result = scope['remote_desktop']('http://screen.local', '/app/.token', actions=actions)
            self.assertEqual(result['ok'], bool(expected))
            self.assertEqual([call.args[0] for call in labels.call_args_list], [b'menu', b'form'])
            self.assertEqual([call.args[3] for call in send.call_args_list],
                             [{'type': 'click', 'x': 62, 'y': 410}, *expected])
            if not expected:
                self.assertIn('menu', result['action_error'])
                self.assertEqual(result['checkpoints'], [{'after_action': 2, 'region': actions[-1]['region']}])

    def test_recognizes_a_desktop_panel_and_leaves_plain_page_footers_available(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        width, height, top = 480, 320, 293
        content = bytes([220, 224, 232]) * width * top
        edge = bytes([178, 172, 166]) * width
        background = bytes([246, 245, 244])
        panel = bytearray(background * width * (height - top - 1))
        self.assertIsNone(scope['desktop_panel_top'](content + edge + panel, width, height))
        for row in range(4, 15):
            for x in range(4, 65):
                offset = 3 * (row * width + x)
                panel[offset:offset + 3] = bytes([20, 108, 216])
        self.assertEqual(scope['desktop_panel_top'](content + edge + panel, width, height), top)

    def test_x11_click_precedes_capture_in_the_same_container_call(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        commands = Mock()
        image = {'size': [640, 480]}
        with patch('time.sleep'), patch.dict(scope, execute=commands, screen_image=Mock(return_value=image)):
            result = scope['view_screen'](':99', click=[130, 83])
        self.assertEqual(commands.call_args_list[0].args[0],
                         ['env', 'DISPLAY=:99', 'xdotool', 'mousemove', '130', '83', 'click', '1'])
        self.assertEqual(commands.call_args_list[1].args[0][0:3], ['import', '-display', ':99'])
        self.assertEqual(result, {'display': ':99', **image})

    def test_x11_fill_preserves_unicode_and_captures_after_the_key_sequence(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        commands = Mock()
        image = Mock(return_value={'size': [640, 480]})
        with patch('time.sleep'), patch('subprocess.run', return_value=SimpleNamespace(returncode=0)) as paste, patch.dict(
            scope, execute=commands, screen_image=image,
        ):
            scope['view_screen'](':99', clicks=[[130, 83], [240, 160]], fill=['Tiếng Việt', ''], keys=['Return'],
                                 region=[100, 80, 400, 250])
        args = [call.args[0] for call in commands.call_args_list]
        self.assertEqual(args[0][-5:], ['mousemove', '130', '83', 'click', '1'])
        self.assertEqual(args[1][-5:], ['mousemove', '240', '160', 'click', '1'])
        self.assertEqual(args[2][-3:], ['Home', 'shift+End', 'BackSpace'])
        self.assertEqual(args[3][-1], 'ctrl+v')
        self.assertEqual(args[4][-1], 'Tab')
        self.assertEqual(args[5][-3:], ['Home', 'shift+End', 'BackSpace'])
        self.assertEqual(args[6][-1], 'Return')
        self.assertEqual(args[7][:3], ['import', '-display', ':99'])
        self.assertEqual(paste.call_args.kwargs['input'], 'Tiếng Việt'.encode('utf-8'))
        self.assertTrue(image.call_args.kwargs['crop_labels'])

    def test_x11_click_label_uses_only_the_matching_words_of_a_grouped_line(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        tsv = ('block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
               '1\t1\t1\t12\t687\t45\t16\t93\tSchedule\n'
               '1\t1\t1\t75\t687\t4\t16\t93\t|\n'
               '1\t1\t1\t94\t687\t52\t16\t93\tReview\n'
               '1\t1\t1\t150\t687\t48\t16\t93\tqueue')
        signature = 'a' * 64
        command = Mock(side_effect=['', tsv, '', '', signature, '', tsv, signature])
        with patch('time.sleep'), patch('shutil.which', return_value='/usr/bin/tesseract'), patch.dict(
            scope, execute=command, screen_image=Mock(return_value={'size': [800, 720]}),
        ):
            clicked = scope['view_screen'](':99', click_label='Review queue')
            absent = scope['view_screen'](':99', click_label='Review queue', region=[0, 0, 300, 300], keys=['Return'])
        self.assertEqual(command.call_args_list[2].args[0][-5:], ['mousemove', '146', '695', 'click', '1'])
        self.assertEqual(clicked['clicked_label'],
                         {'text': 'Review queue', 'center': [146, 695], 'line_text': 'Schedule | Review queue'})
        self.assertEqual(clicked['frame_sha256'], signature)
        self.assertEqual(absent['action_error'], 'label_not_found')
        self.assertFalse(any('Return' in call.args[0] for call in command.call_args_list))

    def test_x11_whole_label_distinguishes_opposite_actions(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        header = 'block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
        positive = ('1\t1\t1\t80\t90\t45\t16\t93\tChấp\n'
                    '1\t1\t1\t130\t90\t48\t16\t93\tthuận\n')
        negative = ('2\t1\t1\t44\t170\t60\t16\t93\tKhông\n'
                    '2\t1\t1\t110\t170\t45\t16\t93\tchấp\n'
                    '2\t1\t1\t160\t170\t48\t16\t93\tthuận\n')

        def execute(command, **kwargs):
            return header + positive + negative if command[0] == 'tesseract' else ''

        commands = Mock(side_effect=execute)
        with patch('time.sleep'), patch('shutil.which', return_value='/usr/bin/tesseract'), patch.dict(
            scope, execute=commands, screen_image=Mock(return_value={'size': [800, 720]}),
        ):
            ambiguous = scope['view_screen'](':99', click_label='thuận')
            clicked = scope['view_screen'](':99', click_label='Chấp thuận')
            absent = scope['view_screen'](':99', click_label='Chấp thuận', whole_label=True,
                                          region=[0, 150, 300, 100])
        self.assertEqual(ambiguous['action_error'], 'label_ambiguous')
        self.assertEqual(ambiguous['label_candidates'][1]['line_text'], 'Không chấp thuận')
        self.assertEqual(clicked['clicked_label'], {'text': 'Chấp thuận', 'center': [129, 98]})
        self.assertEqual(absent['action_error'], 'label_not_found')
        presses = [call.args[0][-5:] for call in commands.call_args_list if 'xdotool' in call.args[0]]
        self.assertEqual(presses, [['mousemove', '129', '98', 'click', '1']])

    def test_x11_captures_every_row_in_a_read_batch(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        commands = Mock(return_value='')
        region = [220, 40, 320, 460]
        images = Mock(side_effect=[{'image_base64': image} for image in ('one', 'two', 'three')])
        with patch('time.sleep'), patch.dict(scope, execute=commands, screen_image=images):
            result = scope['view_screen'](':99', clicks=[[100, 90], [100, 111], [100, 132]],
                                          region=region, capture_each_click=True)
        self.assertEqual([(frame['after_action'], frame['image_base64']) for frame in result['checkpoints']],
                         [(1, 'one'), (2, 'two')])
        self.assertEqual((result['after_action'], result['image_base64']), (3, 'three'))
        self.assertTrue(all(call.kwargs['region'] == region for call in images.call_args_list))
        actions = [call.args[0] for call in commands.call_args_list]
        self.assertEqual([command[0] for command in actions], ['env', 'import'] * 3 + ['identify'])

    def test_x11_short_save_label_allows_one_ocr_typo_in_the_last_word(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        header = 'block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
        first = '1\t1\t1\t380\t44\t95\t14\t91\tLuu ban men\n'
        second = '1\t1\t2\t400\t83\t95\t14\t91\tLuu ban mới\n'
        opposite = '1\t1\t1\t380\t44\t95\t14\t91\tHuy ban mei\n'
        query = 'Lưu bản mới'
        find = scope['screen_label_positions']
        kwargs = {'allow_ocr_typo': True, 'whole_label': True}

        self.assertEqual(find(header + first, query, **kwargs), [])
        close = first.replace('men', 'mei')
        self.assertEqual(find(header + close, query, **kwargs), [{'text': 'Luu ban mei', 'center': [427, 51]}])
        self.assertEqual(find(header + close + second, query, **kwargs),
                         [{'text': 'Luu ban mới', 'center': [447, 90]}])
        self.assertEqual(find(header + opposite, query, **kwargs), [])
        self.assertEqual(find(header + close, query, allow_ocr_typo=True), [])

    def test_x11_drag_releases_the_scrollbar_before_capturing(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        commands = Mock(return_value='')
        with patch('time.sleep'), patch.dict(
            scope, execute=commands, screen_image=Mock(return_value={'size': [800, 720]}),
        ):
            scope['view_screen'](':99', drag=[[285, 680], [710, 680]])
        actions = [call.args[0] for call in commands.call_args_list]
        self.assertEqual(actions[0][-14:], ['mousemove', '285', '680', 'mousedown', '1', 'sleep', '0.15',
                                            'mousemove', '710', '680', 'sleep', '0.15', 'mouseup', '1'])
        self.assertEqual(actions[1][:3], ['import', '-display', ':99'])

    def test_x11_preserves_the_click_when_capture_region_crosses_the_screen_edge(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        screen_size = [960, 640]

        def execute(command, **options):
            if command[0] == 'import':
                Path(command[-1]).write_bytes(b'\0' * 16 + b''.join(size.to_bytes(4, 'big') for size in screen_size))
            return ''

        def render(path, *, region):
            return {'size': screen_size, 'region': region, 'image_base64': 'c2NyZWVu'}

        commands = Mock(side_effect=execute)
        image = Mock(side_effect=render)
        with patch('time.sleep'), patch.dict(scope, execute=commands, view_image=image):
            crossing = scope['view_screen'](':99', click=[420, 380], region=[240, 360, 800, 400], labels=False)
            outside = scope['view_screen'](':99', region=[960, 360, 80, 100], labels=False)

        self.assertEqual(crossing['region'], [240, 360, 720, 280])
        self.assertEqual(crossing['requested_region'], [240, 360, 800, 400])
        self.assertIsNone(outside['region'])
        self.assertEqual(outside['requested_region'], [960, 360, 80, 100])
        presses = [call.args[0][-5:] for call in commands.call_args_list if 'xdotool' in call.args[0]]
        self.assertEqual(presses, [['mousemove', '420', '380', 'click', '1']])

    def test_x11_rereads_a_missing_menu_label_at_larger_scale(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        header = 'block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
        original = header + '1\t1\t1\t134\t96\t40\t16\t93\tIRETURN\n'
        enlarged = header + '1\t1\t1\t102\t48\t120\t48\t93\tRETURN\n'
        commands = Mock(side_effect=[original, enlarged])
        region = [100, 80, 140, 145]
        clipped = [100, 80, 140, 100]
        crop = Mock(return_value={'image_base64': 'Y3JvcA=='})
        with TemporaryDirectory() as tmp, patch('shutil.which', return_value='/usr/bin/tesseract'), patch.dict(
            scope, execute=commands, view_image=crop,
        ):
            path = Path(tmp) / 'screen.png'
            path.write_bytes(b'\0' * 16 + (400).to_bytes(4, 'big') + (180).to_bytes(4, 'big'))
            matches = scope['x11_label_matches'](path, 'RETURN', region)
        self.assertEqual(matches, [{'text': 'RETURN', 'center': [154, 104]}])
        crop.assert_called_once_with(path, region=clipped)
        self.assertEqual(commands.call_args.kwargs['stdin'], b'crop')

    def test_x11_menu_border_tolerance_is_limited_to_verified_selection(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        tsv = ('block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
               '1\t1\t1\t134\t96\t40\t16\t93\tIRETURN_TO_QUEUE\n'
               '2\t1\t1\t134\t120\t40\t16\t93\tXRETURN_TO_QUEUE')
        parser = scope['screen_label_positions']
        self.assertEqual(parser(tsv, 'RETURN_TO_QUEUE'), [])
        self.assertEqual(parser(tsv, 'RETURN_TO_QUEUE', menu_edge=True),
                         [{'text': 'IRETURN_TO_QUEUE', 'center': [154, 104]}])

    def test_x11_click_label_limits_ocr_install_recovery_to_one_attempt(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        error = scope['ReadError']('dependency_unavailable', 'no OCR')
        install = Mock(side_effect=error)

        def execute(command, **kwargs):
            if command[0] == 'tesseract':
                raise error
            return ''

        with TemporaryDirectory() as root, patch('shutil.which', return_value=None), patch.dict(
            scope, Path=lambda value: Path(root) / 'retry' if value == '/tmp/vnpt-x11-ocr-retried' else Path(value),
            execute=execute, ensure_ocr=install, screen_image=Mock(return_value={'size': [800, 720]}),
        ):
            for _ in range(2):
                result = scope['view_screen'](':99', click_label='Review queue')
                self.assertEqual(result['action_error'], 'label_unavailable')
                self.assertEqual(result['label_error'], 'no OCR')
        install.assert_called_once_with('eng', update_timeout=24, install_timeout=30)

    def test_x11_option_opens_menu_and_ignores_matching_text_in_closed_control(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        commands = Mock(return_value='')
        current = {'text': 'KEEP', 'center': [180, 413]}
        option = {'text': 'KEEP', 'center': [180, 460]}
        with patch('time.sleep'), patch.dict(
            scope, execute=commands, screen_image=Mock(return_value={'size': [800, 720]}),
            x11_label_matches=Mock(side_effect=[[current, option], [current], [current]]),
            x11_clip_region=Mock(return_value=[0, 200, 420, 400]),
        ):
            result = scope['view_screen'](':99', clicks=[[100, 82], [185, 413]], option='KEEP')
            missed = scope['view_screen'](':99', click=[185, 413], option='KEEP')
        self.assertEqual(result['selected_option'], option)
        self.assertEqual(missed['action_error'], 'label_not_found')
        args = [call.args[0] for call in commands.call_args_list]
        self.assertEqual(args[0][-5:], ['mousemove', '100', '82', 'click', '1'])
        self.assertEqual(args[1][:3], ['import', '-display', ':99'])
        self.assertEqual(args[2][-5:], ['mousemove', '185', '413', 'click', '1'])
        self.assertEqual(args[3][:3], ['import', '-display', ':99'])
        self.assertEqual(args[4][-5:], ['mousemove', '180', '460', 'click', '1'])
        self.assertEqual(args[5][:3], ['import', '-display', ':99'])
        self.assertEqual(sum('click' in command for command in args), 4)

    def test_x11_option_can_select_from_an_open_menu_in_a_specified_region(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        commands = Mock(return_value='')
        option = {'text': 'RETURN', 'center': [180, 460]}
        region = [110, 420, 110, 80]
        matches = Mock(return_value=[option])
        with patch('time.sleep'), patch.dict(
            scope, execute=commands, screen_image=Mock(return_value={'size': [800, 720]}),
            x11_label_matches=matches,
        ):
            result = scope['view_screen'](':99', option='RETURN', option_region=region)
        self.assertEqual(result['selected_option'], option)
        self.assertEqual(matches.call_args.args[2], region)
        presses = [call.args[0][-5:] for call in commands.call_args_list if 'xdotool' in call.args[0]]
        self.assertEqual(presses, [['mousemove', '180', '460', 'click', '1']])

    def test_x11_commits_only_after_reading_back_the_selected_option(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        option = {'text': 'RETURN', 'center': [165, 460]}
        verified = {'text': 'RETURN', 'center': [165, 413]}
        anchor = [205, 413]
        button = [180, 502]
        commands = Mock(return_value='')
        matches = Mock(side_effect=[[option], [verified], [option], []])
        with patch('time.sleep'), patch.dict(
            scope, execute=commands, screen_image=Mock(return_value={'size': [800, 720]}),
            x11_label_matches=matches, x11_clip_region=Mock(return_value=[0, 401, 385, 26]),
            x11_read_focused_code=Mock(return_value=None),
        ):
            applied = scope['view_screen'](':99', click=anchor, option='RETURN', commit_click=button)
            withheld = scope['view_screen'](':99', click=anchor, option='RETURN', commit_click=button)
        self.assertEqual(applied['option_read_back'], verified)
        self.assertEqual(applied['commit_click'], button)
        self.assertEqual(withheld['selected_option'], option)
        self.assertEqual(withheld['action_error'], 'selected_option_unverified')
        self.assertNotIn('commit_click', withheld)
        ordered = [call.args[0] for call in commands.call_args_list]
        self.assertEqual([command[0] for command in ordered[:8]],
                         ['import', 'env', 'import', 'env', 'env', 'import', 'env', 'import'])
        self.assertEqual(ordered[4][-3:], ['key', '--clearmodifiers', 'Tab'])
        self.assertEqual(ordered[6][-5:], ['mousemove', '180', '502', 'click', '1'])
        self.assertEqual(sum(command[-5:] == ordered[6][-5:] for command in ordered), 1)
        self.assertTrue(matches.call_args_list[1].kwargs['whole_label'])
        self.assertTrue(matches.call_args_list[0].kwargs['menu_edge'])
        self.assertFalse(matches.call_args_list[1].kwargs['menu_edge'])

    def test_x11_selects_from_an_open_menu_and_verifies_before_pressing_commit(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        selected = {'text': 'RETURN_TO_QUEUE', 'center': [280, 162]}
        confirmed = {'text': 'RETURN_TO_QUEUE', 'center': [280, 119]}
        region, button = [120, 154, 321, 17], [418, 119]

        def execute(command, **kwargs):
            if 'getmouselocation' in command:
                return 'X=368\nY=119\nSCREEN=0\nWINDOW=42\n'
            return ''

        commands = Mock(side_effect=execute)
        matches = Mock(side_effect=[[selected], [confirmed], [selected], []])
        with patch('time.sleep'), patch.dict(
            scope, execute=commands, screen_image=Mock(return_value={'size': [800, 600]}),
            x11_label_matches=matches, x11_clip_region=Mock(return_value=[128, 107, 420, 26]),
            x11_read_focused_code=Mock(return_value=None),
        ):
            applied = scope['view_screen'](':45', option=selected['text'], option_region=region, commit_click=button)
            withheld = scope['view_screen'](':45', option=selected['text'], option_region=region, commit_click=button)
        self.assertEqual(applied['option_read_back'], confirmed)
        self.assertEqual(applied['commit_click'], button)
        self.assertEqual(withheld['action_error'], 'selected_option_unverified')
        self.assertNotIn('commit_click', withheld)
        presses = [call.args[0][-5:] for call in commands.call_args_list if 'click' in call.args[0]]
        self.assertEqual(presses, [['mousemove', '280', '162', 'click', '1'],
                                   ['mousemove', '418', '119', 'click', '1'],
                                   ['mousemove', '280', '162', 'click', '1']])

    def test_x11_uses_visible_field_edges_to_fix_text_and_menu_points(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        width, height = 420, 160
        rgb = bytearray(bytes([245]) * 3 * width * height)

        def draw_pixel(x, y, color):
            offset = 3 * (y * width + x)
            rgb[offset:offset + 3] = bytes([color]) * 3

        for left, top, right, bottom in ((105, 60, 204, 80), (105, 100, 204, 120), (247, 60, 365, 80)):
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    draw_pixel(x, y, 174 if x in (left, right) or y in (top, bottom) else 255)
        for x, y in ((354, 68), (355, 69), (356, 70), (357, 69), (358, 68)):
            draw_pixel(x, y, 0)

        def execute(command, **kwargs):
            if command[0] == 'import':
                Path(command[-1]).write_bytes(b'fixture')
            elif command[0] == 'identify' and command[-2] == '%w %h':
                return '420 160'
            return ''

        commands = Mock(side_effect=execute)
        option = {'text': 'REVIEW_REQUIRED', 'center': [285, 107]}
        verified = {'text': 'REVIEW_REQUIRED', 'center': [285, 70]}
        with (patch('time.sleep'), patch('subprocess.run', return_value=SimpleNamespace(returncode=0)),
              patch.dict(scope, execute=commands, screen_pixels=Mock(return_value=(rgb, width, height)),
                         screen_image=Mock(return_value={'size': [width, height]}),
                         x11_label_matches=Mock(side_effect=[[option], [verified]]),
                         x11_clip_region=Mock(return_value=[110, 57, 305, 26]))):
            text_edit = scope['view_screen'](':99', fields=[
                {'point': [85, 70], 'value': 'Ngọc'}, {'point': [85, 110], 'value': '42.300'},
            ])
            selection = scope['view_screen'](':99', click=[225, 70], option='REVIEW_REQUIRED', commit_click=[390, 70])
        self.assertEqual(text_edit['field_points'], [
            {'requested': [85, 70], 'point': [117, 70]}, {'requested': [85, 110], 'point': [117, 110]},
        ])
        self.assertEqual(selection['option_open_point'], {'requested': [225, 70], 'point': [357, 70]})
        self.assertEqual(selection['option_read_back'], verified)
        self.assertEqual(selection['commit_click'], [390, 70])
        presses = [call.args[0][-5:] for call in commands.call_args_list if 'click' in call.args[0]]
        self.assertEqual(presses, [['mousemove', x, y, 'click', '1'] for x, y in [
            ('117', '70'), ('117', '110'), ('357', '70'), ('285', '107'), ('390', '70'),
        ]])

    def test_x11_form_resolves_wide_fields_beyond_the_label_area(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        width, height = 760, 190
        rgb = bytearray(bytes([245, 245, 245]) * width * height)
        for left, top, right, bottom in (
            (326, 37, 642, 59), (319, 80, 625, 102), (225, 125, 350, 147), (385, 125, 533, 147),
        ):
            for y in range(top, bottom + 1):
                for x in range(left, right + 1):
                    offset = 3 * (y * width + x)
                    color = 174 if x in (left, right) or y in (top, bottom) else 255
                    rgb[offset:offset + 3] = bytes([color]) * 3

        self.assertIsNone(scope['nearby_text_field'](rgb, width, height, 130, 136, form_labels=True))

        def execute(command, **kwargs):
            if command[0] == 'import':
                Path(command[-1]).write_bytes(b'fixture')
            if command[0] == 'identify' and command[-2] == '%w %h':
                return '760 190'
            return ''

        commands = Mock(side_effect=execute)
        with (patch('time.sleep'), patch('subprocess.run', return_value=SimpleNamespace(returncode=0)),
              patch.dict(scope, execute=commands, screen_pixels=Mock(return_value=(rgb, width, height)),
                         screen_image=Mock(return_value={'size': [width, height]}))):
            withheld = scope['view_screen'](':43', fields=[
                {'point': [148, 91], 'value': 'Chi nhánh Bắc'}, {'point': [146, 136], 'value': '25,10'},
            ])
            self.assertFalse(any('xdotool' in call.args[0] for call in commands.call_args_list))
            result = scope['view_screen'](':43', fields=[
                {'point': [160, 48], 'value': '12,70'}, {'point': [148, 91], 'value': 'Chi nhánh Bắc'},
            ])

        self.assertEqual(withheld['action_error'], 'field_position_unverified')
        self.assertEqual(withheld['field_positions_to_check'], [[146, 136]])
        self.assertEqual(withheld['field_points'], [{'requested': [148, 91], 'point': [331, 91]}])
        self.assertNotIn('form_readback', withheld)
        self.assertEqual(result['field_points'], [
            {'requested': [160, 48], 'point': [338, 48]}, {'requested': [148, 91], 'point': [331, 91]},
        ])
        presses = [call.args[0][-5:] for call in commands.call_args_list if 'click' in call.args[0]]
        self.assertEqual(presses, [['mousemove', '338', '48', 'click', '1'], ['mousemove', '331', '91', 'click', '1']])

    def test_x11_reads_highlighted_code_on_a_single_line_and_requires_an_exact_match(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        binary = Mock(return_value=SimpleNamespace(returncode=0, stdout=b'contrast'))
        recognize = Mock(side_effect=['NEEDS_REVIEW\n', 'OTHER_REASON\n'])
        with patch('shutil.which', return_value='/usr/bin/convert'), patch('subprocess.run', binary), patch.dict(
            scope, execute=recognize, x11_clip_region=Mock(return_value=[440, 120, 180, 22]),
        ):
            read = scope['x11_read_focused_code']
            self.assertEqual(read(Path('/tmp/example.png'), 'NEEDS_REVIEW', [650, 133], [530, 170]),
                             {'text': 'NEEDS_REVIEW', 'center': [530, 133], 'read_mode': 'focused_field_line'})
            self.assertIsNone(read(Path('/tmp/example.png'), 'NEEDS_REVIEW', [650, 133], [530, 170]))
        self.assertIn('-negate', binary.call_args_list[0].args[0])
        self.assertEqual(recognize.call_args.kwargs['stdin'], b'contrast')

    def test_x11_recovered_read_back_reports_a_successful_commit(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        option = {'text': 'NEEDS_REVIEW', 'center': [160, 220]}
        recovered = {'text': 'NEEDS_REVIEW', 'center': [160, 180], 'read_mode': 'focused_field_line'}
        with patch('time.sleep'), patch.dict(
            scope, execute=Mock(return_value=''), screen_image=Mock(return_value={'size': [800, 720]}),
            x11_label_matches=Mock(side_effect=[[option], []]),
            x11_clip_region=Mock(return_value=[20, 165, 360, 26]),
            x11_read_focused_code=Mock(return_value=recovered),
        ):
            result = scope['view_screen'](':99', click=[250, 180], option='NEEDS_REVIEW', commit_click=[200, 275])
        self.assertEqual(result['commit_click'], [200, 275])
        self.assertEqual(result['option_read_back'], recovered)
        self.assertNotIn('action_error', result)
        self.assertNotIn('label_candidates', result)

    def test_x11_batch_reads_back_a_commit_and_stops_at_the_wrong_record(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        detail_region = [200, 50, 350, 400]
        list_region = [0, 50, 200, 300]
        row = [60, 90]

        def labels(text, point):
            return {'labels': [{'text': text, 'center': point}]}

        detail = labels('Record AB-1', [250, 160])
        before = labels('AB-1 pending', row)
        after = {**labels('AB-1 rejected', row), 'option_read_back': {'text': 'RETURN'}}
        wrong = labels('Record AB-3', [250, 160])
        screen = Mock(side_effect=[before, detail, before, after, before, wrong])
        with patch.dict(scope, view_screen=screen):
            result = scope['apply_screen_decisions'](
                ':99', region=detail_region, list_region=list_region, approve=[520, 100],
                reason_control=[520, 180], reject=[520, 220],
                items=[{'id': 'AB-1', 'row': [90, 60], 'reason': 'RETURN'}, {'id': 'AB-2', 'row': [60, 110]}],
            )
        self.assertEqual(result['action_error'], 'record_unverified')
        self.assertEqual(result['next_record'], 'AB-2')
        self.assertEqual(result['outcomes'][0]['after_row'], ['AB-1 rejected'])
        self.assertEqual(result['outcomes'][0]['option_read_back'], {'text': 'RETURN'})
        self.assertEqual(screen.call_args_list[1].kwargs['click'], row)
        self.assertEqual(screen.call_args_list[3].kwargs,
                         {'click': [520, 180], 'option': 'RETURN', 'commit_click': [520, 220], 'region': list_region})
        self.assertEqual(screen.call_count, 6)

    def test_x11_approval_stops_at_a_possible_clipped_rejection_mark(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        rule = {'text': 'HỒ SƠ HẾT HẠN', 'reason': 'HO_SO_HET_HAN'}
        match = scope['x11_mark_matches']
        self.assertEqual(match('HO SO HET H', [rule], clipped=False), [])
        self.assertEqual(match('HO SO HOP LE', [rule], clipped=True), [])
        marks = match('HO SO HET H', [rule], clipped=True)
        self.assertEqual(marks, [{**rule, 'ocr': 'HO SO HET H', 'clipped': True}])
        screen = Mock(return_value={'labels': [{'text': 'Record AB-1', 'center': [250, 160]}],
                                    'document_marks': marks})
        with patch.dict(scope, view_screen=screen):
            result = scope['apply_screen_decisions'](
                ':99', region=[200, 50, 350, 400], list_region=[0, 50, 200, 300],
                approve=[520, 100], reject_marks=[rule], items=[{'id': 'AB-1', 'row': [60, 90]}],
            )
        self.assertEqual(result['action_error'], 'record_mark_conflict')
        self.assertEqual(result['next_record'], 'AB-1')
        self.assertEqual(result['outcomes'], [])
        self.assertEqual(screen.call_count, 2)
        self.assertTrue(screen.call_args.kwargs['full_height_marks'])

    def test_x11_batch_extends_a_clipped_detail_and_reads_the_list_status_column(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        row = [67, 109]
        pending = {'labels': [{'text': 'AB-7', 'center': row}, {'text': 'Chờ duyệt', 'center': [391, 109]}]}
        updated = {'labels': [{'text': 'AB-7', 'center': row}, {'text': 'Đã duyệt', 'center': [391, 109]}]}
        clipped = {'size': [1280, 800], 'labels': [{'text': 'Tổng tiền', 'center': [675, 281]}]}
        detail = {'labels': [{'text': 'Hồ sơ AB-7', 'center': [594, 142]}]}
        screen = Mock(side_effect=[pending, clipped, detail, pending, updated])
        with patch.dict(scope, view_screen=screen):
            result = scope['apply_screen_decisions'](
                ':99', region=[520, 175, 350, 420], list_region=[10, 60, 350, 180],
                approve=[900, 84], items=[{'id': 'AB-7', 'row': row}],
            )
        self.assertEqual(screen.call_args_list[2].kwargs, {'region': [520, 0, 350, 595]})
        self.assertEqual(screen.call_args_list[-1].kwargs['region'], [10, 60, 510, 180])
        self.assertEqual(result['outcomes'], [{'id': 'AB-7', 'before_row': ['AB-7', 'Chờ duyệt'],
                                               'after_row': ['AB-7', 'Đã duyệt']}])

    def test_x11_batch_withholds_lower_priority_reason_if_required_document_is_missing(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        rule = {'field': 'Biên lai kèm theo', 'threshold': 4000, 'inclusive': False,
                'reason': 'THIEU_BIEN_LAI', 'lower_priority': ['VUOT_SO_DU']}
        detail = {'labels': [{'text': 'Record AB-1', 'center': [250, 160]},
                             {'text': 'Bién lai kem theo:', 'center': [300, 180]},
                             {'text': '(khéng cé)', 'center': [425, 181]}]}
        before = {'labels': [{'text': 'Waiting', 'center': [90, 90]}]}
        after = {'labels': [{'text': 'Rejected', 'center': [90, 90]}]}
        screen = Mock(side_effect=[before, detail, before, detail, before, after])
        options = {'region': [200, 50, 350, 400], 'list_region': [0, 50, 200, 300],
                   'reason_control': [520, 180], 'reject': [520, 220], 'required_document_field': rule}
        item = {'id': 'AB-1', 'row': [60, 90], 'amount': 4100}
        with patch.dict(scope, view_screen=screen):
            apply = scope['apply_screen_decisions']
            conflict = apply(':99', **options, items=[{**item, 'reason': 'VUOT_SO_DU'}])
            self.assertEqual(screen.call_count, 2)
            accepted = apply(':99', **options, items=[{**item, 'reason': 'THIEU_BIEN_LAI'}])
        self.assertEqual(conflict['action_error'], 'required_document_missing')
        self.assertEqual(conflict['document_field']['reason'], 'THIEU_BIEN_LAI')
        self.assertEqual(accepted['outcomes'][0]['after_row'], ['Rejected'])

    def test_observes_state_after_a_partial_sequence_without_resending(self):
        requests = []
        png = b'\x89PNG\r\n\x1a\nmock-screen'

        class Service(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_POST(self):
                action = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                requests.append((self.path, self.headers['Authorization'], action))
                if action['type'] == 'key':
                    self.send_response(422)
                    self.end_headers()
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def do_GET(self):
                requests.append((self.path, self.headers['Authorization']))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(png)

        # Execute the shipped container code with temporary screen and token fixtures.
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 14
        token.read_text.return_value = 'temporary-test'

        def read_screen(path, **kwargs):
            self.assertEqual(Path(path).read_bytes(), png)
            self.assertFalse(kwargs['coordinates'])
            return {'size': [1280, 720], 'image_base64': 'screen'}

        with TemporaryDirectory() as directory, HTTPServer(('127.0.0.1', 0), Service) as server:
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                with (patch.dict(scope, safe_path=lambda _path: token, screen_image=read_screen),
                      patch('tempfile.mkdtemp', side_effect=lambda **_kwargs: mkdtemp(dir=directory))):
                    result = scope['remote_desktop'](
                        f'http://127.0.0.1:{server.server_port}', '/app/.desktop_token',
                        actions=[{'type': 'click', 'x': 10, 'y': 20}, {'type': 'wait', 'ms': 0},
                                 {'type': 'capture'}, {'type': 'key', 'keys': ['Ctrl', 'minus']},
                                 {'type': 'click', 'x': 30, 'y': 40}], delay_ms=0,
                    )
                    self.assertEqual(Path(result['path']).read_bytes(), png)
                    self.assertEqual(Path(result['checkpoints'][0]['path']).read_bytes(), png)
                    first_requests = requests.copy()
                    requests.clear()
                    final_capture = scope['remote_desktop'](
                        f'http://127.0.0.1:{server.server_port}', '/app/.desktop_token',
                        actions=[{'type': 'click', 'x': 10, 'y': 20}, {'type': 'capture'}], delay_ms=0,
                    )
            finally:
                server.shutdown()
                worker.join()
        self.assertEqual([row[0] for row in first_requests], ['/v1/action', '/v1/screenshot', '/v1/action', '/v1/screenshot'])
        self.assertTrue(all(row[1] == 'Bearer temporary-test' for row in first_requests))
        self.assertEqual(first_requests[2][2], {'type': 'key', 'keys': ['ctrl', '-']})
        self.assertEqual(result['actions_applied'], 3)
        self.assertEqual(result['image_base64'], 'screen')
        self.assertNotIn('temporary-test', str(result))
        self.assertEqual([row[0] for row in requests], ['/v1/action', '/v1/screenshot'])
        self.assertEqual(final_capture['actions_applied'], 2)
        self.assertNotIn('checkpoints', final_capture)

    def test_crop_label_coordinates_remain_relative_to_the_desktop(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        bitmap = {'size': [1280, 720], 'image_base64': 'cG5n'}
        labels = [{'text': 'Chọn', 'center': [120, 60]}]
        with (TemporaryDirectory() as tmp, patch('shutil.which', return_value='/usr/bin/tesseract'),
              patch.dict(scope, view_image=Mock(return_value=bitmap), execute=Mock(return_value='tsv'),
                         screen_label_positions=Mock(return_value=labels))):
            path = Path(tmp) / 'screen.png'
            path.write_bytes(b'\0' * 16 + b''.join(size.to_bytes(4, 'big') for size in bitmap['size']))
            result = scope['screen_image'](path, region=[90, 40, 100, 50],
                                           coordinates=True, labels=True, crop_labels=True)
        self.assertEqual(result['labels'], [{'text': 'Chọn', 'center': [130, 60]}])

    def test_tesseract_quote_does_not_swallow_following_table_rows(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        tsv = ('level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n'
               '5\t1\t1\t1\t1\t1\t100\t200\t20\t14\t90\t"\n'
               '5\t1\t1\t1\t2\t1\t12\t240\t52\t16\t95\tREF-12\n'
               '5\t1\t1\t1\t3\t1\t12\t264\t52\t16\t95\tREF-13\n')
        positions = scope['screen_label_positions'](tsv, 'REF-13')
        self.assertEqual(positions, [{'text': 'REF-13', 'center': [38, 272]}])

    def test_remote_ocr_retries_an_early_timeout_only_if_ocr_is_missing(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        for elapsed, installed, expected_calls in ((20, None, 2), (20, '/usr/bin/tesseract', 1), (62, None, 1)):
            with self.subTest(elapsed=elapsed, installed=installed):
                setup = Mock(side_effect=[TimeoutExpired(['apt-get'], elapsed), None])
                with (patch.dict(scope, ensure_ocr=setup, time=SimpleNamespace(monotonic=Mock(side_effect=[0, elapsed]))),
                      patch('shutil.which', return_value=installed)):
                    result = scope['prepare_remote_ocr'](False)
                self.assertEqual(setup.call_count, expected_calls)
                self.assertTrue(setup.call_args_list[0].kwargs['skip_metadata'])
                if expected_calls == 2:
                    self.assertIn('đã sẵn sàng', result)
                    self.assertEqual(setup.call_args.kwargs, {
                        'update_timeout': 25, 'install_timeout': 30, 'skip_metadata': True,
                    })

    def test_browser_pdf_uses_body_ocr_and_keeps_the_screenshot(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        pdf_view = {'size': [1280, 720], 'labels': [{'text': 'site.local/visible.pdf', 'center': [220, 64]}]}
        ocr = Mock(return_value='Quy tắc hiển thị trong tài liệu')
        with (TemporaryDirectory() as directory, patch('tempfile.mkdtemp', return_value=directory),
              patch.dict(scope, fetch_screen=Mock(return_value=b'screenshot'),
                         screen_image=Mock(return_value=pdf_view), image_text=ocr)):
            result = scope['capture_frame'](Mock(), 'http://screen.local', {}, 'vie+eng', None)
            self.assertEqual(Path(result['path']).read_bytes(), b'screenshot')
        self.assertEqual(result['document_text'], 'Quy tắc hiển thị trong tài liệu')
        self.assertEqual(ocr.call_args.args[1:4], ('vie+eng', 6, (0, 130, 1280, 590)))

    def test_initial_browser_address_requires_two_agreeing_ocr_reads(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        frame = {'size': [1280, 720], 'path': '/tmp/test.png'}
        address = 'Not secure work.local:8040/process?view=open'
        with (patch('shutil.which', return_value='/usr/bin/tesseract'),
              patch.dict(scope, image_text=Mock(side_effect=[address, '', address]))):
            self.assertEqual(scope['browser_location'](frame), 'http://work.local:8040/process?view=open')
        queue = 'Not secure work.local:8040/#/records/pending'
        with (patch('shutil.which', return_value='/usr/bin/tesseract'),
              patch.dict(scope, image_text=Mock(side_effect=[queue, queue]))):
            self.assertEqual(scope['browser_location'](frame), 'http://work.local:8040/#/records/pending')
        with (patch('shutil.which', return_value='/usr/bin/tesseract'),
              patch.dict(scope, image_text=Mock(side_effect=[address, address.replace('8040', '8048'), '']))):
            self.assertIsNone(scope['browser_location'](frame))

    def test_return_to_start_only_types_when_a_browser_is_visible(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'example-token'
        send = Mock(return_value=True)
        png = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + pack('!II', 1280, 720)
        url = 'http://work.local:8040/records'
        actions = physical_actions({'type': 'return_to_start'}, start_url=url)
        timed = {'type': 'return_to_start', 'ms': 350}
        self.assertTrue(valid_action(timed))
        self.assertEqual(physical_actions(timed, start_url=url), [*actions, {'type': 'wait', 'ms': 350}])
        for browser_seen in (False, True):
            with self.subTest(browser_seen=browser_seen):
                send.reset_mock()
                with patch.dict(scope, safe_path=lambda _path: token, build_opener=Mock(), send_screen_action=send,
                                fetch_screen=Mock(return_value=png), capture_frame=Mock(return_value={'size': [1280, 720]}),
                                visible_task_browser=Mock(side_effect=[False, browser_seen]), sleep=Mock()):
                    result = scope['remote_desktop']('http://screen.local', '/app/token', actions=actions, delay_ms=0)
                self.assertEqual(result['ok'], browser_seen)
                sent = [call.args[3] for call in send.call_args_list]
                self.assertEqual(sent[0], {'type': 'key', 'keys': ['alt', 'tab']})
                self.assertEqual(sent[1:], [{'type': 'click', 'x': 500, 'y': 63}, *actions[1:]] if browser_seen else [])

    def test_click_link_distinguishes_an_underlined_link_from_the_same_label_in_a_menu(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        width, height = 100, 200
        rgb = bytearray([255]) * (3 * width * height)
        for x in range(18, 59):
            offset = 3 * (155 * width + x)
            rgb[offset:offset + 3] = bytes([10, 90, 180])
        labels = [{'text': 'Hộp thư', 'center': [40, 100], 'bounds': [18, 95, 59, 105]},
                  {'text': 'Hộp thư', 'center': [40, 150], 'bounds': [18, 135, 59, 165]}]
        with patch.dict(scope, execute=Mock(), screen_label_positions=Mock(return_value=labels),
                        screen_pixels=Mock(return_value=(rgb, width, height))):
            matches = scope['find_screen_labels'](b'png', 'Hộp thư', 'vie+eng', None, monotonic() + 7,
                                                  link_only=True)
        self.assertEqual(matches, [{'text': 'Hộp thư', 'center': [40, 150]}])

    def test_small_label_ocr_falls_back_to_an_enlarged_crop_and_maps_coordinates(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        png = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + pack('!II', 1280, 720)
        execute = Mock(side_effect=['unreadable', '', 'enlarged'])
        positions = Mock(side_effect=[[], [{'text': 'HS-14', 'center': [68, 42]}]])
        with (patch('shutil.which', return_value='/usr/bin/convert'),
              patch.dict(scope, execute=execute, screen_label_positions=positions)):
            matches = scope['find_screen_labels'](png, 'HS-14', 'vie+eng', [150, 200, 230, 120], monotonic() + 7)
        self.assertEqual(matches, [{'text': 'HS-14', 'center': [184, 221]}])
        self.assertIn('230x120+150+200', execute.call_args_list[1].args[0])

    def test_small_link_still_requires_an_underline_after_enlargement(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        width, height = 160, 220
        png = b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\x0dIHDR' + pack('!II', width, height)
        rgb = bytearray([255]) * (3 * width * height)
        rgb[3 * (150 * width + 34):3 * (150 * width + 66)] = bytes([10, 90, 180]) * 32
        bounds = {'text': 'REF-12', 'center': [60, 52], 'bounds': [28, 40, 92, 60]}
        with (patch('shutil.which', return_value='/usr/bin/convert'),
              patch.dict(scope, execute=Mock(side_effect=['', '', '']),
                         screen_label_positions=Mock(side_effect=[[], [], [bounds]]),
                         screen_pixels=Mock(return_value=(rgb, width, height)))):
            matches = scope['find_screen_labels'](png, 'REF-12', 'eng', [20, 120, 80, 60], monotonic() + 7,
                                                  link_only=True)
        self.assertEqual(matches, [{'text': 'REF-12', 'center': [50, 146]}])

    def test_wrapped_identifier_requires_both_link_fragments_and_reports_the_aligned_row(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        width, height = 300, 220
        rgb = bytearray([255]) * (3 * width * height)
        labels = [
            {'text': 'REF-', 'center': [31, 130], 'bounds': [20, 124, 43, 138]},
            {'text': '1242', 'center': [34, 150], 'bounds': [20, 144, 48, 158]},
        ]
        match = {'text': 'REF-1242', 'center': [34, 150], 'row_y': 140}
        with patch.dict(scope, execute=Mock(return_value='tsv'), screen_pixels=Mock(return_value=(rgb, width, height)),
                        screen_label_positions=Mock(side_effect=[[], labels, [], labels])):
            rgb[3 * (138 * width + 20):3 * (138 * width + 43)] = bytes([10, 90, 180]) * 23
            find = scope['find_screen_labels']
            self.assertEqual(find(b'png', 'REF-1242', 'eng', None, monotonic() + 7, link_only=True), [])
            rgb[3 * (158 * width + 20):3 * (158 * width + 48)] = bytes([10, 90, 180]) * 28
            self.assertEqual(find(b'png', 'REF-1242', 'eng', None, monotonic() + 7, link_only=True), [match])
        cells = [{'text': text, 'center': [x, 140]} for x, text in (
            (120, 'Audit Division'), (235, 'Annual request'), (290, 'Pending'))]
        scope_match = matching_task_labels('Process **Audit Division**.', cells, [match])[0]
        self.assertEqual(scope_match['same_row'][0], match)

    def test_opening_a_scoped_wrapped_link_looks_up_the_link_again_and_keeps_both_views(self):
        action = {'type': 'click_link', 'text': 'REF-1242'}
        link = {'text': 'REF-1242', 'center': [34, 150], 'row_y': 140}
        labels = [{'text': text, 'center': [x, 140]} for x, text in (
            (120, 'Audit Division'), (235, 'Annual request'), (290, 'Pending'))]
        screen = {'region': None, 'link_labels': [link], 'labels': labels}
        instruction = 'Process **Audit Division**.'

        args = json.dumps({'actions': [action], 'delay_ms': 1000})
        adapted = wrapped_record_open(args, screen, instruction)
        self.assertEqual(adapted, {'actions': [{'type': 'open_detail', 'text': 'REF-1242'}], 'delay_ms': 1000})
        open_action, = adapted['actions']
        self.assertTrue(valid_action(open_action))
        self.assertFalse(valid_action({**open_action, 'x': 34}))
        steps = physical_actions(open_action)
        self.assertEqual(steps[0], action)
        self.assertEqual([step['type'] for step in steps], ['click_link', 'require_record', 'capture', 'key'])
        prefix = json.dumps({'actions': [{'type': 'click', 'x': 31, 'y': 130}], 'delay_ms': 1000})
        self.assertEqual(wrapped_record_open(prefix, screen, instruction), adapted)
        at_center = json.dumps({'actions': [{**action, 'center': [34, 150], 'capture': True}], 'delay_ms': 1000})
        self.assertEqual(wrapped_record_open(at_center, screen, instruction), adapted)
        off_center = json.dumps({'actions': [{**action, 'center': [34, 165]}]})
        self.assertIsNone(wrapped_record_open(off_center, screen, instruction))
        gap = json.dumps({'actions': [{'type': 'click', 'x': 31, 'y': 140}]})
        self.assertIsNone(wrapped_record_open(gap, screen, instruction))
        self.assertIsNone(wrapped_record_open(args, screen, 'Process **Other Division**.'))
        self.assertIsNone(wrapped_record_open(args, {**screen, 'region': [0, 0, 300, 220]}, instruction))
        self.assertIsNone(wrapped_record_open(args, {**screen, 'link_labels': [link, {**link, 'center': [60, 380]}]},
                                             instruction))
        self.assertIsNone(wrapped_record_open(json.dumps({'actions': [action, {'type': 'capture'}]}), screen, instruction))

    def test_filled_control_reads_light_text_separately_from_page_labels(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        width, height = 280, 220
        rgb = bytearray([255]) * (3 * width * height)
        for y in range(119, 146):
            offset = 3 * (y * width + 45)
            rgb[offset:offset + 3 * 80] = bytes([37, 99, 235]) * 80
        for y in range(129, 136):
            offset = 3 * (y * width + 64)
            rgb[offset:offset + 3 * 35] = bytes([255, 255, 255]) * 35
        ocr = Mock(return_value=' Xác nhận\n')
        with (patch('shutil.which', return_value='/usr/bin/tesseract'),
              patch.dict(scope, screen_pixels=Mock(return_value=(rgb, width, height)), execute=ocr)):
            controls = scope['visible_controls'](b'png', 'vie+eng')
        self.assertEqual(controls, [{'text': 'Xác nhận', 'center': [85, 132], 'bounds': [45, 119, 125, 146],
                                     'kind': 'button'}])
        header, bitmap = ocr.call_args.kwargs['stdin'].split(b'\n255\n', 1)
        self.assertEqual(header, b'P5\n164 62')
        self.assertIn(bytes([0]) * 70, bitmap)

    def test_fill_label_uses_the_field_on_the_same_row(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        width, height = 530, 250
        rgb = bytearray([255]) * (3 * width * height)
        for top in (115, 155):
            for y in range(top, top + 29):
                for x in range(265, 450):
                    if y in (top, top + 28) or x in (265, 449):
                        offset = 3 * (y * width + x)
                        rgb[offset:offset + 3] = bytes([118, 118, 118])
        action = {'type': 'fill_label', 'text': 'Mã lý do', 'values': ['OUTSIDE_WINDOW']}
        focus, select_all, insert = physical_actions(action)
        self.assertEqual(select_all, {'type': 'key', 'keys': ['ctrl', 'a']})
        self.assertEqual(insert, {'type': 'type', 'text': 'OUTSIDE_WINDOW'})
        with (patch('shutil.which', return_value=None),
              patch.dict(scope, screen_pixels=Mock(return_value=(rgb, width, height)),
                         find_screen_labels=Mock(return_value=[{'text': 'Mã lý do', 'center': [29, 169]}]))):
            matches = scope['control_matches'](b'png', focus, 'eng', monotonic() + 7)
        self.assertEqual(matches, [{'text': 'Mã lý do', 'center': [357, 169], 'bounds': [265, 155, 450, 184],
                                    'kind': 'field'}])

    def test_fill_label_checks_pale_outlines_only_when_the_label_matches_exactly(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        width, height = 560, 290
        rgb = bytearray([255]) * (3 * width * height)
        for top in (128, 186):
            for y in range(top, top + 32):
                for x in range(180, 390):
                    if y in (top, top + 31) or x in (180, 389):
                        pixel = 3 * (y * width + x)
                        rgb[pixel:pixel + 3] = bytes([225, 225, 228])
        label = {'text': 'Lý do trả lại', 'center': [92, 202]}
        find = Mock(return_value=[label])
        focus = {'type': 'focus_label', 'text': label['text']}
        with (patch('shutil.which', return_value=None),
              patch.dict(scope, screen_pixels=Mock(return_value=(rgb, width, height)), find_screen_labels=find)):
            matches = scope['control_matches'](b'png', focus, 'vie+eng', monotonic() + 7)
            self.assertEqual(matches, [{**label, 'center': [285, 202], 'bounds': [180, 186, 390, 218], 'kind': 'field'}])
            find.return_value = [label, {**label, 'center': [92, 144]}]
            self.assertEqual(scope['control_matches'](b'png', focus, 'vie+eng', monotonic() + 7), [])

    def test_click_control_refuses_to_choose_between_two_matching_buttons(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        first = {'text': 'Xác nhận', 'center': [300, 220], 'kind': 'button'}
        second = {**first, 'center': [500, 310]}
        action = {'type': 'click_control', 'text': 'Xác nhận'}
        with patch.dict(scope, visible_controls=Mock(return_value=[first, second])):
            self.assertEqual(scope['control_matches'](b'png', action, 'vie+eng', monotonic() + 7), [first, second])
            action['region'] = [270, 200, 65, 40]
            self.assertEqual(scope['control_matches'](b'png', action, 'vie+eng', monotonic() + 7), [first])

    def test_click_control_matches_an_observed_button_with_a_changing_count(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        counted = {'text': 'Lưu (2}', 'center': [120, 220], 'kind': 'button'}
        exact = {**counted, 'text': 'Lưu', 'center': [210, 220]}
        other = {**counted, 'text': 'Lưu hồ sơ (2)', 'center': [300, 220]}
        action = {'type': 'click_control', 'text': 'Lưu'}
        controls = Mock(side_effect=[[counted, other], [counted, exact, other], [counted, {**counted, 'text': 'Lưu (3)'}]])
        with patch.dict(scope, visible_controls=controls):
            matches = scope['control_matches']
            self.assertEqual(matches(b'png', action, 'vie+eng', monotonic() + 7), [counted])
            self.assertEqual(matches(b'png', action, 'vie+eng', monotonic() + 7), [exact])
            self.assertEqual(len(matches(b'png', action, 'vie+eng', monotonic() + 7)), 2)

        stale = {**action, 'text': 'Lưu (1)'}
        newest = {**counted, 'text': 'Lưu (4}'}
        with patch.dict(scope, visible_controls=Mock(return_value=[exact, newest, other])):
            self.assertEqual(matches(b'png', stale, 'vie+eng', monotonic() + 7), [])
            self.assertEqual(matches(b'png', {**stale, 'allow_updated_save_count': True}, 'vie+eng', monotonic() + 7),
                             [newest])

    def test_visit_links_stops_if_the_list_did_not_return(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'example-token'
        endpoints = MagicMock()
        endpoints.open.return_value.__enter__.return_value.read.return_value = b'{"ok":true}'
        find = Mock(side_effect=[[{'text': 'HS-1', 'center': [40, 70]}], [], []])
        capture = Mock(side_effect=[{'path': '/tmp/first.png'}, {'path': '/tmp/end.png'}])
        actions = physical_actions({'type': 'visit_links', 'values': ['HS-1', 'HS-2'], 'text': 'Danh sách hồ sơ'})
        with patch.dict(scope, safe_path=lambda _path: token, build_opener=lambda *_args: endpoints,
                        fetch_screen=Mock(return_value=b'png'), find_screen_labels=find, capture_frame=capture,
                        sleep=Mock()):
            outcome = scope['remote_desktop']('http://screen.local', '/app/token', actions=actions)
        self.assertFalse(outcome['ok'])
        self.assertEqual(outcome['actions_applied'], 3)
        self.assertEqual(outcome['checkpoints'][0]['target_label'], 'HS-1')
        self.assertEqual(outcome['path'], '/tmp/end.png')
        self.assertEqual(find.call_args.args[1], 'HS-1')
        self.assertEqual(find.call_args.args[3], [0, 62, 80, 16])
        requested = [json.loads(call.args[0].data) for call in endpoints.open.call_args_list]
        self.assertEqual(requested, [{'type': 'click', 'x': 40, 'y': 70}, {'type': 'key', 'keys': ['alt', 'left']}])

    def test_link_with_observed_center_still_requires_a_matching_label_nearby(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'example-token'
        near = {'text': 'REF-78', 'center': [103, 152]}
        far = {'text': 'REF-78', 'center': [103, 209]}
        find = Mock(side_effect=[[near, far], [far]])
        send = Mock(return_value=True)
        actions = remote_action_list([{'type': 'click_link', 'text': 'REF-78', 'center': [107, 151]}])
        with patch.dict(scope, safe_path=lambda _path: token, build_opener=Mock(), send_screen_action=send,
                        fetch_screen=Mock(return_value=b'png'), find_screen_labels=find,
                        capture_frame=Mock(return_value={'path': '/tmp/end.png'}), sleep=Mock()):
            clicked = scope['remote_desktop']('http://screen.local', '/app/token', actions=actions, delay_ms=0)
            missed = scope['remote_desktop']('http://screen.local', '/app/token', actions=actions, delay_ms=0)
        self.assertTrue(clicked['ok'])
        self.assertFalse(missed['ok'])
        self.assertEqual(missed['matching_labels'], [far])
        self.assertIn('[103, 209]', missed['action_error'])
        send.assert_called_once()
        self.assertEqual(send.call_args.args[3], {'type': 'click', 'x': 103, 'y': 152})

    def test_positioned_label_and_button_clicks_require_a_current_nearby_match(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'fixture'
        near = {'text': 'Lưu', 'center': [205, 315]}
        moved = {'text': 'Lưu', 'center': [205, 388]}
        for kind, detector in (('click_label', 'find_screen_labels'), ('click_control', 'control_matches')):
            with self.subTest(kind=kind):
                action = normalize_action({'type': kind, 'text': 'Lưu', 'center': [203, 313]})
                self.assertTrue(valid_action(action))
                self.assertFalse(valid_action({key: value for key, value in action.items() if key != 'y'}))
                send = Mock(return_value=True)
                with patch.dict(scope, safe_path=lambda _path: token, build_opener=Mock(), send_screen_action=send,
                                fetch_screen=Mock(return_value=b'png'), capture_frame=Mock(return_value={'path': '/tmp/end.png'}),
                                sleep=Mock(), **{detector: Mock(side_effect=[[near, moved], [moved]])}):
                    hit = scope['remote_desktop']('http://screen.local', '/app/token', actions=[action], delay_ms=0)
                    miss = scope['remote_desktop']('http://screen.local', '/app/token', actions=[action], delay_ms=0)
                self.assertTrue(hit['ok'])
                self.assertFalse(miss['ok'])
                self.assertEqual(miss['matching_labels'], [moved])
                send.assert_called_once()
                self.assertEqual(send.call_args.args[3], {'type': 'click', 'x': 205, 'y': 315})

    def test_visit_links_can_confirm_the_same_link_when_ocr_misses_the_list_heading(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'example-token'
        first = {'text': 'HS-1', 'center': [70, 140]}
        second = {'text': 'HS-2', 'center': [70, 170]}
        find = Mock(side_effect=[[first], [], [first], [second], [{'text': 'Danh sách', 'center': [200, 100]}]])
        capture = Mock(side_effect=[{'path': '/tmp/first.png'}, {'path': '/tmp/second.png'}, {'path': '/tmp/end.png'}])
        actions = physical_actions({'type': 'visit_links', 'values': ['HS-1', 'HS-2'], 'text': 'Danh sách hồ sơ'})
        with patch.dict(scope, safe_path=lambda _path: token, build_opener=Mock(), send_screen_action=Mock(return_value=True),
                        fetch_screen=Mock(return_value=b'png'), find_screen_labels=find, capture_frame=capture, sleep=Mock()):
            outcome = scope['remote_desktop']('http://screen.local', '/app/token', actions=actions, delay_ms=0)
        self.assertTrue(outcome['ok'])
        self.assertEqual([frame['target_label'] for frame in outcome['checkpoints']], ['HS-1', 'HS-2'])
        self.assertEqual(find.call_args_list[2].args[3], [30, 132, 80, 16])

    def test_visit_links_can_read_both_views_for_a_wrapped_record_id(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        token = Mock()
        token.is_relative_to.return_value = True
        token.stat.return_value.st_size = 12
        token.read_text.return_value = 'example-token'
        link = {'text': 'REQ-27', 'center': [46, 184], 'row_y': 175}
        find = Mock(side_effect=[[], [link], [{'center': [175, 105]}]])
        capture = Mock(side_effect=[{'path': '/tmp/top.png'}, {'path': '/tmp/bottom.png'}, {'path': '/tmp/list.png'}])
        send = Mock(return_value=True)
        actions = physical_actions({'type': 'visit_links', 'values': ['REQ-27'], 'text': 'Danh sách', 'scroll_detail': True})
        with patch.dict(scope, safe_path=lambda _path: token, build_opener=Mock(), send_screen_action=send,
                        fetch_screen=Mock(return_value=b'png'), find_screen_labels=find, capture_frame=capture, sleep=Mock()):
            outcome = scope['remote_desktop']('http://screen.local', '/app/token', actions=actions, delay_ms=0)
        self.assertTrue(outcome['ok'])
        self.assertEqual(find.call_args_list[1].kwargs, {'link_only': True})
        self.assertEqual([frame['path'] for frame in outcome['checkpoints']], ['/tmp/top.png', '/tmp/bottom.png'])
        self.assertEqual(send.call_args_list[0].args[3], {'type': 'click', 'x': 46, 'y': 184})

    def test_anchor_uses_the_matching_words_instead_of_the_center_of_a_whole_row(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        tsv = ('block_num\tpar_num\tline_num\tleft\ttop\twidth\theight\tconf\ttext\n'
               '1\t1\t1\t20\t30\t40\t10\t99\tChứng\n'
               '1\t1\t1\t70\t30\t15\t10\t99\ttừ\n'
               '1\t1\t1\t200\t30\t100\t10\t99\t12345')
        self.assertEqual(scope['screen_label_positions'](tsv, 'chung tu'),
                         [{'text': 'Chứng từ', 'center': [52, 35]}])
        self.assertEqual(scope['screen_label_positions'](tsv, 'không có'), [])
        attachment = tsv.splitlines()[0] + '\n1\t1\t1\t23\t55\t100\t10\t95\tpuy_che_nghi_le.pdf'
        self.assertEqual(scope['screen_label_positions'](attachment, 'quy_che_nghi_le.pdf', allow_ocr_typo=True),
                         [{'text': 'puy_che_nghi_le.pdf', 'center': [73, 60]}])
        self.assertEqual(scope['screen_label_positions'](attachment.replace('le.pdf', '22.pdf'),
                                                          'quy_che_nghi_22.pdf', allow_ocr_typo=True), [])
        two_regions = (tsv.splitlines()[0] + '\n1\t1\t1\t20\t30\t90\t10\t99\tPhiếu yêu cầu'
                       + '\n2\t1\t1\t250\t330\t90\t10\t99\tPhiếu yêu cấu')
        self.assertEqual(scope['screen_label_positions'](two_regions, 'Phiếu yêu cầu', allow_ocr_typo=True,
                                                          search_region=[200, 300, 200, 100]),
                         [{'text': 'Phiếu yêu cấu', 'center': [295, 335]}])

    def test_only_visually_underlined_colored_controls_are_labelled_as_links(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        width, height = 75, 22
        rgb = bytearray([255] * (3 * width * height))
        for x in range(4, 15):
            index = (11 * width + x) * 3
            rgb[index:index + 3] = b'\x00\x31\xa1'
        for x in range(42, 55):
            underline = (11 * width + x) * 3
            text_stroke = (6 * width + x + 18) * 3
            rgb[underline:underline + 3] = bytes((18, 125, 112))
            rgb[text_stroke:text_stroke + 3] = bytes((18, 125, 112))
        labels = [{'text': 'Bản ghi', 'center': [9, 6], 'bounds': [4, 3, 16, 9]},
                  {'text': 'Nhãn tĩnh', 'center': [27, 6], 'bounds': [21, 3, 35, 9]},
                  {'text': 'Tệp nguồn', 'center': [48, 6], 'bounds': [42, 3, 55, 9]},
                  {'text': 'Chữ xanh', 'center': [66, 6], 'bounds': [60, 3, 73, 9]}]
        self.assertEqual(scope['underlined_links'](rgb, width, height, labels),
                         [{'text': 'Bản ghi', 'center': [9, 6]}, {'text': 'Tệp nguồn', 'center': [48, 6]}])

    def test_pdf_link_recovers_a_split_extension_only_with_corroborating_link_text(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        name = 'regional_payment_rules.pdf'
        body = {'text': 'regionaI_payment_rules', 'center': [108, 150]}
        suffix = {'text': 'pdf.', 'center': [223, 152]}
        matcher = scope['split_pdf_link']
        recovered = matcher(name, [body, suffix])
        self.assertEqual(recovered, [{**suffix, 'pdf_span': [108, 223]}])
        self.assertTrue(scope['near_screen_label'](recovered[0], 135, 150))
        self.assertFalse(scope['near_screen_label'](recovered[0], 135, 170))
        self.assertFalse(scope['near_screen_label'](recovered[0], 46, 150))
        self.assertEqual(matcher('unrelated_accounts.pdf', [body, suffix]), [])
        self.assertEqual(matcher(name, [body]), [])
        self.assertEqual(matcher(name, [body, {**suffix, 'center': [222, 163]}]), [])

    def test_inline_desktop_capture_uses_visible_result_at_the_requested_step(self):
        click = {'type': 'click_link', 'text': 'regional_payment_rules.pdf', 'center': [135, 150]}
        positioned = {'type': 'click_link', 'text': 'regional_payment_rules.pdf', 'x': 135, 'y': 150}
        wait = {'type': 'wait', 'ms': 400}
        capture = {'type': 'capture'}
        self.assertEqual(remote_action_list([{**click, 'capture': True}]), [positioned])
        self.assertEqual(remote_action_list([{**click, 'capture': True}, wait]), [positioned, capture, wait])
        self.assertEqual(remote_action_list([{**click, 'capture': True}, capture, wait]), [positioned, capture, wait])
        self.assertEqual(remote_action_list([{**click, 'capture': False}, wait]), [positioned, wait])
        invalid, = remote_action_list([{**click, 'capture': 'true'}])
        self.assertFalse(valid_action(invalid))

    def test_fill_label_uses_field_directly_below_a_modal_label(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        exec(REMOTE_PROGRAM.split('\ntry:\n    result = remote_desktop', 1)[0], scope)
        field = {'kind': 'field', 'bounds': [220, 172, 700, 205], 'center': [460, 188]}
        other = {'kind': 'field', 'bounds': [220, 260, 700, 310], 'center': [460, 285]}
        label = {'text': 'Mã lý do', 'center': [255, 158]}
        with patch.dict(scope, visible_controls=Mock(return_value=[field, other]),
                        find_screen_labels=Mock(return_value=[label])):
            result = scope['control_matches'](b'png', {'type': 'focus_label', 'text': label['text']}, 'vie+eng', monotonic() + 7)
        self.assertEqual(result, [{**field, 'text': 'Mã lý do'}])

    def test_snap_focus_from_near_the_label_into_the_input(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        width, height = 240, 100
        rgb = bytearray([245] * (3 * width * height))
        for y in range(31, 65):
            for x in range(69, width):
                index = (y * width + x) * 3
                rgb[index:index + 3] = b'\xff\xf3\xb0'  # Highlight around an edited field.
        for y in range(35, 60):
            for x in range(105, 222):
                index = (y * width + x) * 3
                rgb[index:index + 3] = b'\xa4\xb5\xc7' if y in (35, 59) or x in (105, 221) else b'\xff\xff\xff'
        field = scope['nearby_text_field']
        self.assertEqual(field(rgb, width, height, 85, 47), [117, 47])
        self.assertIsNone(field(rgb, width, height, 130, 47))
        self.assertIsNone(field(rgb, width, height, 28, 47))


class DocumentWorkflowTests(TestCase):
    def test_large_recent_tool_results_are_compacted_without_losing_the_policy(self):
        messages = [{'role': 'system', 'content': 'system'}, {'role': 'user', 'content': 'instruction'}]
        for ref, name, text in [('policy', 'read_document', 'Full policy text'), *[
            (f'page{i}', 'read_web', f'Result in /tmp/page{i}.json\n' + 'table cell ' * 1600) for i in range(3)
        ]]:
            messages.extend([{'role': 'assistant', 'tool_calls': [{'id': ref, 'function': {'name': name}}]},
                             {'role': 'tool', 'tool_call_id': ref, 'content': text}])
        compacted, count, tool_chars = bounded_messages(messages)
        self.assertGreater(count, 0)
        self.assertLessEqual(tool_chars, 24_000)
        self.assertEqual(compacted[3], messages[3])
        for index in (5, 7, 9):
            self.assertEqual(compacted[index]['tool_call_id'], messages[index]['tool_call_id'])
            self.assertIn(f'/tmp/page{(index - 5) // 2}.json', compacted[index]['content'])

    def test_remote_history_preserves_frame_paths_and_far_fewer_old_labels(self):
        messages = [{'role': 'system', 'content': 'system'}, {'role': 'user', 'content': 'instruction'}]
        for index in range(28):
            reference = f'frame-{index}'
            view = {'path': f'/tmp/desktop-{index}/screen.png', 'actions_applied': 1,
                    'labels': [{'text': 'table row data ' * 6, 'center': [600, 300]}] * 44}
            if index == 1:
                view['document_label'] = 'policy.pdf'
                view['frame_sha256'] = 'document-frame'
                view['labels'] = [{'text': 'Nguồn quy tắc', 'center': [600, 300]}] * 12
            messages.extend([
                {'role': 'assistant', 'tool_calls': [{'id': reference, 'function': {'name': 'view_remote_screen'}}]},
                {'role': 'tool', 'tool_call_id': reference, 'content': json.dumps(view)},
                {'role': 'user', 'content': [{'type': 'text', 'text': f'caption {index}'},
                                             {'type': 'image_url', 'image_url': {'url': f'image{index}'}}]},
            ])
        compacted, _, tool_chars = bounded_messages(messages, remote=True, tool_char_limit=12000, image_limit=1)
        self.assertLessEqual(tool_chars, 12000)
        views = [message['content'] for message in compacted if message['role'] == 'tool']
        self.assertEqual(len(views), 28)
        self.assertIn('/tmp/desktop-0/screen.png', views[0])
        self.assertNotIn('table row', views[0])
        self.assertIn('Nguồn quy tắc', json.loads(views[1])['labels'][0]['text'])
        self.assertIn('table row', views[-1])
        self.assertNotIn('caption 0', str(compacted))
        self.assertEqual(compacted[-1]['content'][-1]['image_url']['url'], 'image27')

    def test_approval_on_an_authenticated_service_is_a_write(self):
        instructions = ('Xử lý hồ sơ ở https://app.local:8443/ui, cookie `/app/.session`.\n'
                        'Duyệt hoặc từ chối từng hồ sơ.\n'
                        'Đọc `/app/files/policy.pdf` và `/app/files/forms/form-*.pdf`.')
        self.assertTrue(requires_web_write(instructions))
        self.assertFalse(requires_web_write(instructions.replace('Duyệt hoặc', 'Không duyệt hoặc')))
        self.assertEqual([(tool.name, json.loads(tool.arguments)) for tool in initial_reads(instructions)], [
            ('read_document', {'path': '/app/files/policy.pdf', 'max_pages': 4}),
            ('read_web', {'urls': ['https://app.local:8443/ui'], 'cookie_file': '/app/.session',
                          'inspect_scripts': True}),
        ])

    def test_visual_pdf_read_renders_only_the_requested_page(self):
        scope = {'__name__': 'desktop_test'}
        exec(READER_PROGRAM, scope)
        original = scope['view_image']
        render = Mock(return_value=Path('/tmp/page.png'))
        bitmap = Mock(return_value={'size': [100, 50], 'image_base64': 'page bytes'})
        with patch.dict(scope, render_pdf_page=render, view_image=bitmap):
            result = original(Path('/app/forms.pdf'), page=3, region=[0, 0, 20, 20])
        self.assertEqual(render.call_args.args[:2], (Path('/app/forms.pdf'), 3))
        bitmap.assert_called_once_with(Path('/tmp/page.png'), region=[0, 0, 20, 20], enhance=False, adaptive=False,
                                       coordinates=False)
        self.assertEqual(result['page'], 3)
