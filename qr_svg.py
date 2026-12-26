"""Offline QR Model 2 encoder for ASCII login URLs, byte mode, ECC M."""
import base64
from itertools import groupby, zip_longest

# Version, alignment centres, data codewords per block, parity per block.
_LAYOUTS = (
    (8, (6, 24, 42), (38, 38, 39, 39), 22),
    (10, (6, 28, 50), (43, 43, 43, 43, 44), 26),
    (12, (6, 32, 58), (36,)*6 + (37,)*2, 22),
)


def _multiply(a, b):
    product = 0
    while b:
        if b & 1:
            product ^= a
        a = (a << 1) ^ (0x11d if a & 128 else 0)
        b >>= 1
    return product


def _parity(data, degree):
    # Reed-Solomon generator with consecutive roots starting at alpha^0.
    g, root = [1], 1
    for _ in range(degree):
        g = [a ^ _multiply(b, root) for a, b in zip(g+[0], [0]+g)]
        root = _multiply(root, 2)
    remainder = [0]*degree
    for byte in data:
        lead = byte ^ remainder[0]
        remainder = [a ^ _multiply(lead, b) for a, b in zip(remainder[1:]+[0], g[1:])]
    return remainder


def _stream(raw, version, sizes, degree):
    bits = '0100' + format(len(raw), '08b' if version < 10 else '016b')
    bits += ''.join(f'{v:08b}' for v in raw) + '0000'
    data = bytearray(int(bits[i:i+8], 2) for i in range(0, len(bits), 8))
    data.extend((236, 17)[i % 2] for i in range(sum(sizes)-len(data)))
    blocks, offset = [], 0
    for length in sizes:
        blocks.append(data[offset:offset+length])
        offset += length
    parity = [_parity(block, degree) for block in blocks]
    return ''.join(f'{v:08b}' for group in (blocks, parity)
                   for column in zip_longest(*group) for v in column if v is not None)


def _bch(value, polynomial):
    shift = polynomial.bit_length()-1
    word = remainder = value << shift
    while remainder.bit_length() > shift:
        remainder ^= polynomial << (remainder.bit_length()-1-shift)
    return word | remainder


def _template(version, centres):
    size = 17 + 4*version
    grid = [[None]*size for _ in range(size)]
    for i in range(size):
        grid[6][i] = grid[i][6] = 1-i%2
    for x, y in ((3, 3), (size-4, 3), (3, size-4)):
        for j in range(max(0,y-4), min(size,y+5)):
            for i in range(max(0,x-4), min(size,x+5)):
                grid[j][i] = int(max(abs(i-x), abs(j-y)) in (0, 1, 3))
    for x in centres:
        for y in centres:
            if (x, y) in ((6, 6), (6, size-7), (size-7, 6)):
                continue
            for j in range(-2, 3):
                for i in range(-2, 3):
                    grid[y+j][x+i] = int(max(abs(i), abs(j)) != 1)
    version_bits = _bch(version, 0x1f25)
    for i in range(18):
        a, b = size-11+i%3, i//3
        grid[a][b] = grid[b][a] = (version_bits >> i) & 1
    grid[size-8][8] = 1
    return grid


def _format(grid, mask):
    size = len(grid)
    word = _bch(mask, 0x537) ^ 0x5412  # M has level bits 00.
    for i in range(15):
        bit = (word >> i) & 1
        if i < 8:
            grid[i+(i >= 6)][8] = grid[8][size-1-i] = bit
        else:
            grid[8][14-i+(i == 8)] = grid[size-15+i][8] = bit


def _penalty(grid):
    size = len(grid)
    score = 10 * (abs(20*sum(map(sum,grid))-10*size*size)//(size*size))
    for a, b in zip(grid, grid[1:]):
        score += 3*sum(a[i] == a[i+1] == b[i] == b[i+1] for i in range(size-1))
    for line in (*grid, *zip(*grid)):
        score += sum(n-2 for _, run in groupby(line) if (n := len(list(run))) >= 5)
        line = '0000' + ''.join(map(str,line)) + '0000'
        score += 40*(line.count('00001011101') + line.count('10111010000'))
    return score


def matrix(url):
    raw = url.encode('ascii')
    for version, centres, sizes, degree in _LAYOUTS:
        if len(raw) <= sum(sizes)-(2 if version < 10 else 3):
            break
    else:
        raise ValueError('二维码内容过长。')
    bits = _stream(raw, version, sizes, degree)
    base = _template(version, centres)
    _format(base, 0)
    size = len(base)
    masks = (
        lambda x,y: (x+y)%2, lambda x,y: y%2, lambda x,y: x%3, lambda x,y: (x+y)%3,
        lambda x,y: (y//2+x//3)%2, lambda x,y: x*y%2+x*y%3,
        lambda x,y: (x*y%2+x*y%3)%2, lambda x,y: ((x+y)%2+x*y%3)%2,
    )
    coords = []
    for pair, right in enumerate(range(size-1, 0, -2)):
        if right <= 6:
            right -= 1
        for y in (range(size) if pair%2 else reversed(range(size))):
            for x in (right, right-1):
                if base[y][x] is None:
                    coords.append((x,y))
    assert len(coords) == len(bits)
    def candidate(index):
        grid = [row[:] for row in base]
        _format(grid, index)
        for (x,y), bit in zip(coords, bits):
            grid[y][x] = int(bit) ^ (masks[index](x,y) == 0)
        return grid
    return min(map(candidate, range(8)), key=_penalty)


def data_uri(url):
    grid = matrix(url)
    width = len(grid)+8  # Four clear modules on every side.
    runs = []
    for y, row in enumerate(grid, 4):
        x = 4
        for dark, group in groupby(row):
            length = len(list(group))
            if dark:
                runs.append(f'M{x} {y}h{length}v1h-{length}z')
            x += length
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {width}" '
           f'shape-rendering="crispEdges"><rect width="100%" height="100%" fill="white"/>'
           f'<path d="{"".join(runs)}"/></svg>')
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode()
