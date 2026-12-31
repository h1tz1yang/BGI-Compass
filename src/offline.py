"""Local public schedules and disabled BetterGI group templates. No game bindings."""
import http.client
import json
import logging
import shutil
import time
import urllib.error
import urllib.parse
import urllib.request
import os
import re
import uuid
import threading
from collections.abc import Callable, Iterator
from copy import deepcopy
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from src.resources import DEFAULTS, ROOT, load
from src.game_data import catalog

LABELS = {'theater':'剧诗', 'hard':'幽境赛季', 'windows':'幽境爆发期'}
ELEMENTS = {1:'火元素', 2:'水元素', 3:'草元素', 4:'雷元素', 5:'冰元素', 7:'风元素', 8:'岩元素'}
MAX_BYTES = 512 * 1024
LEVEL_CAPS = (20, 40, 50, 60, 70, 80, 90)


def valid_ascension(level: int, stage: int) -> bool:
    """A cap level belongs to both the preceding and the following stage."""
    return (type(level) is int and type(stage) is int and 0 <= stage < len(LEVEL_CAPS)
            and (LEVEL_CAPS[stage - 1] if stage else 1) <= level <= LEVEL_CAPS[stage])


class WorkspaceRecoveryError(OSError):
    """The original workspace could not be restored after a failed publication."""


def local_dir(name: str) -> Path:
    folder = ROOT/name
    if folder.resolve() != folder:
        raise ValueError('本地输出目录不能重定向')
    return folder


def state_version(*paths: Path) -> tuple[tuple[int, int, int] | None, ...]:
    """Identity of the files actually loaded, including missing files."""
    versions = []
    for path in paths:
        try:
            stat = path.lstat()
            versions.append((stat.st_ino, stat.st_size, stat.st_mtime_ns))
        except FileNotFoundError:
            versions.append(None)
    return tuple(versions)


@contextmanager
def state_write(version: tuple, path: Path, *related: Path) -> Iterator[None]:
    # Independent launches do not share Server.operation. On Windows the OS
    # removes the exclusive marker even if the writer process is interrupted.
    path.parent.mkdir(exist_ok=True)
    marker = path.with_suffix('.lock')
    temporary = getattr(os, 'O_TEMPORARY', 0)
    try:
        fd = os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY | temporary, 0o600)
    except FileExistsError:
        raise ValueError('另一个窗口正在保存，请稍后再试。') from None
    try:
        if state_version(path, *related) != version:
            raise ValueError('本地数据已被其他实例更新，请重新打开 BGI Compass。')
        yield
    finally:
        os.close(fd)
        if not temporary:
            marker.unlink(missing_ok=True)


ARTIFACT_SLOTS = ('生之花', '死之羽', '时之沙', '空之杯', '理之冠')
ARTIFACT_VALUE = re.compile(r'\+?(?:[0-9]{1,7}|[0-9]{1,3}(?:,[0-9]{3}){1,2})(?:\.[0-9]{1,5})?%?')


def artifact_label(value: object) -> str:
    if type(value) is str and len(value) <= 64:
        value = value.replace('\xa0',' ').strip()
        if value.isprintable() and not re.search(r'[<>]', value):
            return value
    return ''


def artifact_number(value: object, low: int, high: int) -> int | None:
    if type(value) is str and re.fullmatch('[0-9]{1,2}', value):
        value = int(value)
    return value if type(value) is int and low <= value <= high else None


def artifact_stat(name: object, value: object, times: object = None) -> dict | None:
    name = artifact_label(name)
    if type(value) in (int, float) and 0 <= value < 10**7:
        value = str(value)
    if not name or type(value) is not str or len(value)>24 or not ARTIFACT_VALUE.fullmatch(value.strip()):
        return None
    stat = dict(name=name, value=value.strip())
    times = artifact_number(times, 0, 6)
    if times is not None:
        stat['times'] = times
    return stat


def valid_artifacts(pieces: object) -> bool:
    if type(pieces) is not list or len(pieces)>5:
        return False
    seen = set()
    for piece in pieces:
        if type(piece) is not dict or piece.keys() != {'slot','name','set','rarity','level','main','subs'}:
            return False
        slot = piece['slot']
        if slot not in ARTIFACT_SLOTS or slot in seen:
            return False
        seen.add(slot)
        if any(artifact_label(piece[k]) != piece[k] for k in ('name','set')):
            return False
        for k,low,high in [('rarity',1,5), ('level',0,20)]:
            if piece[k] is not None and (type(piece[k]) is not int or not low <= piece[k] <= high):
                return False
        if type(piece['subs']) is not list or len(piece['subs'])>4:
            return False
        for stat in piece['subs'] + ([] if piece['main'] is None else [piece['main']]):
            if (type(stat) is not dict or ('times' in stat and type(stat['times']) is not int)
                    or artifact_stat(stat.get('name'),stat.get('value'),stat.get('times')) != stat):
                return False
    return True


class Workspace:
    """Only canonical public goals, stock, theater levels, setup completion and appearance cross restarts."""
    def __init__(self, folder: Path) -> None:
        self._lock = threading.Lock()
        self.path = folder/'workspace.json'
        db = catalog()
        self.chars, self.weapons = db['chars'], db['weapons']
        self.materials = {'摩拉','智识之冕','大英雄的经验','冒险家的经验','流浪者的经验','精锻用魔矿'}
        if db['costItems']:
            self.materials.update(m['name'] for m in db['costItems'].values())
        tiers = ('绿色','蓝色','紫色','金色')
        for char in self.chars.values():
            items = char['items']
            if len(items) < 6:
                continue
            self.materials.update(items[0]+suffix for suffix in ('碎屑','断片','块',''))
            self.materials.update(items[1:4]+[items[5]])
            book = re.search('「(.+?)」', items[4])
            if book:
                self.materials.update(book[1]+'·'+q for q in tiers[:3])
        for weapon in self.weapons.values():
            if len(weapon['items']) == 3:
                family, a, b = weapon['items']
                self.materials.update((a,b))
                self.materials.update(family[:4]+'·'+q for q in tiers)
        self.materials.discard('')
        self.data = dict(version=1, goals=[], owned={}, roster={}, accountChars={}, theme='system', onboardingDone=False,
                         lastSync=0, goodStamp=0)
        self.recovered = False
        self._version = None
        try:
            self.check_path()
            self._version = state_version(self.path)
            legacy = folder/'draft.json'
            if self.path.exists() or legacy.exists():
                source = self.path if self.path.exists() else legacy
                if source.resolve()!=source or source.stat().st_nlink!=1:
                    raise ValueError('草稿路径无效。')
                saved = read_json(source, limit=2 * 1024**2)
                if type(saved) is dict:  # v1 drafts from before the setup assistant
                    saved.setdefault('onboardingDone', False)
                    saved.setdefault('accountChars', {})
                    saved.setdefault('lastSync', 0)
                    saved.setdefault('goodStamp', 0)
                self.data = self.validate(saved)
        except (ValueError, OSError, RuntimeError, RecursionError):
            self.recovered = True

    def check_path(self) -> None:
        p = self.path
        if p.resolve() != p or (p.exists() and (not p.is_file() or p.stat().st_nlink != 1)):
            raise ValueError('草稿路径无效，请检查本地 state 目录。')

    def validate(self, data: dict) -> dict:
        def require(ok):
            if not ok:
                raise ValueError('草稿含未知字段、角色、材料或无效数值。')
        def levels(row):
            require(type(row.get('to')) is int and row['to'] in LEVEL_CAPS
                    and type(row.get('from')) is int and 1 <= row['from'] <= row['to']
                    and ('ascension' not in row or valid_ascension(row['from'], row['ascension'])))
        require(type(data) is dict and data.keys() == self.data.keys()
                and type(data['version']) is int and data['version'] == 1
                and type(data['onboardingDone']) is bool
                and all(type(data[k]) is int and 0 <= data[k] <= 2**53-1 for k in ('lastSync', 'goodStamp'))
                and data['theme'] in ('system','light','dark'))
        require(type(data['goals']) is list and len(data['goals']) <= 32)
        account = data['accountChars']
        require(type(account) is dict and len(account) <= len(self.chars))
        for name, row in account.items():
            require(name in self.chars and type(row) is dict and row.keys() <= {'level','talents','weapon','artifacts','ascension'}
                    and valid_artifacts(row.get('artifacts', []))
                    and type(row.get('level')) is int and 1 <= row['level'] <= 90
                    and ('ascension' not in row or valid_ascension(row['level'], row['ascension']))
                    and type(row.get('talents')) is list and len(row['talents']) == 3
                    and all(type(n) is int and 1 <= n <= 10 for n in row['talents']))
            if 'weapon' in row:
                w = row['weapon']
                require(type(w) is dict and w.keys() - {'ascension'} == {'name','level'} and type(w['name']) is str
                        and w['name'] in self.weapons and self.weapons[w['name']]['type'] == self.chars[name]['weapon']
                        and type(w['level']) is int and 1 <= w['level'] <= 90
                        and ('ascension' not in w or valid_ascension(w['level'], w['ascension'])))
        seen = set()
        for g in data['goals']:
            require(type(g) is dict and g.keys() <= {'name','from','to','currentTalents','talents','weapon','ascension'}
                    and type(g.get('name')) is str and g['name'] in self.chars and g['name'] not in seen)
            seen.add(g['name'])
            levels(g)
            current = g.get('currentTalents', [1,1,1])
            target = g.get('talents', current)
            for values, maximum in ((current,10),(target,10)):
                require(type(values) is list and len(values) == 3 and
                        all(type(n) is int and 1 <= n <= maximum for n in values))
            require(all(a <= b for a,b in zip(current,target)))
            if 'weapon' in g:
                w = g['weapon']
                require(type(w) is dict and w.keys() - {'ascension'} == {'name','from','to'} and type(w['name']) is str
                        and w['name'] in self.weapons
                        and self.weapons[w['name']]['type'] == self.chars[g['name']]['weapon']
                        and len(self.weapons[w['name']]['items']) in (0,3))
                levels(w)
        for field, allowed, low, high in [('owned',self.materials,0,2**53-1),('roster',self.chars,1,90)]:
            values = data[field]
            require(type(values) is dict and len(values) <= 500 and
                    all(k in allowed and type(n) is int and low <= n <= high for k,n in values.items()))
        return data

    def update(self, *, after_write: Callable[[], None] | None = None, **fields) -> None:
        """Publish the workspace first and compensate under the same writer lock on failure."""
        with self._lock:
            self._update(fields, after_write)

    def _update(self, fields: dict, after_write: Callable[[], None] | None) -> None:
        # The caller may keep editing nested dictionaries after a successful save.
        data = self.validate({**self.data, **deepcopy(fields)})
        if data == self.data and not self.recovered and after_write is None:
            return
        self.check_path()
        self.path.parent.mkdir(exist_ok=True)
        tmp = self.path.with_name(uuid.uuid4().hex+'.tmp')
        backup = None
        try:
            with tmp.open('x', encoding='utf8') as stream:
                json.dump(data, stream, ensure_ascii=False, separators=(',',':'))
                stream.flush()
                os.fsync(stream.fileno())
            with state_write(self._version, self.path):
                if after_write is not None and self.path.exists():
                    # Keep the original bytes, including a legacy/corrupt file, until
                    # the second atomic replacement has succeeded.
                    backup = self.path.with_name(uuid.uuid4().hex+'.bak')
                    with self.path.open('rb') as src, backup.open('xb') as dst:
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                        os.fsync(dst.fileno())
                version = state_version(tmp)
                tmp.replace(self.path)
                if after_write is not None:
                    try:
                        after_write()
                    except Exception:
                        try:
                            if backup is None:
                                self.path.unlink()
                            else:
                                backup.replace(self.path)
                            self._version = state_version(self.path)
                        except OSError:
                            backup = None  # Leave the recovery copy in place.
                            raise WorkspaceRecoveryError from None
                        raise
                self._version = version
                self.data, self.recovered = data, False
        finally:
            for path in (tmp, backup):
                if path is not None:
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        logging.getLogger(__name__).warning('WORKSPACE_TEMP_CLEANUP_FAILED')


def group_template() -> dict:
    project = dict(index=1, name='BGI Compass', folderName='GIManager_Restricted',
                   type='Javascript', status='Disabled', schedule='Daily', runNum=1,
                   jsScriptSettingsObject=load(DEFAULTS),
                   allowJsNotification=False, allowJsHTTPHash='')
    config = dict(pathingConfig=dict(enabled=False, autoPickEnabled=False, jsScriptUseEnabled=False),
                  enableShellConfig=False)
    return dict(index=1, name='BGI Compass · 专属组（未启用）', config=config, projects=[project])


def export_group(preview: dict) -> Path:
    if preview != group_template():
        raise ValueError('模板已变化，请重新预览')
    folder = local_dir('output')
    folder.mkdir(exist_ok=True)
    target = folder / ('GIManager_Group_' + uuid.uuid4().hex[:8] + '.json')
    with target.open('x', encoding='utf8') as f:
        json.dump(preview, f, ensure_ascii=False, indent=2)
    return target


def unique_keys(pairs: list[tuple[str, object]]) -> dict:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError('JSON 存在重复字段')
    return obj


def read_json(path: Path, *, limit: int = MAX_BYTES) -> object:
    if path.suffix.lower() != '.json' or not path.is_file() or path.stat().st_size > limit:
        if limit != MAX_BYTES:
            raise ValueError('本地草稿文件无效或过大。')
        raise ValueError('请选择不超过 512 KiB 的本地排期 JSON 文件')
    return json.loads(path.read_text('utf-8-sig'), object_pairs_hook=unique_keys)


def timestamp(value: str) -> datetime:
    if isinstance(value, str) and re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,3})?(?:Z|[+-](?:0[0-9]|1[0-4]):[0-5][0-9])', value):
        try:
            return datetime.fromisoformat(value.replace('Z','+00:00'))
        except ValueError:
            pass
    raise ValueError('日期无效，请使用带时区的时间，如 2027-01-01T04:00:00+08:00')


def check_ids(ids: list[int], count: int, mapping: dict[int, str], label: str) -> None:
    if (not isinstance(ids, list) or len(ids) != count or
            any(type(i) is not int or i not in mapping for i in ids) or len(set(ids)) != count):
        raise ValueError(f'{label}应包含 {count} 个不同的已知整数 ID')


def validate(rows: list, kind: str, chars: dict, now: datetime, importing: bool = False) -> list[dict]:
    if not isinstance(rows, list) or not rows:
        raise ValueError('排期必须为非空数组')
    avatars = {v['id']:v['element'] for v in chars.values()}
    result, seen = [], set()
    fields = {'theater':{'Elements','InitialAvatars','SpecialAvatars'}, 'hard':{'Name'},
              'windows':{'Name','Source','AnnouncementId','WindowKind'}}
    for row in rows:
        if not isinstance(row, dict) or set(row) != {'Id','Begin','End'} | fields[kind]:
            raise ValueError(LABELS[kind]+'字段缺失或包含未知字段')
        start, end = timestamp(row['Begin']), timestamp(row['End'])
        if end <= start:
            raise ValueError('结束时间必须晚于开始时间')
        if importing and end <= now:
            raise ValueError('排期已过期，请只导入当前或未来的条目')
        ident = row['Id']
        if kind == 'windows':
            if (not isinstance(ident,str) or not re.fullmatch(r'[1-9][0-9]*',ident) or
                    row['AnnouncementId'] != ident or row['WindowKind'] != 'stygian-disorder-outbreak'
                    or row['Source'] != 'mihoyo-official-news'):
                raise ValueError('幽境爆发期公告编号、来源或类型无效')
        elif type(ident) is not int or not 0 < ident <= 2**53-1:
            raise ValueError('排期 Id 必须是正整数')
        if ident in seen:
            raise ValueError('排期 Id 重复')
        seen.add(ident)
        if kind == 'theater':
            elements, opening, special = row['Elements'], row['InitialAvatars'], row['SpecialAvatars']
            check_ids(elements, 3, ELEMENTS, '元素')
            check_ids(opening, 6, avatars, '开幕角色')
            check_ids(special, 4, avatars, '特邀角色')
            if set(opening).intersection(special):
                raise ValueError('开幕与特邀角色不能重复')
            if {avatars[i] for i in opening} != {ELEMENTS[i] for i in elements}:
                raise ValueError('开幕角色与排期元素不匹配')
        elif not isinstance(row['Name'],str) or not row['Name'].strip():
            raise ValueError('幽境名称无效')
        result.append(row)
    result.sort(key=lambda r: timestamp(r['Begin']))
    if any(timestamp(b['Begin']) < timestamp(a['End']) for a,b in zip(result,result[1:])):
        raise ValueError('同类排期时间重叠')
    return result


class _DirectOnly(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl) -> None:
        return None


FETCH_TIMEOUT = 6


def refresh_schedule(url: str) -> str:
    invalid = '请输入 HTTP 或 HTTPS 排期 JSON 地址。'
    if (not isinstance(url, str) or not re.fullmatch(r'[\x21-\x7e]{1,2048}', url)
            or any(c in url for c in '\\#@')):
        raise ValueError(invalid)
    try:
        parsed = urllib.parse.urlsplit(url)
        if (parsed.scheme not in ('http','https') or not parsed.hostname or parsed.port == 0
                or parsed.netloc.endswith(':')):
            raise ValueError()
    except ValueError:
        raise ValueError(invalid) from None
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _DirectOnly())
    raw = bytearray()
    deadline = time.monotonic() + FETCH_TIMEOUT
    try:
        req = urllib.request.Request(url, headers={'Accept':'application/json'})
        with opener.open(req, timeout=FETCH_TIMEOUT) as response:
            if response.status != 200:
                raise ValueError('排期源未返回完整文件，请检查地址。')
            while len(raw) <= MAX_BYTES:
                chunk = response.read1(min(65536, MAX_BYTES+1-len(raw)))
                if time.monotonic() > deadline:
                    raise TimeoutError()
                if not chunk:
                    break
                raw.extend(chunk)
            if len(raw) > MAX_BYTES:
                raise ValueError('排期文件不能超过 512 KiB。')
            if response.length not in (None, 0):
                raise ValueError('排期下载不完整，请重试。')
    except urllib.error.HTTPError as exc:
        exc.close()
        raise ValueError('无法获取排期，请填写可直接下载的 JSON 地址。') from None
    except (OSError, http.client.HTTPException) as exc:
        if isinstance(getattr(exc, 'reason', exc), TimeoutError):
            raise ValueError('刷新超时，已保留原排期。') from None
        raise ValueError('无法连接排期源，已保留原排期。') from None
    return _install(json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_keys))


def import_schedule(path: str | Path) -> str:
    return _install(read_json(Path(path)))


def _install(data):
    if isinstance(data,dict):
        if set(data) != {'version','source','updatedAt','schedules'} or type(data['version']) is not int or data['version'] != 3 or \
                data['source'] != 'mihoyo-official-sources-mirror':
            raise ValueError('幽境爆发期文件格式无效')
        timestamp(data['updatedAt'])
        data = data['schedules']
        kind = 'windows'
    elif isinstance(data,list) and data and isinstance(data[0],dict):
        kind = 'theater' if 'Elements' in data[0] else 'windows' if 'WindowKind' in data[0] else 'hard'
    else:
        raise ValueError('请选择 RoleCombat 或 HardChallenge 排期文件')
    rows = validate(data, kind, catalog()['chars'], datetime.now(timezone.utc), importing=True)
    # Reject documents that would fail the same size check on the next read.
    payload = json.dumps(rows, ensure_ascii=False, separators=(',',':')).encode('utf8')
    if len(payload) > MAX_BYTES:
        raise ValueError('排期文件不能超过 512 KiB。')
    folder = local_dir('schedules')
    folder.mkdir(exist_ok=True)
    tmp = folder / (uuid.uuid4().hex+'.tmp')
    try:
        with tmp.open('xb') as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        tmp.replace(folder/(kind+'.json'))
    finally:
        tmp.unlink(missing_ok=True)
    return LABELS[kind] + f'已导入 {len(rows)} 期。请重新预览。'


def overrides(warnings: list[str] | None = None) -> dict[str, list[dict]]:
    """Never fall back to a packaged period if its local replacement is invalid."""
    result = {}
    folder = local_dir('schedules')
    if not folder.exists():
        return result
    chars = catalog()['chars']
    for kind,label in LABELS.items():
        path = folder/(kind+'.json')
        if not path.exists():
            continue
        try:
            if path.resolve() != folder.resolve()/path.name:
                raise ValueError('排期文件不能重定向')
            result[kind] = validate(read_json(path), kind, chars, datetime.now(timezone.utc))
        except (ValueError, OSError, RecursionError) as error:
            result[kind] = []
            if warnings is not None:
                warnings.append(f'• {label}本地排期无效，已停用。请重新导入。{error}')
    return result
