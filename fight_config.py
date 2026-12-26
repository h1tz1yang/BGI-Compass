"""BetterGI 0.68.0 原生 TXT 策略。只生成一轮，重复与结束检测由 AutoFightTask 管理。

依据 Ibenlau/BetterGI-MCP-source @ e23473d36996400f92d308edcea996ec78c30f77
BetterGenshinImpact/GameTask/AutoFight/{Script,Config,Assets/combat_avatar.json}。
"""
from functools import lru_cache
from pathlib import Path, PureWindowsPath
import re

import game_data
from onboarding import checked, files, protected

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
_SHIELD = set('钟离 迪奥娜 莱依拉 绮良良 托马 诺艾尔 辛焱 蓝砚 茜特菈莉 伊涅芙'.split())
_HEAL = set('琴 班尼特 芭芭拉 七七 早柚 珊瑚宫心海 久岐忍 白术 瑶瑶 多莉 米卡 夏洛蒂 闲云 希格雯 爱可菲'.split())
_SUPPORT = set('芙宁娜 行秋 夜兰 菲谢尔 香菱 纳西妲 砂糖 枫原万叶 温迪 八重神子 北斗 莫娜 申鹤 阿贝多 五郎 九条裟罗 云堇 珐露珊 希诺宁 柯莱'.split())
_CARRY = set('迪卢克 雷泽 胡桃 那维莱特 雷电将军 神里绫华 神里绫人 甘雨 刻晴 可莉 魈 烟绯 宵宫 优菈 荒泷一斗 达达利亚 艾尔海森 赛诺 提纳里 流浪者 林尼 莱欧斯利 阿蕾奇诺 克洛琳德 玛薇卡 丝柯克'.split())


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
        value = [dict(info, name=name) if isinstance(info, dict) else name for name, info in value.items()]
    for entry in value or ():
        info = entry if isinstance(entry, dict) else {'name': entry}
        name = info.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ValueError('请提供有效的角色名。')
        yield name.strip(), info


# CombatCommand 会把 attack()、wait() 的空参数交给 double.Parse，必须显式给出秒数。
_SECONDS = r'[0-9]+(?:\.[0-9]+)?'
_BASIC = re.compile(r'e\((?:hold)?\)|q\(\)|(?:attack|charge|wait)\((' + _SECONDS + r')\)')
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


def _check_commands(commands, basic):
    """安装仅允许有界基础动作。扫描时也识别原生别名、多参数和分轮策略。"""
    if basic:
        for token in commands.split(','):
            match = _BASIC.fullmatch(token.strip())
            if not match or match[1] and not 0 < float(match[1]) <= 15:
                raise ValueError('请使用基础战斗指令，单次时长须大于 0 且不超过 15 秒。')
        return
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


def _parse(content, *, basic):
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
            if not basic:
                name = _aliases()[1].get(name)
            if name not in _NAMES or not commands.strip():
                raise ValueError('每行须以 BetterGI 支持的角色名和空格开头。')
            _check_commands(commands.strip(), basic)
            names.add(name)
    if not names or (basic and len(names) > 4):
        raise ValueError('基础策略需要 1 至 4 名有效角色。')
    return names


def match_strategies(root, team_or_chars, domain=None):
    """返回按匹配度降序排列的候选列表。超过四名视为持有角色池。"""
    aliases, _ = _aliases()
    team = {aliases.get(name, name) for name, _ in _members(team_or_chars)}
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
            names = _parse(raw.decode(encoding), basic=False)
        except (OSError, ValueError):
            continue
        matched = team & names
        if not matched:
            continue
        missing = names - team
        if len(names) > 4 or '通用' in path.stem or '兜底' in path.stem:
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
                               matched=sorted(matched), missing=sorted(missing), filenameMatches=filename,
                               uncovered=sorted(team - names) if len(team) <= 4 else []))
    return sorted(candidates, key=lambda c: (-c['score'], c['relative'].casefold(), c['relative']))


def _priority(name, info):
    if name in _CARRY:
        return 5
    if name in _SHIELD:
        return 0
    if name in _HEAL:
        return 1
    if name in _SUPPORT:
        return 2
    # 未标注定位时优先让近战或能持续附着元素的法器角色站场，同分保留队伍顺序。
    weapon = info.get('weaponType', info.get('weapon'))
    if weapon in (1, 11, 13, '单手剑', '双手剑', '长柄武器'):
        return 4
    if weapon in (10, '法器') and info.get('element'):
        return 4
    return 3


def generate_strategy(team_chars, catalog):
    """返回 name、content、message、team、roles，供预览确认后单独安装。"""
    chars = catalog.get('chars', catalog)
    aliases, _ = _aliases()
    members = {}
    for raw, info in _members(team_chars):
        name = aliases.get(raw, raw)
        if name not in _NAMES:
            raise ValueError(f'BetterGI 0.68.0 无法识别角色「{raw}」。')
        if name in members:
            raise ValueError('队伍中不能有重复角色。')
        members[name] = {**chars.get(name, {}), **info}
    if not 1 <= len(members) <= 4:
        raise ValueError('请选择 1 至 4 名角色。')
    priority = {name: _priority(name, info) for name, info in members.items()}
    carry = max(members, key=priority.get)
    order = sorted((n for n in members if n != carry), key=priority.get) + [carry]
    lines, roles = [], {}
    for name in order:
        roles[name] = ('主C' if name == carry else '护盾' if name in _SHIELD else
                       '治疗' if name in _HEAL else '后台辅助')
        skill = 'e(hold)' if name in ('钟离', '迪奥娜') else 'e()'
        actions = [skill, 'wait(0.4)', 'q()']
        if name == carry:
            attack = 'charge(3)' if name in ('那维莱特', '甘雨', '林尼', '提纳里') else 'attack(4)'
            actions.extend(['wait(0.4)', attack])
        lines.append(name + ' ' + ','.join(actions))
    content = '\n'.join(lines) + '\n'
    _parse(content, basic=True)
    return dict(name='Compass-' + '-'.join(members), content=content, team=list(members),
                roles=roles, message='已为 ' + ' / '.join(members) + f' 生成基础循环，由{carry}站场。')


def install_strategy(target_root, name, content, overwrite=False):
    """只安装基础策略。兼容 overwrite 参数，即使传 True 也绝不覆盖。"""
    root = Path(target_root)
    win = PureWindowsPath(root)
    original = PureWindowsPath(r'D:\BetterGI')
    if win == original or original in win.parents or protected(root):
        raise ValueError('受保护的 BetterGI 目录禁止写入。')
    if not isinstance(name, str):
        raise ValueError('策略文件名无效。')
    stem = name[:-4] if name.lower().endswith('.txt') else name
    if (not stem or len(stem) > 100 or stem != stem.strip() or stem.endswith('.')
            or re.search(r'[<>:"/\\|?*\x00-\x1f]', stem)
            or re.fullmatch(r'CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]',
                            stem.split('.')[0].rstrip(), re.I)):
        raise ValueError('策略文件名无效。')
    _parse(content, basic=True)
    if not checked(root).is_dir():
        raise ValueError('请先选择已有的安装目录。')
    for folder in (_FOLDER.parent, _FOLDER):
        checked(root, folder).mkdir(exist_ok=True)
    relative = _FOLDER / (stem + '.txt')
    path = checked(root, relative)
    try:
        with path.open('x', encoding='utf-8', newline='\n') as stream:
            stream.write(content)
    except FileExistsError:
        return dict(status='exists', path=str(path), message='同名策略已存在，已保留原文件。')
    return dict(status='created', path=str(path), message='已添加战斗策略。')
