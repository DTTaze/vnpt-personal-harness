"""Extract evidence from the rightmost checkbox column of ruled document scans."""

MARK_PROGRAM = r'''
def mark_matrix(rows):
    """Read isolated boxed/circled marks on aligned rows, ignoring the grid itself."""
    width = len(rows[0])
    if width > 2400 or len(rows) > 2400 or sum(row.count(0) for row in rows) > 350000:
        return []
    candidates = []
    seen = set()
    for y, row in enumerate(rows):
        for run in re.finditer(rb'[\x00-\x88]{4,36}', row):
            seed = (run.start(), y)
            if seed in seen:
                continue
            if len(seen) > 200000:
                return []
            stack = [seed]
            component = set()
            while stack:
                x, j = stack.pop()
                if (x, j) in seen or not (0 <= x < width and 0 <= j < len(rows)) or rows[j][x] > 136:
                    continue
                seen.add((x, j))
                component.add((x, j))
                if len(component) > 80000:
                    return []
                stack.extend(((x+1,j),(x-1,j),(x,j-1),(x,j+1),
                              (x-1,j+1),(x+1,j+1),(x-1,j-1),(x+1,j-1)))
            if not 28 <= len(component) <= 500:
                continue
            xs, ys = zip(*component)
            x0, y0 = min(xs), min(ys)
            w, h = max(xs)-x0+1, max(ys)-y0+1
            if not 13 <= h <= 40 or not .9 <= w/h <= 1.1:
                continue
            frame = sum(x in (x0, x0+w-1) or j in (y0, y0+h-1) for x,j in component)
            if frame < w*.45:
                continue
            def ink(left, top, right, bottom):
                return sum(rows[j][x] < 145 for j in range(y0+round(h*top), y0+round(h*bottom))
                           for x in range(x0+round(w*left), x0+round(w*right)))
            nw = ink(.21, .21, .45, .43)
            ne = ink(.55, .21, .79, .46)
            if ne >= 2 and ink(.25,.45,.55,.70) >= 2:
                candidates.append((y0+h//2, x0+w//2, '-' if nw >= max(2,ne*.35) else '+'))
    lines = []
    for y, x, sign in sorted(candidates):
        if not lines or y - lines[-1][0][0] > 4:
            lines.append([])
        lines[-1].append((y,x,sign))
    groups = {}
    for line in lines:
        coords = [x for _,x,_ in sorted(line, key=lambda c:c[1])]
        key = next((a for a in groups if len(a)==len(coords) and
                    all(abs(b-c)<=4 for b,c in zip(a,coords))), tuple(coords))
        groups.setdefault(key, []).append(''.join(c[2] for c in sorted(line,key=lambda c:c[1])))
    return max((v for v in groups.values() if len(v)>=2), key=lambda v:len(v)*len(v[0]), default=[])


def read_matrix(path):
    raw = subprocess.run(['convert', str(path), '-resize', '2200x2200>', '-depth', '8', 'pgm:-'],
                         timeout=4, capture_output=True, check=True).stdout
    header = re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\s', raw)
    if header:
        width, height = map(int, header.groups())
        pixels = raw[header.end():]
        if len(pixels) == width*height:
            return mark_matrix([pixels[i:i+width] for i in range(0, len(pixels), width)])
    return []


def checkbox_rows(rows):
    width = len(rows[0])
    line = re.compile(rb'[\x00-\xca]{%d,}' % max(50, width // 2))
    rules = []
    for y, row in enumerate(rows):
        match = line.search(row)
        if match and (not rules or y - rules[-1][0] > 4):
            rules.append((y, match.start(), match.end()))
    results = []
    for (top, left, right), (bottom, x1, x2) in zip(rules, rules[1:]):
        height = bottom - top
        if height < 12 or height > width // 5 or abs(left-x1) + abs(right-x2) > 8:
            continue
        interior = rows[top+3:bottom-2]
        borders = [x for x in range(right-width//4, right)
                   if sum(row[x] < 205 for row in interior) > len(interior)*.85]
        # A two-column table without a checkbox still carries a field label.
        if not borders or right - borders[-1] > 5:
            results.append((top, bottom, left, right, 'plain'))
            continue
        start = max((x for x in borders if x < right-12), default=right)
        if not height * .45 < right-start < height*6:
            results.append((top, bottom, left, right, 'plain'))
            continue
        dark = [(x, y) for y, row in enumerate(interior) for x in range(start+3, right-3)
                if row[x] < 135]
        if not dark:
            continue
        xs, ys = zip(*dark)
        w, h = max(xs)-min(xs)+1, max(ys)-min(ys)+1
        if not .78 <= w/h <= 1.24 or h < 9 or h > height*.85:
            continue
        x0, y0 = min(xs), min(ys)
        points = [((x-x0+.5)/w, (y-y0+.5)/h) for x, y in dark]
        box = sum(x < .14 or x > .86 or y < .14 or y > .86 for x, y in points)
        if box < w*1.3:
            continue
        # An upper-left stroke is the extra feature that identifies a cross.
        nw = sum(.2 < x < .44 and .2 < y < .41 for x, y in points)
        ne = sum(.55 < x < .83 and .18 < y < .47 for x, y in points)
        mid = sum(.2 < x < .48 and .43 < y < .77 for x, y in points)
        if ne and mid:
            results.append((top, bottom, left, start, 'cross' if nw >= max(2, .25*ne) else 'tick'))
    return results


def read_marked_rows(path, *, include_cross_text=False):
    raw = subprocess.run(['convert', str(path), '-resize', '1700x1300>', '-depth', '8', 'pgm:-'],
                         timeout=4, capture_output=True, check=True).stdout
    header = re.match(rb'P5\s+(\d+)\s+(\d+)\s+255\s', raw)
    if not header:
        return []
    width, height = map(int, header.groups())
    pixels = raw[header.end():]
    if len(pixels) != width * height:
        return []
    rows = [pixels[i:i+width] for i in range(0, len(pixels), width)]
    result = []
    for top, bottom, left, right, mark in checkbox_rows(rows)[:15]:
        if mark == 'cross' and not include_cross_text:
            result.append([mark, ''])
            continue
        # Strip the grid without erasing strokes that occupy only part of the row.
        crop = [bytearray(row[left+4:right-3]) for row in rows[top+4:bottom-3]]
        w = len(crop[0])
        for x in range(w):
            if sum(row[x] < 195 for row in crop) > .92 * len(crop):
                for row in crop:
                    row[x] = 255
        buf = b'P5\n%d %d\n255\n' % (w, len(crop)+16) + b'\xff'*(8*w) + b''.join(crop) + b'\xff'*(8*w)
        text = execute(['tesseract', 'stdin', 'stdout', '-l', 'vie+eng', '--psm', '7'],
                       stdin=buf, timeout=3).strip()
        result.append([mark, text])
    return result
'''
