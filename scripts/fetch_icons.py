"""Refresh the optional public UI cache. No player profile or game connection."""
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from pathlib import Path
import struct
import tempfile
import zlib
from urllib.request import Request, build_opener
from http.client import HTTPException

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.game_data import overlay
from src.offline import _DirectOnly
from src.icon_assets import NAME, index
from src.resources import ICONS_DIR as CACHE

SOURCES = ('https://enka.network/ui/', 'https://gi.yatta.moe/assets/UI/')
PNG = b'\x89PNG\r\n\x1a\n'


def valid_png(data):
    if not data.startswith(PNG) or not 45 <= len(data) <= 2_000_000:
        return False
    pos, compressed = 8, bytearray()
    while pos + 12 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, pos)
        end = pos + 8 + length
        if end + 4 > len(data) or zlib.crc32(data[pos+4:end]) != int.from_bytes(data[end:end+4], 'big'):
            return False
        if pos == 8:
            if kind != b'IHDR' or length != 13:
                return False
            w, h = struct.unpack_from('>II', data, pos+8)
            if not (32 <= w <= 1024 and 32 <= h <= 1024):
                return False
        if kind == b'IDAT':
            compressed.extend(data[pos+8:end])
        if kind == b'IEND':
            decoder = zlib.decompressobj()
            try:
                pixels = decoder.decompress(compressed, 9_000_000)
            except zlib.error:
                return False
            return bool(pixels) and decoder.eof and not decoder.unused_data and length == 0 and end+4 == len(data)
        pos = end + 4
    return False


def download(source, name):
    try:
        req = Request(source+name, headers={'User-Agent': 'Mozilla/5.0'})
        with build_opener(_DirectOnly()).open(req, timeout=12) as response:
            data = response.read(2_000_001)
        if valid_png(data):
            return data
    except (OSError, HTTPException):
        pass


def refresh(patch=None):
    CACHE.mkdir(exist_ok=True)
    if CACHE.resolve() != CACHE:
        raise ValueError('图标目录无效')
    manifest = index(patch)
    files = sorted({item['file'] for group in manifest.values() for item in group.values()})
    if not all(NAME.fullmatch(f) for f in files):
        raise ValueError('图标文件名无效')
    with ThreadPoolExecutor(12) as pool:
        def fetch(name):
            path = CACHE/name
            if path.resolve() != path or (path.exists() and path.stat().st_nlink != 1):
                raise ValueError('图标路径异常')
            if path.is_file() and path.stat().st_size <= 2_000_000 and valid_png(path.read_bytes()):
                return True
            for source in SOURCES:
                data = download(source, name)
                if data:
                    with tempfile.NamedTemporaryFile(dir=CACHE, delete=False) as stream:
                        stream.write(data)
                    Path(stream.name).replace(path)
                    return True
            return False

        missing = [f for f, ok in zip(files, pool.map(fetch, files)) if not ok]
    if missing:
        raise ValueError('图标未齐，保留原清单：' + ', '.join(missing))
    with tempfile.NamedTemporaryFile(dir=CACHE, mode='w', encoding='utf-8', delete=False) as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2,
                  sort_keys=bool(overlay() if patch is None else patch))
    Path(stream.name).replace(CACHE/'manifest.json')
    print('已校验 PNG', len(files), flush=True)


if __name__ == '__main__':
    refresh()
