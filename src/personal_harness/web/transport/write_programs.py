"""Container entrypoints for applying web writes and checking planned replies."""

WEB_WRITE_ENTRYPOINT = r"""
import json
import os
import re
import runpy
import sys
from urllib.error import HTTPError

reader = runpy.run_path(sys.argv[1])
arguments = json.loads(sys.argv[2])
try:
    if 'body' in arguments:
        response = reader['fetch_json'](**arguments, method='POST')
        rejected = isinstance(response, dict) and response.get('ok') is False
        result = {'ok': not rejected, 'url': arguments['url'], 'response': response}
    else:
        page = reader['submit_form'](**arguments, capture_forms=True)
        result = {'ok': True, 'url': page['url'], 'text': page['text'][:1800], 'forms': page['forms'][:6],
                  'links': page['links'][:12]}
        if tables := page.get('tables'):
            result['tables'] = [reader['summarize_table'](index, table) for index, table in enumerate(tables[:2])]
        if page.get('captured_page'):
            result['captured_page'] = page['captured_page']
        if page.get('confirmation'):
            result['confirmation'] = page['confirmation']
        if (os.environ.get('VNPT_HARNESS_STOCK_SCOPE') and 'MOI[SO_BB]' in arguments['fields']
                and not page.get('confirmation')):
            adjustments = reader['stock_adjustments_in_request'](arguments['fields'])
            if adjustments and re.search(rf'(?<!\w)Đã lưu {len(adjustments)} thay đổi\.', page['text']):
                result['stock_saved_adjustments'] = adjustments
except HTTPError as error:
    detail = reader['write_error_message'](error)
    result = {'ok': False, 'error': 'HTTPError', 'message': (str(error) + ' ' + detail)[:600]}
except (OSError, ValueError) as error:
    result = {'ok': False, 'error': type(error).__name__, 'message': str(error)[:600]}
print(json.dumps(result, ensure_ascii=False))
"""

MAIL_REVIEW_SOURCE = (
    "import json,runpy,sys\n"
    "check = runpy.run_path(sys.argv[1])['recent_reply_issues']\n"
    "print(json.dumps(check(*json.loads(sys.argv[2]))[:8], ensure_ascii=False))"
)
