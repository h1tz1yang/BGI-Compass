"""Shared UTF-8 resources for the desktop and the isolated execution host."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VERSION = '1.2.0'
MANIFEST = dict(name='BGI Compass', version=VERSION, description='单次授权任务',
                main='manager.js', authors=[dict(name='BGI Compass')],
                saved_files=[], http_allowed_urls=[])


def load(path):
    return json.loads(path.read_text('utf-8-sig'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def host_code():
    # JSON is validated locally before being embedded. Player input stays in request.json.
    defaults = json.dumps(load(ROOT/'defaults.json'), ensure_ascii=False, separators=(',', ':'))
    return '\n'.join(['var SAFE_DEFAULTS='+defaults+';', (ROOT/'core.js').read_text('utf8'),
                      (ROOT/'host.js').read_text('utf8')])
