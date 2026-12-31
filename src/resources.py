"""Shared UTF-8 resources for the desktop and the isolated execution host."""
import json
from pathlib import Path

SRC_DIR = Path(__file__).resolve().parent
ROOT = SRC_DIR.parent
ENGINE_DIR = SRC_DIR / 'engine'
DATA_DIR = ROOT / 'data'
UI_DIR = ROOT / 'ui'
ICONS_DIR = UI_DIR / 'icons'
SCRIPTS_DIR = ROOT / 'scripts'
DOCS_DIR = ROOT / 'docs'
TESTS_DIR = ROOT / 'tests'
TOOLS_DIR = ROOT / 'tools'
SCANNER_DIR = TOOLS_DIR / 'ggscanner'
LOCAL_DATA_DIR = ROOT / 'game_data'
REPORTS_DIR = ROOT / 'reports'
CATALOG = DATA_DIR / 'catalog.json'
BUNDLED_PUBLIC = DATA_DIR / 'public.json'
GOOD_KEYS = DATA_DIR / 'good_keys.json'
DEFAULTS = DATA_DIR / 'defaults.json'
ROUTE_PINS = DATA_DIR / 'route_pins.json'
VERSION = '1.4.0'
MANIFEST = dict(name='BGI Compass', version=VERSION, description='单次授权任务',
                main='manager.js', authors=[dict(name='BGI Compass')],
                saved_files=[], http_allowed_urls=[])


def load(path):
    return json.loads(path.read_text('utf-8-sig'))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False), encoding='utf8')


def host_code():
    # JSON is validated locally before being embedded. Player input stays in request.json.
    defaults = json.dumps(load(DEFAULTS), ensure_ascii=False, separators=(',', ':'))
    return '\n'.join(['var SAFE_DEFAULTS='+defaults+';', (ENGINE_DIR/'core.js').read_text('utf8'),
                      (ENGINE_DIR/'host.js').read_text('utf8')])
