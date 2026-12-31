"""Calendar dates and remaining quantities."""

SOURCE = r'''def parse_calendar_date(value):
    """Convert a date cell or a date written in an observed display format."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        value = value.strip()
        try:
            return datetime.fromisoformat(value).date()
        except ValueError:
            pass
        for pattern in ('%d.%m.%Y', '%d/%m/%Y'):
            try:
                return datetime.strptime(value, pattern).date()
            except ValueError:
                continue
    raise ValueError('Dùng ngày hợp lệ có dạng YYYY-MM-DD, DD.MM.YYYY hoặc DD/MM/YYYY.')


def add_calendar_months(value, months):
    """Add whole calendar months and clamp to the last day of the target month."""
    if type(months) is not int:
        raise ValueError('Số tháng phải là số nguyên.')
    start = parse_calendar_date(value)
    year, month_index = divmod(start.year * 12 + start.month - 1 + months, 12)
    month = month_index + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def calendar_expiry(start, months, *, reset_dates=(), extension_periods=()):
    """Apply selected reset dates and elapsed days from the union of selected intervals."""
    anchor = max(map(parse_calendar_date, reset_dates), default=parse_calendar_date(start))
    intervals = sorted((parse_calendar_date(first), parse_calendar_date(last)) for first, last in extension_periods)
    merged = []
    for first, last in intervals:
        if first > last:
            raise ValueError('Ngày kết thúc khoảng phải bằng hoặc sau ngày bắt đầu.')
        if merged and first <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(last, merged[-1][1]))
        else:
            merged.append((first, last))
    days = sum((last - first).days for first, last in merged)
    return add_calendar_months(anchor, months) + timedelta(days=days)


def remaining_quantities(initial, revisions, fulfilled):
    """Apply ordered quantity replacements and reversals, then deduct eligible fulfillment per key."""
    history = {}
    for key, quantity in initial.items():
        if type(quantity) is not int or quantity < 0:
            raise ValueError('Số lượng gốc phải là số nguyên không âm.')
        history[key] = [quantity]
    for key, quantity in revisions:
        levels = history.setdefault(key, [0])
        if quantity is None:
            if len(levels) > 1:
                levels.pop()
        elif type(quantity) is int and quantity >= 0:
            levels.append(quantity)
        else:
            raise ValueError('Số lượng thay thế phải là số nguyên không âm. Dùng None để hủy lần thay thế gần nhất.')
    balance = {key: levels[-1] for key, levels in history.items()}
    for key, quantity in fulfilled:
        if type(quantity) is not int or quantity < 0:
            raise ValueError('Số lượng đã thực hiện phải là số nguyên không âm.')
        if key in balance:
            balance[key] = max(0, balance[key] - quantity)
    return balance


'''
