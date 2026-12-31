"""匹配本地策略，按需从 BetterGI 官方脚本仓库新增通用策略。"""
from functools import lru_cache
from itertools import combinations
from pathlib import Path
import hashlib
import re
import json

from src import game_data
from src import script_repo
from src.onboarding import checked, files, protected

_FOLDER = Path('User/AutoFight')
_LIMIT = 1024 * 1024
# 固定原生可识别的标准名，防止新版图鉴或外部输入引入旧解析器不认识的角色。
_NAMES = frozenset("""
旅行者 荧 空 奇偶·男性 奇偶·女性 神里绫华 琴 丽莎 芭芭拉 凯亚 迪卢克 雷泽 安柏 温迪 香菱
北斗 行秋 魈 凝光 可莉 钟离 菲谢尔 班尼特 达达利亚 诺艾尔 七七 重云 甘雨 阿贝多 迪奥娜
莫娜 刻晴 砂糖 辛焱 罗莎莉亚 胡桃 枫原万叶 烟绯 宵宫 托马 优菈 雷电将军 早柚 珊瑚宫心海
五郎 九条裟罗 荒泷一斗 八重神子 鹿野院平藏 夜兰 绮良良 埃洛伊 申鹤 云堇 久岐忍 神里绫人
柯莱 多莉 提纳里 妮露 赛诺 坎蒂丝 纳西妲 莱依拉 流浪者 珐露珊 瑶瑶 艾尔海森 迪希雅 米卡
卡维 白术 琳妮特 林尼 菲米尼 莱欧斯利 那维莱特 夏洛蒂 芙宁娜 夏沃蕾 娜维娅 嘉明 闲云
千织 希格雯 阿蕾奇诺 赛索斯 克洛琳德 艾梅莉埃 卡齐娜 基尼奇 玛拉妮 希诺宁 恰斯卡 欧洛伦
玛薇卡 茜特菈莉 蓝砚 梦见月瑞希 伊安珊 瓦雷莎 爱可菲 伊法 丝柯克 塔利雅 伊涅芙 菈乌玛
菲林斯 爱诺 奈芙尔 杜林 雅珂达 哥伦比娅 兹白 叶洛亚 法尔伽 莉奈娅 洛恩 尼可 布伦妮 桑多涅
阿罗夏 奥黛塔 沃雅妮莎 薇斯纳 瓦列里 米提亚 达妮卡 安娜丝塔夏
""".split())
SUBSCRIPTION_HINT = '请在 BetterGI 脚本仓库订阅与队伍匹配的战斗策略，确认 TXT 已保存到 User/AutoFight 后刷新。'


@lru_cache(maxsize=1)
def _aliases():
    # 图鉴别名可用于输入，脚本正文仅接受本版 BetterGI 已知的别名。
    aliases = {name: name for name in _NAMES}
    for name, info in game_data.catalog()['chars'].items():
        if name in _NAMES:
            for alias in info.get('aliases', []):
                aliases.setdefault(alias, name)
    native = aliases.copy()
    for key in ('堇云 莱伊拉 老伴 蓝剑 梦见岳瑞希 艾可飞 斯科克 丝科克 哥伦比亚 莉娅 露米妈 莉姐 咔库库 '
                '莉奈亚 丽奈娅 粉毛妖精 利奈亚 你可 布伦尼 木偶大人 木偶 达尼卡 冰神 冰之女皇').split():
        native.pop(key, None)
    native.update(主角='旅行者', 女主='荧', 男主='空', 岩莉莉='卡齐娜', Marionette='桑多涅',
                  水妖='沃雅妮莎', 沃='沃雅妮莎', 风仙='薇斯纳', 没头脑='薇斯纳')
    return aliases, native


def _members(value):
    """接受角色名列表、含 name 的记录、accountChars 字典或包含 chars 的队伍。"""
    if isinstance(value, dict) and ('chars' in value or 'accountChars' in value):
        value = value.get('chars', value.get('accountChars'))
    if isinstance(value, str) or isinstance(value, dict) and isinstance(value.get('name'), str):
        value = [value]
    if isinstance(value, dict):
        value = value.keys()
    for entry in value or ():
        name = entry.get('name') if isinstance(entry, dict) else entry
        if not isinstance(name, str) or not name.strip():
            raise ValueError('请提供有效的角色名。')
        yield name.strip()


# CombatCommand 会把 attack()、wait() 的空参数交给 double.Parse，必须显式给出秒数。
_SECONDS = r'[0-9]+(?:\.[0-9]+)?'
_METHODS = set(('skill e burst q attack 普攻 普通攻击 charge 重击 wait after 等待 ready 完成 check 检测 '
                'walk 行走 w a s d dash 冲刺 jump j 跳跃 mousedown mouseup click moveby keydown keyup '
                'keypress scroll verticalscroll round').split())
_COMMAND = re.compile(r'([^(),|\s]+)\s*(?:\(([^()]*)\))?\s*(,|$)')


def _valid_rounds(args):
    # 原生解析器展开闭区间。排除倒序、非正数及过大的区间，不在本地展开。
    for item in (args or '').split(','):
        match = re.fullmatch(r'\s*([0-9]{1,5})(?:\s*-\s*([0-9]{1,5}))?\s*', item)
        if not match or not 0 < int(match[1]) <= int(match[2] or match[1]):
            return False
    return True


def _check_commands(commands):
    for part in commands.split('|'):
        part = part.strip()
        pos = 0
        while pos < len(part):
            match = _COMMAND.match(part, pos)
            if not match or match[1] not in _METHODS:
                raise ValueError('无法识别战斗指令。')
            method, args, _ = match.groups()
            if method == 'round' and (pos or not match[3] or not _valid_rounds(args)):
                raise ValueError('无效的回合范围。')
            if method in ('walk', '行走'):
                parts = (args or '').split(',')
                if len(parts) != 2 or not re.fullmatch(_SECONDS, parts[1].strip()) or float(parts[1]) <= 0:
                    raise ValueError('无效的行走参数。')
            if method in ('wait', 'after', '等待', 'w', 'a', 's', 'd') or (
                    method in ('attack', '普攻', '普通攻击', 'charge', '重击', 'dash', '冲刺') and args is not None):
                if not re.fullmatch(_SECONDS, (args or '').strip()):
                    raise ValueError('缺少有效时长。')
            pos = match.end()
            while pos < len(part) and part[pos].isspace():
                pos += 1
        if not pos:
            raise ValueError('缺少战斗指令。')


def _parse(content):
    if not isinstance(content, str) or len(content.encode('utf-8')) > _LIMIT or '\x00' in content:
        raise ValueError('策略文本无效或过大。')
    names = set()
    for line in re.split(r'[\r\n]+', content.removeprefix('\ufeff')):
        line = line.strip()
        if not line or line.startswith(('#', '//')):
            continue
        for statement in line.replace('，', ',').replace('（', '(').split(';'):
            if not statement:
                continue
            name, _, commands = statement.strip().partition(' ')
            name = _aliases()[1].get(name)
            if name not in _NAMES or not commands.strip():
                raise ValueError('每行须以 BetterGI 支持的角色名和空格开头。')
            _check_commands(commands.strip())
            names.add(name)
    if not names:
        raise ValueError('策略中没有可识别的角色。')
    return names


def match_strategies(root, team_or_chars, domain=None):
    """返回按匹配度降序排列的候选列表。超过四名视为持有角色池。"""
    aliases, _ = _aliases()
    team = {aliases.get(name, name) for name in _members(team_or_chars)}
    if not team or not root:
        return []
    root = Path(root)
    candidates = []
    for relative in files(root, _FOLDER, '.txt'):
        try:
            path = checked(root, relative)
            with path.open('rb') as stream:
                raw = stream.read(_LIMIT + 1)
            if len(raw) > _LIMIT:
                continue
            encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            names = _parse(raw.decode(encoding))
        except (OSError, ValueError):
            continue
        matched = team & names
        if not matched:
            continue
        missing = names - team
        if len(names) > 4 or any(k in path.stem for k in ('通用', '万能', '兜底')):
            kind, label, base = 'generic', '通用兜底', 0
        elif names == team or (len(team) > 4 and not missing):
            kind, label, base = 'exact', '完全匹配', 200
        else:
            kind, label, base = 'partial', '部分匹配', 100
        filename = sorted(n for n in matched if n in path.stem)
        domain_hit = bool(domain and str(domain) in path.stem)
        # 档位优先，再按正文命中人数、额外角色数、文件名与秘境排序。
        points = dict(base=base, matched=20 * min(len(matched), 4),
                      missing=-2 * min(len(missing), 5), filename=min(len(filename), 4),
                      domain=3 if domain_hit else 0)
        candidates.append(dict(name=path.stem, path=str(path), relative=relative.as_posix(),
                               kind=kind, label=label, score=sum(points.values()), breakdown=points,
                               digest=hashlib.sha256(raw).hexdigest(),
                               matched=sorted(matched), missing=sorted(missing), filenameMatches=filename,
                               uncovered=sorted(team - names) if len(team) <= 4 else []))
    return sorted(candidates, key=lambda c: (-c['score'], c['relative'].casefold(), c['relative']))

# Count party protection at base constellation. Do not rely on self-healing,
# weapons, or switching Furina away from her usual off-field damage stance.
_SHIELD = set('钟离 诺艾尔 迪奥娜 辛焱 托马 绮良良 莱依拉 白术 茜特菈莉 蓝砚 塔利雅 伊涅芙 尼可 瓦列里 达妮卡'.split())
_HEAL = set('琴 芭芭拉 班尼特 七七 迪奥娜 早柚 珊瑚宫心海 久岐忍 多莉 瑶瑶 米卡 白术 夏洛蒂 夏沃蕾 闲云 '
            '希格雯 梦见月瑞希 爱可菲 伊法 雅珂达 莉奈娅 沃雅妮莎 阿罗夏'.split())
_OFF_FIELD = set('香菱 行秋 菲谢尔 北斗 凯亚 阿贝多 雷电将军 珊瑚宫心海 八重神子 夜兰 久岐忍 纳西妲 瑶瑶 '
                 '芙宁娜 千织 艾梅莉埃 欧洛伦 玛薇卡 爱可菲 伊涅芙 爱诺 杜林 哥伦比娅 莉奈娅 达妮卡 阿罗夏'.split())
_AIM = set('安柏 甘雨 提纳里 林尼 赛索斯'.split())
_MANUAL = set('胡桃 魈 基尼奇 玛拉妮 达达利亚 可莉'.split())
_REACTIONS = [('水草雷','超绽放'), ('水火','蒸发'), ('草雷','激化'), ('水雷','感电'), ('水冰','冻结'),
              ('火冰','融化'), ('水草','绽放'), ('冰雷','超导'), ('火雷','超载'), ('火草','燃烧')]


def recommend_teams(levels, candidates):
    """Return ranked previews. Only a native strategy covering all four can be adopted."""
    chars = game_data.catalog()['chars']
    levels = {n:v for n,v in levels.items() if n in chars and type(v) is int and 1 <= v <= 90}
    if len(levels) < 4:
        return [], '已知角色不足 4 名，请先同步角色和等级。'
    sustain = (_SHIELD | _HEAL | {'希诺宁'}) & levels.keys()
    if not sustain:
        return [], '角色池中未找到可提供护盾或治疗的角色，请补充同步。'
    elements = {n:chars[n]['element'][0] for n in levels}
    def rank(n):
        return (-levels[n] - 12*(n in _OFF_FIELD) + 48*(n in _AIM) + 24*(n in _MANUAL), n)

    def protection(team):
        shields, healers = team & _SHIELD, team & _HEAL
        if '希诺宁' in team and sum(elements[n] in '水火冰雷' for n in team)>=2:
            healers = healers | {'希诺宁'}
        return shields, healers

    # Include every dedicated strategy, even for low-level characters. For
    # general files bound the search per distinct coverage set on large accounts.
    choices = {}
    pools = {}
    for c in candidates:
        names = frozenset(c['matched']).intersection(levels)
        if c['kind']=='exact' and len(names)==4 and not c['missing'] and any(protection(names)):
            choices.setdefault(names, c)
        elif c['kind']=='generic' and len(names)>=4:
            pools.setdefault(names, c)
    for pool, strategy in [*pools.items(), (set(levels), None)]:
        if strategy is None and choices:
            break
        if not pool & sustain:
            continue
        top = sorted(pool, key=rank)[:12]
        top += sorted(pool & sustain, key=rank)[:4]
        if '希诺宁' in pool:
            top += sorted((n for n in pool if elements[n] in '水火冰雷'), key=rank)[:2]
        for group in combinations(dict.fromkeys(top), 4):
            team = frozenset(group)
            if team & sustain and any(protection(team)):
                choices.setdefault(team, strategy)

    cards = []
    for team, strategy in choices.items():
        shields, healers = protection(team)
        types = {elements[n] for n in team}
        reaction = next((label for keys,label in _REACTIONS if types.issuperset(keys)), '')
        if not reaction and types & set('水火冰雷'):
            reaction = '扩散' if '风' in types else '结晶' if '岩' in types else ''
        members = sorted(team, key=lambda n:(n in sustain, -levels[n], n))
        off = [n for n in members if n in _OFF_FIELD]
        aimed = team & _AIM
        exact = strategy and strategy['kind']=='exact'
        points = dict(练度=sum(levels[n] for n in team)//4,
                      生存=15+5*bool(shields and healers)-6*(len(shields | healers)-1),
                      脱手=4*len(off), 瞄准=-18*len(aimed), 手操=-9*len(team & _MANUAL),
                      反应=10 if reaction else 0,
                      策略=32 if exact else 8 if strategy else 0)
        tags = [label for label,yes in [('护盾',shields),('治疗',healers),(reaction,reaction)] if yes]
        reasons = []
        if shields:
            reasons.append(next(n for n in members if n in shields)+'提供护盾')
        if healers:
            reasons.append(next(n for n in members if n in healers)+'负责治疗')
        if off and len(reasons)<2:
            reasons.append('、'.join(off[:3])+'可脱手')
        if aimed:
            reasons.append('需留意瞄准')
        cards.append(dict(team=members, levels=[levels[n] for n in members], tags=tags,
                          score=sum(points.values()), breakdown=points, reason='，'.join(reasons),
                          strategy=strategy['name'] if strategy else '',
                          kind=strategy['kind'] if strategy else 'none',
                          digest=strategy['digest'] if strategy else ''))
    cards.sort(key=lambda c:(c['kind']!='exact', -c['score'], c['team']))
    if not cards:
        return [], '暂时无法组成有护盾或治疗的四人队，请补充同步。'
    return cards[:3], '' if cards[0]['strategy'] else '尚无覆盖整队的策略。请订阅通用策略或导入已有策略。'


# repo.json supplies a commit and filenames only. Pin the body for every origin.
_GENERIC = {
    '全配队通用（日常向）.txt': '8f837b6a0020cdab38fad5b58a0ba22baa6b4a1cbdabde4f8f1cf0e6deac2d1f',
    '万能战斗策略（萌新推荐）.txt': 'cde82fcfed44b128bf5be429a58eefa74982391f8b9516f98cc5b449880f39e8',
}


def _download(ref, path, limit, verify):
    try:
        return script_repo.download(ref, path, limit, verify, _GENERIC.get(Path(path).name))
    except ValueError as exc:
        raise ValueError(str(exc) + SUBSCRIPTION_HINT) from exc


def _index(raw):
    data = json.loads(raw.decode('utf-8-sig'))
    ref = data['build']['sourceCommit']
    if not re.fullmatch('[0-9a-f]{40}', ref):
        raise ValueError
    combat, = [entry for entry in data['indexes']
               if entry['name'] == 'combat' and entry['type'] == 'directory']
    names = {entry['name'] for entry in combat['children'] if entry['type'] == 'file'}
    found = [name for name in _GENERIC if name in names]
    if not found:
        raise ValueError
    return ref, found


def _strategy_text(raw):
    content = raw.decode('utf-8-sig')
    if any(not c.isprintable() and c not in '\n\r\t\u3000\xa0' for c in content):
        raise ValueError
    _parse(content)
    return raw


def _publish(root, name, raw):
    if name not in _GENERIC:
        raise ValueError('策略文件名无效。')
    return script_repo.publish(root, _FOLDER / name, raw)


def subscribe(root):
    if not root or protected(Path(root)):
        raise ValueError('请先连接独立安装的 BetterGI-MCP。' + SUBSCRIPTION_HINT)
    root = Path(root)
    if not checked(root).is_dir():
        raise ValueError('安装目录不存在，请重新检查。')
    checked(root, _FOLDER)
    ref, names = _download('main', 'repo.json', 12 * _LIMIT, _index)
    added, skipped, failed = [], [], []
    for name in names:
        try:
            path = checked(root, _FOLDER / name)
            if path.is_file():
                skipped.append(name)
                continue
            raw = _download(ref, 'repo/combat/' + name, _LIMIT, _strategy_text)
            (added if _publish(root, name, raw) else skipped).append(name)
        except (ValueError, OSError):
            failed.append(name)
    message = f'已新增 {len(added)} 份通用策略，保留 {len(skipped)} 份同名文件。'
    if failed:
        message += '下载、校验或写入失败，请检查网络和目录权限。' + SUBSCRIPTION_HINT
    return dict(added=added, skipped=skipped, failed=failed, message=message)
