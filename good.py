"""Exact GOOD key -> public Material ID -> planner label. No similarity matching."""
import json
import os
from pathlib import Path
import stat
from functools import lru_cache

from build import ROOT, load
from offline import unique_keys

MAX_BYTES = 2 * 1024 * 1024

# Each block starts at an explicit CHS Material.json ID. '-' leaves an ID unmapped.
DIRECT = {
    202: 'Mora',
    104001: 'WanderersAdvice AdventurersExperience HerosWit',
    104013: 'MysticEnhancementOre',
    104319: 'CrownOfInsight',
    100021: 'Wolfhook Valberry Cecilia WindwheelAster PhilanemoMushroom - JueyunChili NoctilucousJade SilkFlower GlazeLily Qingxin - Starconch Violetgrass',
    100055: 'SmallLampGrass CallaLily DandelionSeed CorLapis',
    101201: 'Onikabuto SakuraBloom CrystalMarrow Dendrobium NakuWeed SeaGanoderma SangoPearl AmakumoFruit FluorescentFungus',
    101213: 'RukkhashavaMushrooms Padisarah NilotpalaLotus - KalpalataLotus',
    101220: 'HennaBerry - SandGreasePupa MourningFlower Trishiraite Scarab',
    101232: 'BerylConch RomaritimeFlower - LumidouceBell RainbowRose Lumitoile LakelightLily SubdetectionUnit SpringOfTheFirstDewdrop ClearwaterJade',
    101247: 'SprayfeatherGill BrilliantChrysanthemum QuenepaBerry SaurianClawSucculent',
    101252: 'GlowingHornshroom WitheringPurpurbloom SkysplitGembloom Dracolite',
    101257: 'PortableBearing',
    101261: 'FrostlampFlower',
    101263: 'MoonfallSilver',
    101268: 'WinterIcelea PineAmber',
    113001: 'HurricaneSeed LightningPrism DvalinsPlume DvalinsClaw DvalinsSigh TailOfBoreas RingOfBoreas SpiritLocketOfBoreas BasaltPillar HoarfrostCore EverflameSeed CleansingHeart',
    113013: 'TuskOfMonocerosCaeli ShardOfAFoulLegacy ShadowOfTheWarrior JuvenileJade DragonLordsCrown BloodjadeBranch GildedScale CrystallineBloom',
    113022: 'MarionetteCore PerpetualHeart SmolderingPearl MoltenMoment HellfireButterfly AshenHeart DewOfRepudiation StormBeads RiftbornRegalia DragonheirsFalseFin',
    113032: 'MudraOfTheMaleficGeneral TearsOfTheCalamitousGod TheMeaningOfAeons RunicFang MajesticHookedBeak ThunderclapFruitcore PerpetualCaliber LightGuidingTetrahedron QuelledCreeper',
    113041: 'PuppetStrings MirrorOfMushin DakasBell PseudoStamens EvergloomRing WorldspanFern PrimordialGreenbloom Everamber',
    113049: 'ArtificedSpareClockworkComponentCoppelia ArtificedSpareClockworkComponentCoppelius EmperorsResolution TourbillonDevice FontemerUnihorn LightlessSilkString LightlessEyeOfTheMaelstrom LightlessMass',
    113057: 'WaterThatFailedToTranscend CloudseamScale FragmentOfAGoldenMelody FadingCandle SilkenFeather DenialAndJudgment',
    113064: 'MarkOfTheBindingBlessing OverripeFlamegranate GoldInscribedSecretSourceCore EnsnaringGaze ErodedHorn ErodedSunfire ErodedScaleFeather TalismanOfTheEnigmaticLand SparklessStatueCore',
    113073: 'AscendedSampleKnight AscendedSampleRook AscendedSampleQueen SecretSourceAirflowAccumulator PrecisionKuuvahkiStampingDie',
    113078: 'LightbearingScaleFeather RadiantAntler CyclicMilitaryKuuvahkiCore',
    113086: 'PlumeOfTheFallenWatcher',
}
LEGACY_KEYS = dict(LunarShine='MoonfallSilver', SecretSourceTrueCore='HeartOfTheSecretSource',
                   HeartOfTheGoldenFog='IllusoryLeafcoil', RefinedDriveShaft='PrecisionDriveShaft',
                   FrostnightGlory='FrostnightsGlory', ErodedHorns='ErodedHorn', ErodedScale='ErodedScaleFeather')
# The planner counts enemy drops in highest-tier units. Never substitute lower grades.
ENEMY = """
SlimeConcentrate OminousMask ForbiddenCurseScroll WeatheredArrowhead BlackCrystalHorn DeathlyStatuette
LeyLineSprout ChaosCore MistGrassWick InspectorsSacrificialKnife LieutenantsInsignia
GoldenRavenInsignia EnergyNectar FossilizedBoneShard FamedHandguard ChaosOculus PolarizingPrism
SpectralNucleus ConcealedTalon CrystallineCystDust RobustFungalNucleus RichRedBrocade
ChaosBolt RadiantPrism MarkedShell WanderersBloomingFlower XenochromaticCrystal
ArtificedDynamicGear NewbornTaintedHydroPhantasm AlienLifeCore OperativesConstancy
ChasmlightFin StillSmolderingHilt TyrantsFang SaurianCrownedWarriorsGoldenWhistle
SigilOfAStridingWill IgnitedSeeingEye HeartOfTheSecretSource IllusoryLeafcoil
BlazingPrismshell PrecisionDriveShaft FrostEtchedWarrant FrostnightsGlory
RadiantExoskeleton MistshroudHelmet HookedBeakOfTheDeepShadow JeweledFlamingHilt UnblemishedLunarIron
""".split()
BOOKS = """
Freedom Resistance Ballad Prosperity Diligence Gold Transience Elegance Light
Admonition Ingenuity Praxis Equity Justice Order Contention Kindling Conflict
Moonlight Elysium Vagrancy
""".split()
WEAPONS = """
TileOfDecarabiansTower DebrisOfDecarabiansCity FragmentOfDecarabiansEpic ScatteredPieceOfDecarabiansDream
BorealWolfsMilkTooth BorealWolfsCrackedTooth BorealWolfsBrokenFang BorealWolfsNostalgia
FettersOfTheDandelionGladiator ChainsOfTheDandelionGladiator ShacklesOfTheDandelionGladiator DreamOfTheDandelionGladiator
LuminousSandsFromGuyun LustrousStoneFromGuyun RelicFromGuyun DivineBodyFromGuyun
MistVeiledLeadElixir MistVeiledMercuryElixir MistVeiledGoldElixir MistVeiledPrimoElixir
GrainOfAerosiderite PieceOfAerosiderite BitOfAerosiderite ChunkOfAerosiderite
CoralBranchOfADistantSea JeweledBranchOfADistantSea JadeBranchOfADistantSea GoldenBranchOfADistantSea
NarukamisWisdom NarukamisJoy NarukamisAffection NarukamisValor
MaskOfTheWickedLieutenant MaskOfTheTigersBite MaskOfTheOneHorned MaskOfTheKijin
CopperTalismanOfTheForestDew IronTalismanOfTheForestDew SilverTalismanOfTheForestDew GoldenTalismanOfTheForestDew
OasisGardensReminiscence OasisGardensKindness OasisGardensMourning OasisGardensTruth
EchoOfScorchingMight RemnantGlowOfScorchingMight DreamOfScorchingMight OldenDaysOfScorchingMight
FragmentOfAnAncientChord ChapterOfAnAncientChord MovementOfAnAncientChord EchoOfAnAncientChord
DrossOfPureSacredDewdrop SublimationOfPureSacredDewdrop SpringOfPureSacredDewdrop EssenceOfPureSacredDewdrop
BrokenGobletOfThePristineSea WineGobletOfThePristineSea SilverGobletOfThePristineSea GoldenGobletOfThePristineSea
BlazingSacrificialHeartsTerror BlazingSacrificialHeartsHesitance BlazingSacrificialHeartsResolve BlazingSacrificialHeartsSplendor
DeliriousDecadenceOfTheSacredLord DeliriousDesolationOfTheSacredLord DeliriousDemeanorOfTheSacredLord DeliriousDivinityOfTheSacredLord
NightWindsMysticConsideration NightWindsMysticPremonition NightWindsMysticAugury NightWindsMysticRevelation
ArtfulDeviceFragment ArtfulDeviceReplica ArtfulDeviceInheritance ArtfulDeviceWish
EmberOfLongNightFlint AfterglowOfLongNightFlint FlareOfLongNightFlint BlazeOfLongNightFlint
SunderedGloryOfTheFarNorthScions UnyieldingDelusionOfTheFarNorthScions OblationOfTheFarNorthScions AureateRadianceOfTheFarNorthScions
""".split()


@lru_cache(maxsize=1)
def _tables():
    from game_data import overlay
    chs = {m['Id']: m['Name'] for m in load(ROOT/'Pro/data/hutao_cache/CHS/Material.json')}
    result, names = {}, {}
    for first, block in DIRECT.items():
        for ident, key in enumerate(block.split(), first):
            if key != '-':
                result[key] = chs[ident]
    for i, key in enumerate(ENEMY):
        result[key] = chs[112004 + 3*i]
    gems = ('AgnidusAgate','VarunadaLazurite','NagadusEmerald','VajradaAmethyst',
            'VayudaTurquoise','ShivadaJade','PrithivaTopaz')
    for i, gem in enumerate(gems):
        for j, suffix in enumerate(('Sliver','Fragment','Chunk','Gemstone')):
            result[gem+suffix] = chs[104111+10*i+j]
    ranks = ('绿色','蓝色','紫色','金色')
    for i, family in enumerate(BOOKS):
        first = 104301 + 3*i + (i >= 6)  # skip Crown of Insight
        for tier, prefix in enumerate(('TeachingsOf','GuideTo','PhilosophiesOf')):
            name = chs[first+tier].split('」')[0].removeprefix('「')
            names[chs[first+tier]] = prefix+family
            result[prefix+family] = name+'·'+ranks[tier]
    for i, key in enumerate(WEAPONS):
        names[chs[114001+i]] = key
        result[key] = chs[114001+i][:4]+'·'+ranks[i%4]
    result.update(overlay().get('good', {}).get('materials', {}))
    for row in overlay().get('materials', {}).values():
        if row.get('good') in result:
            names[row['name']] = row['good']
    grade_suffixes = tuple('·'+rank for rank in ranks)
    for key, name in result.items():
        if not name.endswith(grade_suffixes):
            names[name] = key
    return result, names, frozenset(filter(None, chs.values()))


def mapping():
    return _tables()[0]


def display_keys():
    """In-game titles, including exact grades, to GOOD keys."""
    return _tables()[1]


def material_titles():
    """Include unsupported grades so the scanner can rule out false positives."""
    return _tables()[2]


def decode(raw):
    if len(raw) > MAX_BYTES:
        raise ValueError('背包文件不能超过 2 MiB。')
    def reject(_):
        raise ValueError('背包 JSON 含无效数值。')
    data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=unique_keys, parse_constant=reject)
    if type(data) is not dict or data.get('format') != 'GOOD':
        raise ValueError('请选择 GOOD 格式的 JSON。')
    return data


def _ordinary(path):
    meta = path.lstat()
    if stat.S_ISLNK(meta.st_mode) or getattr(meta, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('跳过重定向路径')
    return meta


def _candidates(folder, descend=True):
    try:
        if not stat.S_ISDIR(_ordinary(folder).st_mode):
            return
        for path in folder.iterdir():
            name = path.name.casefold()
            if (name.startswith('.') or name in {'state', 'reports', 'output', 'dist', '_portable_cache',
                                                 '_preview', 'pro', 'bettergi', 'bettergi-mcp'}
                    or any(part in name for part in ('secret', 'cookie', 'token', 'mhy_', 'api_key', 'apikey', 'credential'))):
                continue
            try:
                meta = _ordinary(path)
                if descend and stat.S_ISDIR(meta.st_mode):
                    yield from _candidates(path, False)
                elif (path.suffix.casefold() == '.json' and stat.S_ISREG(meta.st_mode)
                      and meta.st_nlink == 1 and 0 < meta.st_size <= MAX_BYTES):
                    yield meta.st_mtime_ns, path, meta
            except (OSError, ValueError):
                continue
    except (OSError, ValueError):
        return


def latest(home=None):
    """Return the newest validated snapshot. Never accept a path from the web UI."""
    home = Path.home() if home is None else Path(home)
    entries = (item for name in ('Downloads', 'Desktop', 'Documents')
               for item in _candidates(home / name))
    for stamp, path, meta in sorted(entries, key=lambda row: (row[0], row[1]), reverse=True):
        try:
            if path.resolve(strict=True) != path:
                continue
            with path.open('rb') as stream:
                opened = os.fstat(stream.fileno())
                if not os.path.samestat(meta, opened) or opened.st_nlink != 1 or opened.st_size != meta.st_size:
                    continue
                raw = stream.read(MAX_BYTES + 1)
                if len(raw) != meta.st_size or os.fstat(stream.fileno()).st_mtime_ns != stamp:
                    continue
            decode(raw)
            return stamp, raw
        except (OSError, ValueError, RecursionError, RuntimeError):
            continue
    return None


def materials(data, allowed):
    if type(data.get('materials')) is not dict:
        raise ValueError('GOOD 材料格式无效。')
    items = {}
    for key, quantity in data['materials'].items():
        if type(quantity) is not int or not 0 <= quantity <= 2**53-1:
            raise ValueError('材料数量应为非负安全整数。')
        key = key[:1].upper()+key[1:]
        name = mapping().get(LEGACY_KEYS.get(key,key))
        if name in allowed:
            if name in items:
                raise ValueError('同一材料出现多次，请检查背包。')
            items[name] = quantity
    return items


def parse(raw, allowed):
    items = materials(decode(raw), allowed)
    if not items:
        raise ValueError('未找到可匹配的材料，请核对背包与计划。')
    return items
