"""A small QR code maker for the status page, with nothing to install"""

CAPACITY = {1: (19, 7), 2: (34, 10), 3: (55, 15), 4: (80, 20), 5: (108, 26)}
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30]}

EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    return 0 if a == 0 or b == 0 else EXP[LOG[a] + LOG[b]]


def _ecc(data, n):
    """The n Reed-Solomon error correction codewords of data"""
    gen = [1]
    for i in range(n):
        nxt = [0] * (len(gen) + 1)
        for j, g in enumerate(gen):
            nxt[j] ^= g
            nxt[j + 1] ^= _mul(g, EXP[i])
        gen = nxt
    rem = list(data) + [0] * n
    for i in range(len(data)):
        c = rem[i]
        if c:
            for j in range(1, len(gen)):
                rem[i + j] ^= _mul(gen[j], c)
    return rem[len(data):]


def _codewords(text):
    raw = text.encode("utf-8")
    version = next((v for v, (d, _) in CAPACITY.items() if 4 + 8 + 8 * len(raw) <= 8 * d), None)
    if version is None:
        raise ValueError("too long for a version 1 to 5 code")
    data_n, ecc_n = CAPACITY[version]
    bits = [0, 1, 0, 0] + [(len(raw) >> i) & 1 for i in range(7, -1, -1)]
    for b in raw:
        bits += [(b >> i) & 1 for i in range(7, -1, -1)]
    bits += [0] * min(4, 8 * data_n - len(bits))
    bits += [0] * (-len(bits) % 8)
    data = [int("".join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]
    i = 0
    while len(data) < data_n:                                      # pad bytes 0xEC and 0x11 by turns
        data.append((0xEC, 0x11)[i % 2])
        i += 1
    return version, data + _ecc(data, ecc_n)


def _base(version):
    """The function patterns of a version:, each a size x size grid"""
    size = 17 + 4 * version
    m = [[False] * size for _ in range(size)]
    r = [[False] * size for _ in range(size)]

    def put(y, x, dark):
        if 0 <= y < size and 0 <= x < size:
            m[y][x], r[y][x] = dark, True

    for cy, cx in ((3, 3), (3, size - 4), (size - 4, 3)):          # finders with their separators
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                d = max(abs(dy), abs(dx))
                put(cy + dy, cx + dx, d != 2 and d != 4)
    for i in range(8, size - 8):                                  # timing patterns
        put(6, i, i % 2 == 0)
        put(i, 6, i % 2 == 0)
    pos = ALIGN[version]
    for cy in pos:
        for cx in pos:
            if r[cy][cx]:
                continue                                           # would overlap a finder
            for dy in range(-2, 3):
                for dx in range(-2, 3):
                    put(cy + dy, cx + dx, max(abs(dy), abs(dx)) != 1)
    put(size - 8, 8, True)                                         # the dark module
    for i in range(9):
        if not r[8][i]:
            r[8][i] = True
        if not r[i][8]:
            r[i][8] = True
    for i in range(8):
        r[8][size - 1 - i] = True
        r[size - 1 - i][8] = True
    return m, r


MASKS = [lambda y, x: (y + x) % 2 == 0, lambda y, x: y % 2 == 0, lambda y, x: x % 3 == 0,
         lambda y, x: (y + x) % 3 == 0, lambda y, x: (y // 2 + x // 3) % 2 == 0,
         lambda y, x: (y * x) % 2 + (y * x) % 3 == 0, lambda y, x: ((y * x) % 2 + (y * x) % 3) % 2 == 0,
         lambda y, x: ((y + x) % 2 + (y * x) % 3) % 2 == 0]


def _format_bits(mask):
    """The 15 format bits for level L and the mask, BCH coded and masked"""
    v = (0b01 << 3) | mask
    c = v << 10
    for i in range(14, 9, -1):
        if c & (1 << i):
            c ^= 0x537 << (i - 10)
    return ((v << 10) | c) ^ 0x5412


def _place_format(m, mask):
    """The format bits in their two places"""
    size = len(m)
    f = _format_bits(mask)
    bit = lambda i: (f >> i) & 1 == 1
    for i in range(6):
        m[i][8] = bit(i)
    m[7][8], m[8][8], m[8][7] = bit(6), bit(7), bit(8)
    for i in range(9, 15):
        m[8][14 - i] = bit(i)
    for i in range(8):
        m[8][size - 1 - i] = bit(i)
    for i in range(8, 15):
        m[size - 15 + i][8] = bit(i)


def _penalty(m):
    size, score = len(m), 0
    for rows in (m, list(map(list, zip(*m)))):
        for row in rows:
            run, last = 1, row[0]
            for v in row[1:]:
                if v == last:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run, last = 1, v
            score += run - 2 if run >= 5 else 0
            s = "".join("1" if v else "0" for v in row)
            score += 40 * (s.count("10111010000") + s.count("00001011101"))
    for y in range(size - 1):
        for x in range(size - 1):
            if m[y][x] == m[y][x + 1] == m[y + 1][x] == m[y + 1][x + 1]:
                score += 3
    dark = sum(map(sum, m)) * 100 // (size * size)
    return score + abs(dark - 50) // 5 * 10


def matrix(text):
    version, words = _codewords(text)
    base, reserved = _base(version)
    size = len(base)
    bits = [(w >> i) & 1 for w in words for i in range(7, -1, -1)]
    best = None
    for k, mask in enumerate(MASKS):
        m = [row[:] for row in base]
        i, x, up = 0, size - 1, True
        while x > 0:
            if x == 6:
                x -= 1
            for step in range(size):
                y = size - 1 - step if up else step
                for xx in (x, x - 1):
                    if reserved[y][xx]:
                        continue
                    dark = bits[i] == 1 if i < len(bits) else False
                    i += 1
                    m[y][xx] = dark != mask(y, xx)
            x -= 2
            up = not up
        _place_format(m, k)
        p = _penalty(m)
        if best is None or p < best[0]:
            best = (p, m)
    return best[1]


def svg(text, module=8, quiet=4):
    m = matrix(text)
    n = len(m) + 2 * quiet
    rects = "".join(f'<rect x="{x + quiet}" y="{y + quiet}" width="1" height="1"/>'
                    for y, row in enumerate(m) for x, v in enumerate(row) if v)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {n} {n}" width="{n * module}" height="{n * module}" '
            f'shape-rendering="crispEdges" role="img" aria-label="{text}"><rect width="{n}" height="{n}" fill="#fff"/>'
            f'<g fill="#000">{rects}</g></svg>')
