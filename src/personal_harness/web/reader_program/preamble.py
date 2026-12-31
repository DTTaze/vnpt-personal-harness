"""Imports and constants used by the container web reader."""

SOURCE = r'''
import base64
from calendar import monthrange
import csv
from datetime import date, datetime, timedelta
import hashlib
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from email.message import Message
from email.utils import parseaddr
from fractions import Fraction
from html.parser import HTMLParser
from mimetypes import guess_extension
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, quote, unquote, urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from xml.etree import ElementTree

MAX_BODY_BYTES = 8 * 1024 * 1024
POST_RECEIPTS = Path('/tmp/harness-web-post-receipts')
DEFAULT_COOKIE_FILES = {}
AUTO_CONFIRM_POSTS = {}
CONFIRM_FIELD_LABELS = {
    'ma': 'số chứng từ',
    'ma_ly_do': 'mã lý do',
    'nguoi_nhan': 'người nhận',
    'tieu_de': 'tiêu đề',
    'tra_loi': 'trả lời thư số',
    'noi_dung': 'nội dung',
}
JAVASCRIPT_ROUTE = re.compile(r"([`\"'])(/(?!/)[\w][^`\"'\r\n<>]{0,155})\1")
JAVASCRIPT_METHOD = re.compile(r"\bmethod\s*:\s*['\"](GET|POST|PUT|PATCH|DELETE)['\"]")
JAVASCRIPT_DIALOG = re.compile(r"\b(?:dialog|showDialog|promptForm)\s*\(\s*(['\"])([^\r\n]{1,100}?)\1")
JAVASCRIPT_CALL_TOKEN = re.compile(r"""`(?:\\.|[^`\\])*`|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|//[^\n]*|/\*[\s\S]*?\*/|[(){}\[\]]""")
JAVASCRIPT_DIALOG_FIELD = re.compile(r"\bname\s*:\s*(['\"])([\w.-]+)\1")
ATTACHMENT_TYPES = {'.pdf', '.png', '.jpg', '.jpeg', '.webp', '.csv', '.tsv', '.xlsx', '.xlsm', '.docx', '.txt', '.xml', '.zip'}


'''
