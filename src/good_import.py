"""GOOD keys joined by ID to the CHS catalog using the public tables in
frzyc/genshin-optimizer libs/gi/dm/src/mapping/{character,weapon}.ts.
"""
from src.resources import GOOD_KEYS, load
from src import good
from src import offline
from src.game_data import overlay

KEYS = load(GOOD_KEYS)
for group in ('characters', 'weapons'):
    KEYS[group].update(overlay().get('good', {}).get(group, {}))


# GOOD omits piece names and main stat values. Localized equipment labels and
# display values indexed by rarity and level, from frzyc/genshin-optimizer
# libs/gi/dm-localization/assets/locales/chs and libs/gi/stats/Data/Artifacts.
SLOTS = ('flower','plume','sands','goblet','circlet')
SETS = {
    'ResolutionOfSojourner': ('行者之心', '故人之心', '归乡之羽', '逐光之石', '异国之盏', '感别之冠'),
    'BraveHeart': ('勇士之心', '勇士的勋章', '勇士的期许', '勇士的坚毅', '勇士的壮行', '勇士的冠冕'),
    'DefendersWill': ('守护之心', '守护之花', '守护徽印', '守护座钟', '守护之皿', '守护束带'),
    'TinyMiracle': ('奇迹', '奇迹之花', '奇迹之羽', '奇迹之沙', '奇迹之杯', '奇迹耳坠'),
    'Berserker': ('战狂', '战狂的蔷薇', '战狂的翎羽', '战狂的时计', '战狂的骨杯', '战狂的鬼面'),
    'MartialArtist': ('武人', '武人的红花', '武人的羽饰', '武人的水漏', '武人的酒杯', '武人的头巾'),
    'Instructor': ('教官', '教官的胸花', '教官的羽饰', '教官的怀表', '教官的茶杯', '教官的帽子'),
    'Gambler': ('赌徒', '赌徒的胸花', '赌徒的羽饰', '赌徒的怀表', '赌徒的骰盅', '赌徒的耳环'),
    'TheExile': ('流放者', '流放者之花', '流放者之羽', '流放者怀表', '流放者之杯', '流放者头冠'),
    'Adventurer': ('冒险家', '冒险家之花', '冒险家尾羽', '冒险家怀表', '冒险家金杯', '冒险家头带'),
    'LuckyDog': ('幸运儿', '幸运儿绿花', '幸运儿鹰羽', '幸运儿沙漏', '幸运儿之杯', '幸运儿银冠'),
    'Scholar': ('学士', '学士的书签', '学士的羽笔', '学士的时钟', '学士的墨杯', '学士的镜片'),
    'TravelingDoctor': ('游医', '游医的银莲', '游医的枭羽', '游医的怀钟', '游医的药壶', '游医的方巾'),
    'BlizzardStrayer': ('冰风迷途的勇士', '历经风雪的思念', '摧冰而行的执望', '冰雪故园的终期', '遍结寒霜的傲骨', '破冰踏雪的回音'),
    'Thundersoother': ('平息鸣雷的尊者', '平雷之心', '平雷之羽', '平雷之刻', '平雷之器', '平雷之冠'),
    'Lavawalker': ('渡过烈火的贤人', '渡火者的决绝', '渡火者的解脱', '渡火者的煎熬', '渡火者的醒悟', '渡火者的智慧'),
    'MaidenBeloved': ('被怜爱的少女', '远方的少女之心', '少女飘摇的思念', '少女苦短的良辰', '少女片刻的闲暇', '少女易逝的芳颜'),
    'GladiatorsFinale': ('角斗士的终幕礼', '角斗士的留恋', '角斗士的归宿', '角斗士的希冀', '角斗士的酣醉', '角斗士的凯旋'),
    'ViridescentVenerer': ('翠绿之影', '野花记忆的绿野', '猎人青翠的箭羽', '翠绿猎人的笃定', '翠绿猎人的容器', '翠绿的猎人之冠'),
    'WanderersTroupe': ('流浪大地的乐团', '乐团的晨光', '琴师的箭羽', '终幕的时计', '吟游者之壶', '指挥的礼帽'),
    'ThunderingFury': ('如雷的盛怒', '雷鸟的怜悯', '雷灾的孑遗', '雷霆的时计', '降雷的凶兆', '唤雷的头冠'),
    'CrimsonWitchOfFlames': ('炽烈的炎之魔女', '魔女的炎之花', '魔女常燃之羽', '魔女破灭之时', '魔女的心之火', '焦灼的魔女帽'),
    'NoblesseOblige': ('昔日宗室之仪', '宗室之花', '宗室之翎', '宗室时计', '宗室银瓮', '宗室面具'),
    'BloodstainedChivalry': ('染血的骑士道', '染血的铁之心', '染血的黑之羽', '骑士染血之时', '染血骑士之杯', '染血的铁假面'),
    'PrayersForIllumination': ('祭火之人', '', '', '', '', '祭火礼冠'),
    'PrayersForDestiny': ('祭水之人', '', '', '', '', '祭水礼冠'),
    'PrayersForWisdom': ('祭雷之人', '', '', '', '', '祭雷礼冠'),
    'PrayersToSpringtime': ('祭冰之人', '', '', '', '', '祭冰礼冠'),
    'ArchaicPetra': ('悠古的磐岩', '磐陀裂生之花', '嵯峨群峰之翼', '星罗圭璧之晷', '巉岩琢塑之樽', '不动玄石之相'),
    'RetracingBolide': ('逆飞的流星', '夏祭之花', '夏祭终末', '夏祭之刻', '夏祭水玉', '夏祭之面'),
    'HeartOfDepth': ('沉沦之心', '饰金胸花', '追忆之风', '坚铜罗盘', '沉波之盏', '酒渍船帽'),
    'TenacityOfTheMillelith': ('千岩牢固', '勋绩之花', '昭武翎羽', '金铜时晷', '盟誓金爵', '将帅兜鍪'),
    'PaleFlame': ('苍白之火', '无垢之花', '贤医之羽', '停摆之刻', '超越之盏', '嗤笑之面'),
    'ShimenawasReminiscence': ('追忆之注连', '羁缠之花', '思忆之矢', '朝露之时', '祈望之心', '无常之面'),
    'EmblemOfSeveredFate': ('绝缘之旗印', '明威之镡', '切落之羽', '雷云之笼', '绯花之壶', '华饰之兜'),
    'HuskOfOpulentDreams': ('华馆梦醒形骸记', '荣花之期', '华馆之羽', '众生之谣', '梦醒之瓢', '形骸之笠'),
    'OceanHuedClam': ('海染砗磲', '海染之花', '渊宫之羽', '离别之贝', '真珠之笼', '海祇之冠'),
    'VermillionHereafter': ('辰砂往生录', '生灵之华', '潜光片羽', '阳辔之遗', '结契之刻', '虺雷之姿'),
    'EchoesOfAnOffering': ('来歆余响', '魂香之花', '垂玉之叶', '祝祀之凭', '涌泉之盏', '浮溯之珏'),
    'DeepwoodMemories': ('深林的记忆', '迷宫的游人', '翠蔓的智者', '贤智的定期', '迷误者之灯', '月桂的宝冠'),
    'GildedDreams': ('饰金之梦', '梦中的铁花', '裁断的翎羽', '沉金的岁月', '如蜜的终宴', '沙王的投影'),
    'DesertPavilionChronicle': ('沙上楼阁史话', '众王之都的开端', '黄金邦国的结末', '失落迷途的机芯', '迷醉长梦的守护', '流沙贵嗣的遗宝'),
    'FlowerOfParadiseLost': ('乐园遗落之花', '月女的华彩', '谢落的筵席', '凝结的时刻', '守秘的魔瓶', '紫晶的花冠'),
    'NymphsDream': ('水仙之梦', '旅途中的鲜花', '坏巫师的羽杖', '水仙的时时刻刻', '勇者们的茶会', '恶龙的单片镜'),
    'VourukashasGlow': ('花海甘露之光', '灵光源起之蕊', '琦色灵彩之羽', '久远花落之时', '无边酣乐之筵', '灵光明烁之心'),
    'MarechausseeHunter': ('逐影猎人', '猎人的胸花', '杰作的序曲', '裁判的时刻', '遗忘的容器', '老兵的容颜'),
    'GoldenTroupe': ('黄金剧团', '黄金乐曲的变奏', '黄金飞鸟的落羽', '黄金时代的先声', '黄金之夜的喧嚣', '黄金剧团的奖赏'),
    'SongOfDaysPast': ('昔时之歌', '昔时遗落之誓', '昔时浮想之思', '昔时回映之音', '昔时应许之梦', '昔时传奏之诗'),
    'NighttimeWhispersInTheEchoingWoods': ('回声之林夜话', '无私的妆饰花', '诚恳的蘸水笔', '忠实的砂时计', '慷慨的墨水瓶', '慈爱的淑女帽'),
    'FragmentOfHarmonicWhimsy': ('谐律异想断章', '谐律交响的前奏', '古海玄幽的夜想', '命途轮转的谐谑', '灵露倾洒的狂诗', '异想零落的圆舞'),
    'UnfinishedReverie': ('未竟的遐思', '暗结的明花', '褪光的翠尾', '举业的识刻', '筹谋的共樽', '失冕的宝冠'),
    'ScrollOfTheHeroOfCinderCity': ('烬城勇者绘卷', '驯兽师的护符', '巡山客的信标', '秘术家的金盘', '游学者的爪杯', '魔战士的羽面'),
    'ObsidianCodex': ('黑曜秘典', '异种的期许', '灵髓的根脉', '夜域的迷思', '纷争的前宴', '诸圣的礼冠'),
    'LongNightsOath': ('长夜之誓', '执灯人的誓词', '夜鸣莺的尾羽', '不死者的哀铃', '未吹响的号角', '被浸染的缨盔'),
    'FinaleOfTheDeepGalleries': ('深廊终曲', '深廊的回奏之歌', '深廊的漫远之约', '深廊的湮落之刻', '深廊的饫赐之宴', '深廊的遂失之冕'),
    'NightOfTheSkysUnveiling': ('穹境示现之夜', '渴真之花', '深罪之羽', '谕告之钟', '满溢之壶', '永劫之冕'),
    'SilkenMoonsSerenade': ('纺月的夜歌', '流离者的晶泪', '受福者的白羽', '祭霜者的迷狂', '至纯者的欢荣', '司信者的圣冕'),
    'AubadeOfMorningstarAndMoon': ('晨星与月的晓歌', '献与月的华梦', '献与月的离光', '献与月的终时', '献与月的酹祭', '献与月的银冕'),
    'ADayCarvedFromRisingWinds': ('风起之日', '风花的箴铭', '晨光的明誓', '春律的片刻', '未言的宴话', '哀慕的恋歌'),
    'CelestialGift': ('天之美赐', '天授之馨', '天授之殁', '天授之令', '天授之禄', '天授之冕'),
    'DisenchantmentInDeepShadow': ('影中沉凝的幻灭', '止于荣礼的缎彩', '止于妙想成型的锋毫', '止于宏伟梦醒的时刻', '止于祝庆的喝礼', '止于阔步跌坠的灵摆'),
    'ScarletProof': ('血红之证', '感谢你的奉献', '铭记你的功勋', '授予你的年华', '饮尽你的血泪', '缅怀你的信仰'),
    'HeartOfTheFurnace': ('炉火融炼之心', '熔铸者的揣度', '熔铸者的观测', '熔铸者的计算', '熔铸者的雅量', '熔铸者的继志'),
    'EpochalAdvent': ('肇史之遗', '恩典之华', '承命之翎', '含信之晷', '坚贞之盏', '公义之冕'),
    'EmpyreanSojourn': ('遥天奉翠华引', '尘露一捻', '清溪拾羽', '玉漏眠迟', '韶景倾杯', '晴云选冠'),
}
STAT_NAMES = {
    'hp':'生命值', 'hp_':'生命值', 'atk':'攻击力', 'atk_':'攻击力', 'def':'防御力', 'def_':'防御力',
    'eleMas':'元素精通', 'enerRech_':'元素充能效率', 'critRate_':'暴击率', 'critDMG_':'暴击伤害',
    'heal_':'治疗加成', 'physical_dmg_':'物理伤害加成',
    **{key+'_dmg_':name+'元素伤害加成' for key,name in zip(
        ('pyro','hydro','dendro','electro','anemo','cryo','geo'), '火水草雷风冰岩')},
}
# Percentage stats are stored in tenths of a percent.
MAIN_VALUES = {
    'hp': (
        (129, 178, 227, 275, 324),
        (258, 331, 404, 478, 551, 624, 697, 770, 843),
        (430, 552, 674, 796, 918, 1040, 1162, 1283, 1405, 1527, 1649, 1771, 1893),
        (645, 828, 1011, 1194, 1377, 1559, 1742, 1925, 2108, 2291, 2474, 2657, 2839, 3022, 3205, 3388, 3571),
        (717, 920, 1123, 1326, 1530, 1733, 1936, 2139, 2342, 2545, 2749, 2952, 3155, 3358, 3561, 3764, 3967, 4171, 4374, 4577, 4780),
    ),
    'atk': (
        (8, 12, 15, 18, 21),
        (17, 22, 26, 31, 36, 41, 45, 50, 55),
        (28, 36, 44, 52, 60, 68, 76, 84, 91, 99, 107, 115, 123),
        (42, 54, 66, 78, 90, 102, 113, 125, 137, 149, 161, 173, 185, 197, 209, 221, 232),
        (47, 60, 73, 86, 100, 113, 126, 139, 152, 166, 179, 192, 205, 219, 232, 245, 258, 272, 285, 298, 311),
    ),
    'hp_': (
        (31, 43, 55, 67, 79),
        (42, 54, 66, 78, 90, 101, 113, 125, 137),
        (52, 67, 82, 97, 112, 127, 142, 156, 171, 186, 201, 216, 231),
        (63, 81, 99, 116, 134, 152, 170, 188, 206, 223, 241, 259, 277, 295, 313, 330, 348),
        (70, 90, 110, 129, 149, 169, 189, 209, 228, 248, 268, 288, 308, 328, 347, 367, 387, 407, 427, 446, 466),
    ),
    'def_': (
        (39, 54, 69, 84, 99),
        (52, 67, 82, 97, 112, 127, 142, 156, 171),
        (66, 84, 103, 121, 140, 158, 177, 196, 214, 233, 251, 270, 288),
        (79, 101, 123, 146, 168, 190, 212, 235, 257, 279, 302, 324, 346, 368, 391, 413, 435),
        (87, 112, 137, 162, 186, 211, 236, 261, 286, 310, 335, 360, 385, 409, 434, 459, 484, 508, 533, 558, 583),
    ),
    'eleMas': (
        (13, 17, 22, 27, 32),
        (17, 22, 26, 31, 36, 41, 45, 50, 55),
        (21, 27, 33, 39, 45, 51, 57, 63, 69, 75, 80, 86, 92),
        (25, 32, 39, 47, 54, 61, 68, 75, 82, 89, 97, 104, 111, 118, 125, 132, 139),
        (28, 36, 44, 52, 60, 68, 76, 84, 91, 99, 107, 115, 123, 131, 139, 147, 155, 163, 171, 179, 187),
    ),
    'enerRech_': (
        (35, 48, 61, 75, 88),
        (47, 60, 73, 86, 99, 113, 126, 139, 152),
        (58, 75, 91, 108, 124, 141, 157, 174, 190, 207, 223, 240, 256),
        (70, 90, 110, 129, 149, 169, 189, 209, 228, 248, 268, 288, 308, 328, 347, 367, 387),
        (78, 100, 122, 144, 166, 188, 210, 232, 254, 276, 298, 320, 342, 364, 386, 408, 430, 452, 474, 496, 518),
    ),
    'critRate_': (
        (21, 29, 37, 45, 53),
        (28, 36, 44, 52, 60, 68, 76, 83, 91),
        (35, 45, 55, 65, 75, 84, 94, 104, 114, 124, 134, 144, 154),
        (42, 54, 66, 78, 90, 101, 113, 125, 137, 149, 161, 173, 185, 197, 208, 220, 232),
        (47, 60, 73, 86, 99, 113, 126, 139, 152, 166, 179, 192, 205, 218, 232, 245, 258, 271, 284, 298, 311),
    ),
    'critDMG_': (
        (42, 58, 74, 90, 105),
        (56, 72, 88, 104, 119, 135, 151, 167, 183),
        (70, 90, 110, 129, 149, 169, 189, 209, 228, 248, 268, 288, 308),
        (84, 108, 131, 155, 179, 203, 227, 250, 274, 298, 322, 345, 369, 393, 417, 441, 464),
        (93, 120, 146, 173, 199, 225, 252, 278, 305, 331, 357, 384, 410, 437, 463, 490, 516, 542, 569, 595, 622),
    ),
    'heal_': (
        (24, 33, 43, 52, 61),
        (32, 41, 51, 60, 69, 78, 87, 96, 105),
        (40, 52, 63, 75, 86, 98, 109, 120, 132, 143, 155, 166, 178),
        (48, 62, 76, 90, 103, 117, 131, 144, 158, 172, 186, 199, 213, 227, 240, 254, 268),
        (54, 69, 84, 100, 115, 130, 145, 161, 176, 191, 206, 221, 237, 252, 267, 282, 298, 313, 328, 343, 359),
    ),
}


def good_artifact(row: dict) -> dict | None:
    slot = row.get('slotKey')
    if slot not in SLOTS:
        return None
    index = SLOTS.index(slot)
    key = offline.artifact_label(row.get('setKey'))
    names = SETS.get(key)
    rarity = offline.artifact_number(row.get('rarity'),1,5)
    level = offline.artifact_number(row.get('level'),0,20)

    def stat(raw, main=False):
        if type(raw) is not dict:
            return None
        key = offline.artifact_label(raw.get('key'))
        if not key:
            return None
        value = raw.get('value')
        if main and value is None and rarity and level is not None:
            group = 'def_' if key=='physical_dmg_' else 'hp_' if key=='atk_' or key.endswith('_dmg_') else key
            if group in MAIN_VALUES:
                values = MAIN_VALUES[group][rarity-1]
                if level < len(values):
                    value = values[level] / 10 if key.endswith('_') else values[level]
        if key.endswith('_') and type(value) in (int,float,str) and not str(value).endswith('%'):
            value = str(value)+'%'
        return offline.artifact_stat(STAT_NAMES.get(key,key), value, raw.get('times',raw.get('rolls')))

    subs = row.get('substats')
    return dict(slot=offline.ARTIFACT_SLOTS[index],
                name=names[index+1] if names else offline.artifact_label(row.get('name')),
                set=names[0] if names else key, rarity=rarity, level=level,
                main=stat(dict(key=row.get('mainStatKey'), value=row.get('mainStatValue')), True),
                subs=[s for sub in subs if (s:=stat(sub))][:4] if type(subs) is list else [])


def require(ok: object) -> None:
    if not ok:
        raise ValueError('请核对 GOOD 角色、武器与突破等级，等级须为 1–90，天赋为 1–10。')


def number(n: int, low: int = 1, high: int = 90) -> int:
    require(type(n) is int and low <= n <= high)
    return n


CAPS = offline.LEVEL_CAPS


def check_stage(level: int, stage: int) -> int:
    require(offline.valid_ascension(level, stage))
    return stage


def parse(raw: bytes, workspace: offline.Workspace) -> dict:
    data = good.decode(raw)
    version = data.get('version', 1)  # Older GOOD files sometimes omit version.
    if type(version) is not int or version not in (1, 2, 3):
        raise ValueError('请选择 GOOD v1、v2 或 v3 文件。')
    gg = data.get('source') == 'yas-GOODScanner'
    capped = 0
    items = good.materials(data, workspace.materials) if 'materials' in data else {}
    chars, ascensions, reviewed = {}, {}, {}
    partial = data.get('source') == 'BGI Compass'
    for key in ('characters', 'weapons'):
        require(type(data.get(key, [])) is list)
    seen = set()
    for row in data.get('characters', []):
        require(type(row) is dict and type(row.get('key')) is str and row['key'] and
                row['key'] not in seen and type(row.get('talent')) is dict)
        seen.add(row['key'])
        name = KEYS['characters'].get(row['key'])
        level = row.get('level')
        if gg and version == 3 and type(level) is int and level in (95, 100):
            # GGScanner supports post-90 caps. The planner tops out at 90.
            level = 90
            capped += 1
        level = number(level)
        talents = [number(row['talent'].get(k), 1, 10) for k in ('auto', 'skill', 'burst')]
        if 'constellation' in row:
            number(row['constellation'], 0, 6)
        if 'ascension' in row:
            ascension = check_stage(level, row['ascension'])
            if name:
                ascensions[name] = ascension
        if name:
            require(name in workspace.chars and name not in chars)
            chars[name] = dict(level=level, talents=talents)
            if 'ascension' in row:
                chars[name]['ascension'] = ascension
            if partial:
                review = reviewed[name] = dict(name=name, level=level, talents=talents)
                if 'ascension' in row:
                    review['cap'] = CAPS[ascension]
                if 'constellation' in row:
                    review['constellation'] = row['constellation']
    equipped = set()
    for row in data.get('weapons', []):
        require(type(row) is dict and type(row.get('key')) is str and row['key'] and
                type(row.get('location', '')) is str)
        level = number(row.get('level'))
        if 'ascension' in row:
            ascension = check_stage(level, row['ascension'])
        if 'refinement' in row:
            number(row['refinement'], 1, 5)
        if 'lock' in row:
            require(type(row['lock']) is bool)
        name = KEYS['characters'].get(row.get('location'))
        weapon = KEYS['weapons'].get(row['key'])
        if name not in chars:
            continue
        require(name not in equipped)
        equipped.add(name)
        if weapon:
            require(weapon in workspace.weapons and workspace.weapons[weapon]['type'] == workspace.chars[name]['weapon'])
            chars[name]['weapon'] = dict(name=weapon, level=level)
            if 'ascension' in row:
                chars[name]['weapon']['ascension'] = ascension
            if partial:
                review = reviewed[name]
                review.update(weapon=weapon, weaponLevel=level)
                if 'ascension' in row:
                    review['weaponCap'] = CAPS[ascension]
                for field in ('refinement', 'lock'):
                    if field in row:
                        review[field] = row[field]
    artifact_partial = False
    artifacts = data.get('artifacts')
    if type(artifacts) is list:
        # Artifact-only exports may reference a previously synced character.
        # Never invent a character level or replace the rest of that roster.
        equipped = {}
        for row in artifacts:
            if type(row) is not dict or type(row.get('location')) is not str or not row['location']:
                continue
            name = KEYS['characters'].get(row['location'])
            if name not in chars and name not in workspace.data['accountChars']:
                continue
            piece = good_artifact(row)
            if piece:
                equipped.setdefault(name, {}).setdefault(piece['slot'], piece)
        if not partial and not gg and equipped:
            # A complete equipment snapshot also records unequipped characters.
            for name in chars:
                chars[name]['artifacts'] = []
        for name,slots in equipped.items():
            if name not in chars:
                chars[name] = workspace.data['accountChars'][name].copy()
                artifact_partial = True
            chars[name]['artifacts'] = [slots[k] for k in offline.ARTIFACT_SLOTS if k in slots]
    if not chars and not items:
        if gg:
            raise ValueError('未找到可匹配的角色。请在 GGScanner 勾选角色并重新扫描，材料请用自带背包扫描。')
        raise ValueError('未找到可匹配的角色或材料，请核对 GOOD 文件。')
    result = dict(items=items, accountChars=chars, ascensions=ascensions,
                  skipped=sum(KEYS['characters'].get(key) is None for key in seen), partial=partial or gg or artifact_partial, capped=capped)
    if partial:
        titles = {key:name for name,key in good.display_keys().items()}
        result['reviewRows'] = list(reviewed.values()) + [
            dict(name=titles[key], quantity=count)
            for key,count in data.get('materials', {}).items()
            if key in titles and good.mapping()[key] in items]
    return result
