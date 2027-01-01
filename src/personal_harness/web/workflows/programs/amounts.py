"""Parse whole amounts displayed in task web pages."""

DISPLAY_AMOUNT_PROGRAM = r"""
def parse_display_amount(value):
    if not isinstance(value, str):
        return None
    text = re.sub(r'\s*(?:đồng|VND|đ|₫)$', '', value.strip(), flags=re.I)
    if not re.fullmatch(r'[0-9]+|[0-9]{1,3}(?P<separator>[., ])[0-9]{3}(?:(?P=separator)[0-9]{3})*', text):
        return None
    return int(re.sub(r'[., ]', '', text))
"""
