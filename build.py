"""Only open pinned public members. Never extract a directory wholesale."""
import hashlib, json, re, zipfile, tempfile, shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ARCHIVE = ROOT.parent / '角色养成一条龙Pro版.zip'
PUBLIC = frozenset(json.loads((ROOT/'allowlist.json').read_text('utf8')))
PREFIX = '角色养成一条龙Pro版/'
FORBIDDEN = re.compile(r'(^|/)(run_data|mhy_[^/]*\.json|user_settings\.json)(/|$)', re.I)


def export(dest, source=ARCHIVE):
    if hashlib.sha256((ROOT/'allowlist.json').read_bytes()).hexdigest() != 'e30c36d5c7ccddd6bfa2181a6116cd2bfdd370861a7a19ad4965b179d5d2a65d':
        raise ValueError('白名单不匹配')
    dest.mkdir(exist_ok=False)
    with zipfile.ZipFile(source) as z:
        names = z.namelist()
        for key in sorted(PUBLIC):
            if (FORBIDDEN.search(key) or '\\' in key or ':' in key or
                    any(p in ('', '.', '..') or p.endswith((' ', '.')) for p in key.split('/'))
                    or names.count(PREFIX + key) != 1):
                raise ValueError('白名单或底包不匹配')
            path = dest / key
            path.parent.mkdir(parents=True, exist_ok=True)
            with z.open(PREFIX + key) as src, path.open('xb') as out:
                shutil.copyfileobj(src, out)
    digest = hashlib.sha256(b''.join(hashlib.sha256((dest/p).read_bytes()).digest() for p in sorted(PUBLIC)))
    if digest.hexdigest() != 'cb7b92a14eb238d419a28dd28514a6199ae4f01da9c58012a8f651b5ffd23885':
        raise ValueError('公共资源版本与已审核版本不一致')
    (dest/'data/run_data').mkdir()
    verify(dest, PUBLIC)


def verify(dest, expected):
    actual = {p.relative_to(dest).as_posix() for p in dest.rglob('*') if p.is_file()}
    if actual != set(expected) or any(map(FORBIDDEN.search, actual)) or any((dest/'data/run_data').iterdir()):
        raise ValueError('产物包含非白名单文件或运行记录')

def load(p):
    return json.loads(p.read_text('utf-8-sig'))


def save(p, value):
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')


def catalog(dest):
    data = dest/'data'
    cache = data/'hutao_cache/CHS'
    materials = {m['Id']:m['Name'] for m in load(cache/'Material.json')}
    combat = {str(a['id']):a for a in load(data/'combat_avatar.json')}
    chars = {}
    for p in sorted((cache/'Avatar').glob('*.json')):
        a = load(p)
        b = combat.get(p.stem, {})
        chars[a['Name']] = dict(id=a['Id'], weapon=a['Weapon'], aliases=b.get('alias', []),
                                element=b.get('element',''), items=[materials.get(i,'') for i in a['CultivationItems']])
    weapons = {w['Name'].strip('「」'):dict(name=w['Name'], star=w['RankLevel'], type=w['WeaponType'],
                  items=[materials.get(i,'') for i in w.get('CultivationItems',[])])
               for w in load(cache/'Weapon.json') if w.get('RankLevel') in (3,4,5)}
    return dict(chars=chars, weapons=weapons, theater=load(cache/'RoleCombatSchedule.json'),
                hard=load(cache/'HardChallengeSchedule.json'), windows=load(data/'HardChallengeSchedule.json')['schedules'])


def patch(dest):
    # The restricted copy must not request panel details without explicit opt-in.
    source = dest/'lib/plannerDataSource.js'
    old = b'cfg.fetchCharacterDetails !== false && characterIds.length > 0'
    raw = source.read_bytes()
    if raw.count(old) != 1:
        raise ValueError('角色详情开关与已审核版本不符')
    source.write_bytes(raw.replace(old, b'cfg.fetchCharacterDetails === true && characterIds.length > 0'))
    manifest = load(dest/'manifest.json')
    manifest.update(main='manager.js', name='BGI Compass · 受限版', description='仅接受本地BGI Compass确认的单次请求',
                    saved_files=['data/run_data/artifact_runtime_state.json','data/run_data/artifact_runtime_audit.json'], http_allowed_urls=['https://hk4e-api.mihoyo.com/*','https://act-api-takumi-static.mihoyo.com/*'])
    manifest.pop('settings_ui',None)
    save(dest/'manifest.json',manifest)
    defaults = load(ROOT/'defaults.json')
    schema = load(dest/'settings.json')
    if not defaults.keys() <= {i['name'] for i in schema}:
        raise ValueError('未知 Pro 配置字段')
    for item in schema:
        if item['name'] in defaults and item['name'] != 'plannerArtifactAutoLock':
            item['default'] = defaults[item['name']]
    save(dest/'settings.json',schema)
    save(dest/'manager-defaults.json',defaults)
    save(dest/'catalog.json',catalog(dest))
    bundle(dest)
    verify(dest,PUBLIC | {'manager-defaults.json','catalog.json','manager.js'})


def bundle(dest):
    defaults = load(ROOT/'defaults.json')
    parts = ['lib/'+x+'.js' for x in ('constants','utils','calculator','plannerContract','cultivationPlanner','plannerRunner','resinInventory')]
    code = 'var SAFE_DEFAULTS='+json.dumps(defaults,ensure_ascii=False)+';\n' + '\n;\n'.join((dest/p).read_text('utf-8-sig') for p in parts)
    for p in ['core.js','host.js']:
        code += '\n;\n'+(ROOT/p).read_text('utf8')
    (dest/'manager.js').write_text(code,encoding='utf8')


def build(dest):
    if dest.exists():
        raise FileExistsError('目标目录已存在，请选择新的空路径')
    with tempfile.TemporaryDirectory(dir=dest.parent) as folder:
        tmp = Path(folder)/'clean'
        export(tmp)
        patch(tmp)
        tmp.rename(dest)


if __name__ == '__main__':
    import sys
    build(ROOT/(sys.argv[1] if len(sys.argv)>1 else 'Pro'))

