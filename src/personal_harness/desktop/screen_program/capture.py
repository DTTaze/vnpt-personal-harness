"""Read screenshots and attach visible coordinate evidence."""

SOURCE = r"""
from hashlib import sha256
from itertools import groupby
from struct import unpack
from time import sleep
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_screen(opener, origin, headers, timeout):
    with opener.open(Request(origin + '/v1/screenshot', headers=headers), timeout=timeout) as response:
        png = response.read(4 * 1024 * 1024 + 1)
    if len(png) > 4 * 1024 * 1024 or not png.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ValueError('Invalid screenshot')
    return png


def compose_form_anchor(labels):
    recipient_names = {'nguoi nhan', 'den', 'to', 'recipient'}
    subject_names = {'tieu de', 'subject'}
    reference_names = {'tra loi thu so', 'ma thu tra loi', 'reply to message', 'original message'}
    body_names = {'noi dung', 'body', 'message body'}
    by_label = [(' '.join(screen_tokens(item['text'])), item['center']) for item in labels]
    recipients = [point for label, point in by_label if label in recipient_names]
    if len(recipients) != 1:
        return None
    (x, recipient_y), = recipients
    positions = [[(left, y) for label, (left, y) in by_label if label in names
                  and abs(left - x) <= 90 and recipient_y < y < recipient_y + 240]
                 for names in (subject_names, reference_names, body_names)]
    if any(len(matches) != 1 for matches in positions):
        return None
    (_, subject_y), (_, reference_y), (_, body_y) = (matches[0] for matches in positions)
    if not subject_y < reference_y < body_y:
        return None
    toolbars = [y for label, (_, y) in by_label if recipient_y - 80 < y < recipient_y - 20
                and ('luu ctrl s' in label or 'save ctrl s' in label)]
    if len(toolbars) == 1:
        return [x, toolbars[0] - 24]
    return None


def has_document_prose(text):
    return any(len(re.findall(r'[^\W\d_]{2,}', line)) >= 6 for line in text.splitlines())


def capture_frame(opener, origin, headers, language, region, timeout=8, *, max_labels=72, compose_fields=False):
    png = fetch_screen(opener, origin, headers, timeout)
    path = Path(tempfile.mkdtemp(prefix='vnpt-remote-screen-', dir='/tmp' if os.path.isdir('/tmp') else None)) / 'screen.png'
    path.write_bytes(png)
    try:
        view = screen_image(path, region=region, coordinates=False, labels=True,
                            label_language=language, crop_labels=True, max_labels=max_labels, mark_links=True)
        if region is None:
            if controls := visible_controls(png, language):
                view['controls'] = controls
            if compose_fields:
                labels = view.get('labels', ())
                sections = [item['center'][1] for item in labels if item['center'][1] > 110
                            and screen_tokens(item['text']) in (['soan', 'thu'], ['gui', 'thu'], ['compose'])]
                if not sections and (anchor := compose_form_anchor(labels)):
                    view['compose_form_anchor'] = anchor
                    sections = [anchor[1]]
                if len(sections) == 1:
                    view['compose_controls'] = visible_controls(png, language, start_y=sections[0] + 8,
                                                                field_height=155, small_buttons=True)
                elif preview := correspondence_certificate_preview(path, view):
                    view['certificate_preview'] = preview
            filename = next((label['text'] for label in view.get('labels', ()) if label['center'][1] < 85
                             and re.search(r'\.pdf\b', label['text'], re.I)), None)
            if filename:
                view['document_label'] = filename
                width, height = view['size']
                top = round(height * 0.18)
                bottom = view.get('taskbar_top', height)
                if not top < bottom <= height:
                    bottom = height
                body = ''
                try:
                    body = image_text(path, language, 6, (0, top, width, bottom - top), timeout=8).strip()
                except (ReadError, OSError, subprocess.TimeoutExpired):
                    pass
                if not has_document_prose(body):
                    positions = sorted(view.get('labels', ()), key=lambda label: (label['center'][1], label['center'][0]))
                    lines = [label['text'] for label in positions
                             if top <= label['center'][1] < bottom and has_document_prose(label['text'])]
                    if lines:
                        body = '\n'.join(lines)
                    else:
                        view['document_text_unreadable'] = True
                if body:
                    view['document_text'] = body[:3200]
        return {'path': str(path), 'frame_sha256': sha256(png).hexdigest(), **view}
    finally:
        path.with_name('coordinate-guide.png').unlink(missing_ok=True)


"""
