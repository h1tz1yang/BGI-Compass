"""BGI Compass 的只读诊断与恢复预算。这里没有游戏、管道或任务执行接口。

safe_to_retry 仅授权 recovery_plan 中的单个动作，绝不授权重新提交任务。
调用方每次运行创建一个 RecoveryTracker，用稳定的步骤编号在动作前申请预算。
"""

import re
from collections.abc import Hashable, Iterable, Mapping
from datetime import date
from heapq import nlargest
from pathlib import Path
from threading import Lock


MAX_LOG_BYTES = 512 * 1024  # 所有日期合计，仅取尾部
_MAX_FILES = 7
_DAILY = re.compile(r"better-genshin-impact([0-9]{8})\.log")
# BetterGI-MCP-source e23473d, App.xaml.cs:76-96。T 是启动时间，非线程号。
_HEADER = re.compile(
    r"^\[(?P<time>(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{3})\]"
    r"[ \t]*\[(?P<level>[A-Z]{3})\][ \t]*"
    r"(?:\[(?P<instance>[A-Za-z]+:S[0-9]+:P[0-9]+:T[0-9]+)\][ \t]*)?"
    r"(?:\[(?:(?:Thread(?:Id)?|线程|T)[ :=#]*)?(?P<thread>[0-9]{1,6})\][ \t]*)?",
    re.MULTILINE | re.IGNORECASE | re.ASCII,
)

# 仅向外返回这些固定文案，不转发任意异常、堆栈、标识符或命令行。
_DETAILS = {
    "popup_blocked": ("弹窗遮挡游戏画面", "仅关闭已识别的遮挡弹窗，仍被遮挡请手动处理。"),
    "ui_offset": ("未定位到预期界面", "返回游戏主界面，确认小地图和操作按钮可见。"),
    "path_stuck": ("采集路线卡住或传送失败", "检查传送点和障碍，仍失败请跳过当前路线。"),
    "combat_timeout": ("战斗超时或角色被击败", "停止开战，复苏角色并切换备用战斗策略或队伍。"),
    "ocr_transient": ("画面文字识别失败", "检查画面与游戏语言，仅重新读取一次。"),
    "resin_uncertain": ("树脂消耗或领奖结果无法核实", "停止操作，人工核对四类树脂、掉落及任务记录，切勿再次领奖。"),
    "env_blocked": ("运行环境不可用", "检查 BetterGI 启动页和游戏窗口状态。"),
    "permission": ("访问被拒绝", "核对游戏和 BetterGI 的运行权限及目录访问权限。"),
    "window": ("游戏窗口不可用", "还原游戏窗口并切回游戏前台。"),
    "resolution": ("游戏分辨率不符合要求", "将游戏客户区设为 16∶9 且至少 1920×1080，重启 BetterGI。"),
    "pipe": ("BetterGI 控制口不可用", "打开对应的 BetterGI-MCP 增强版，核对控制口连接和任务状态。"),
    "busy": ("已有任务或实例正在运行", "在 BetterGI 中确认原任务结束后再进行操作。"),
    "capture": ("截图器未启动", "在 BetterGI 启动页启动截图器。"),
    "unknown": ("未识别的运行异常，原始内容已隐藏", "停止操作，在本机核对对应时刻的 BetterGI 日志和任务记录。"),
}
_RECOVERY = {
    "popup_blocked": ("dismiss_popup", 2),
    "ui_offset": ("return_home", 1),
    "path_stuck": ("retry_route", 1),
    "ocr_transient": ("reread_ocr", 1),
}
_ENV = {"permission", "window", "resolution", "pipe", "busy", "capture"}
# 先检查可能涉及扣费、战斗和环境的信号，再考虑任何可恢复操作。
_RULES = (
    ("resin_uncertain", r"RESIN_(?:UNCERTAIN|REGEN_POSSIBLE|MISMATCH|DELTA_MISMATCH)|SPEND_MISMATCH|OCR_AFTER|REPORT_INVALID|"
     r"自然恢复|(?:树脂|原粹|体力).{0,30}(?:差额|差值|差不符|不符|不一致|异常变化|变化异常|波动|未能核实|无法核实|核验失败|消耗不明|无法确认|不确定|未知)|"
     r"未确认原粹树脂消耗档位|未识别到原粹树脂消耗|未找到可用的树脂|奖励结果页|奖励识别|领奖后|领取后|"
     r"已(?:经)?(?:点击领取|领取|领奖|消耗树脂)|可能.{0,5}(?:领奖|领取|扣费)|执行后树脂识别失败|"
     r"正在(?:领奖|领取奖励)|进入(?:领奖|奖励)界面|领奖(?:中|结果未知|状态不明)|领取奖励后"),
    ("combat_timeout", r"COMBAT_TIMEOUT|FIGHT_TIMEOUT|(?:战斗|挑战).{0,8}(?:超时|失败)|阵亡|角色被击败|全队倒下|团灭|复苏未生效"),
    ("permission", r"PIPE_REJECTED|ACCESS_DENIED|PERMISSION_DENIED|\bdenied\b|拒绝访问|访问被拒绝|权限不足|没有权限|管理员权限"),
    ("window", r"WINDOW_MINIMIZED|GAME_(?:UNAVAILABLE|DISCONNECTED|NOT_CONNECTED|NOT_RUNNING|NOT_FOUND)|FOCUS_LOST|\bcovered\b|"
     r"游戏.{0,6}(?:断开|断线|中断|掉线|未连接|未启动|已退出)|未连接游戏|窗口.{0,6}最小化|游戏窗口.{0,5}(?:不可用|丢失)|找不到游戏窗口"),
    ("resolution", r"RESOLUTION_(?:INVALID|MISMATCH|UNSUPPORTED)|分辨率.{0,12}(?:不是|小于|不符|不支持|过低|错误|不足|异常)|非\s*16[:∶]9"),
    ("busy", r"SCAN_BUSY|TASK_BUSY|JOB_BUSY|OTHER_INSTANCE|正在运行中的独立任务|任务(?:正|繁)?忙|已有任务|任务正在运行|请不要重复执行任务"),
    ("pipe", r"PIPE_(?:DISCONNECTED|TIMEOUT|PROTOCOL)|BUSY_PIPE|\b(?:unavailable|protocol|not_ready)\b|"
     r"(?:管道|控制口).{0,12}(?:断|超时|正忙|异常|失败|拒绝)|连不上 BetterGI"),
    ("capture", r"启动截图器|截图器未启动"),
    ("env_blocked", r"ENV_BLOCKED|弹窗调度超时"),
    ("popup_blocked", r"POPUP_BLOCKED|(?:弹窗|月卡|公告|活动页)(?:阻塞|覆盖|遮住|未消失)|(?:活动|公告|月卡|弹窗|弹出窗口).{0,12}(?:遮挡|挡住|拦截|阻挡|挡着|弹窗|弹出)|"
     r"(?:检测到|出现|关闭|被).{0,6}(?:弹窗|月卡|公告)|弹窗未关闭"),
    ("ui_offset", r"UI_OFFSET|(?:界面|画面|UI).{0,5}(?:偏移|错位)|(?:未|无法|没有|不在).{0,8}主界面|"
     r"未确认秘境入口菜单|单人挑战\s*按键未出现|开始挑战按钮未出现"),
    ("path_stuck", r"PATH_STUCK|TELEPORT_FAILED|路径点执行超时|执行超时，放弃此次追踪|放弃此路径|疑似卡死|"
     r"(?:路线|路径|寻路|地图追踪|采集|AutoPathing).{0,16}(?:卡死|卡住|超时|受阻)|精确接近超时|"
     r"传送(?:点|等待)?(?:失败|异常|超时)|单次传送超过|传送点未激活|目标传送点绝对坐标定位失败|识别大地图位置失败"),
    ("ocr_transient", r"OCR_(?:BEFORE|TRANSIENT|FAILED|TIMEOUT)|OCR.{0,15}(?:失败|异常|超时|未识|未读|未能|看不清|空)|"
     r"未能通过文本OCR|树脂识别(?:失败|异常)|执行前未能识别四类树脂"),
)
_PATTERNS = tuple((key, re.compile(pattern, re.I)) for key, pattern in _RULES)


def _signal(text, reasons=()):
    return next((key for key, pattern in _PATTERNS if key in reasons or pattern.search(text)), "unknown")


def _daily_files(folder):
    for path in folder.iterdir():
        match = _DAILY.fullmatch(path.name)
        if match and not path.is_symlink() and path.is_file():
            try:
                stamp = match[1]
                date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:]))
            except ValueError:
                continue
            yield stamp, path


def _events(data, stamp):
    """由新到旧。多行正文和异常栈直到下一个完整事件头为止。"""
    end = len(data)
    seen = set()
    for header in reversed(list(_HEADER.finditer(data))):
        body = data[header.end():end]
        end = header.start()
        level = header["level"].upper()
        if level not in ("WRN", "ERR", "FTL") and not (
            level == "INF" and "战斗超时结束" in body
        ):
            continue
        reason = _signal(body)
        # 同时刻不同实例或线程不能合并。仅去重完全相同的异常。
        key = (header["time"], header["instance"], header["thread"], level, body)
        if key in seen:
            continue
        seen.add(key)
        yield dict(date=stamp, time=header["time"], level=level, thread=header["thread"],
                   reason=reason, message=_DETAILS[reason][0])


def parse_recent_errors(log_dir: str | Path, limit: int = 20) -> list[dict]:
    """读取 log 目录，返回最新优先的脱敏事件。缺失、占用或截断时允许空结果。"""
    if limit <= 0:
        return []
    try:
        files = nlargest(_MAX_FILES, _daily_files(Path(log_dir)))
    except OSError:
        return []
    remaining = MAX_LOG_BYTES
    result = []
    for stamp, path in files:
        if remaining <= 0:
            break
        try:
            with path.open("rb") as stream:
                start = max(0, stream.seek(0, 2) - remaining)
                stream.seek(start)
                raw = stream.read(remaining)
        except OSError:
            continue
        remaining -= len(raw)
        if start:
            raw = raw.partition(b"\n")[2]  # 丢弃可能从 UTF-8 字符中间开始的首行
        for event in _events(raw.decode("utf-8-sig", errors="replace"), stamp):
            result.append(event)
            if len(result) >= limit:
                return result
    return result


def _mapping(value):
    return value if isinstance(value, Mapping) else {}


def _result(reason, allowed=True):
    kind = "env_blocked" if reason in _ENV else reason
    summary, action = _DETAILS[reason]
    operation, maximum = _RECOVERY.get(kind, (None, 0))
    if not allowed:
        maximum = 0
        if kind == "path_stuck":
            action = "未确认本次零树脂采集故障，请跳过当前路线。"
        elif kind == "ocr_transient":
            action = "无法确认是否进入领奖，请先人工核对树脂和掉落。"
    severity = "critical" if kind == "resin_uncertain" else "warning" if maximum else "error"
    return dict(kind=kind, severity=severity, summary=summary, user_action=action,
                safe_to_retry=bool(maximum), max_retries=maximum,
                recovery_plan=[operation] if maximum else [])


def _claim_risk(data):
    # 进入差额核验后，即便读数看似正确也不能重复执行。
    return (any(data.get(key) for key in (
                "uncertain", "resin_uncertain", "claim_started", "claimed", "may_have_claimed",
                "reward_claimed", "regen_possible", "mismatch", "claim_attempted"))
            or data.get("verified") is False or data.get("delta_ok") is False
            or data.get("after") is not None or data.get("delta") is not None
            or data.get("expected_delta") is not None)


def _zero_collection(kind, fields):
    collections = {"collection", "collect", "route", "pathing"}
    if kind not in collections:
        return False
    explicit = False
    for data in fields:
        if "kind" in data and str(data["kind"]).lower() not in collections:
            return False
        for key in ("resin", "approvedResin", "approved_resin"):
            if key in data:
                if data[key] != "none":
                    return False
                explicit = True
        for key in ("cost", "resin_cost", "resinCost", "expected_cost"):
            if key in data:
                if type(data[key]) is not int or data[key] != 0:
                    return False
                explicit = True
    return explicit


def _evidence(data):
    return (str(data.get(k, "")) for k in ("code", "error_code", "status", "message", "reason"))


def diagnose(error_code: str | None = None, message: str = '', log_entries: Iterable[Mapping | str] = (),
             step: Mapping | str | None = None, resin_state: Mapping | str | None = None) -> dict:
    """当前错误决定恢复动作，历史日志只能提示原因或阻止重跑。

    step 可传单次执行报告或 task。resin_state 可传阶段名，或包含 stage、
    dispatched、claim_started、uncertain、expected_delta、delta 的映射。
    OCR 需要明确的执行前证据。采集依照 host.js 的 collection / none 约定。
    """
    report, state = _mapping(step), _mapping(resin_state)
    task = _mapping(report.get("task")) or report
    kind = str(task.get("kind", step if isinstance(step, str) else "")).lower()
    fields = (report, task, state)
    stages = {str(x.get("stage", "")).lower() for x in fields}
    state_code = resin_state if isinstance(resin_state, str) else state.get("error_code", "")
    if isinstance(resin_state, str):
        stages.add(resin_state.lower())
    code = str(error_code or report.get("error_code") or report.get("code") or "").upper()
    if isinstance(step, str) and step.lower() in {"before", "dispatch", "evidence", "done", "claim", "after"}:
        stages.add(step.lower())
    signal = _signal("\n".join([code, str(message or ""), str(state_code),
                                *(v for x in fields for v in _evidence(x))]),
                     [x.get("reason") for x in fields])
    latest = blocker = None
    for item in log_entries or ():
        entry = _mapping(item)
        reason = (_signal("\n".join(_evidence(entry)), [entry.get("reason")])
                  if entry else _signal(str(item)))
        if reason == "resin_uncertain" or _claim_risk(entry):
            return _result("resin_uncertain")
        if latest is None:
            latest = reason
        if blocker is None and reason in _ENV | {"combat_timeout", "env_blocked"}:
            blocker = reason

    collection = _zero_collection(kind, fields) and not stages.intersection(
        {"original", "condensed", "fragile", "transient"})
    uncertain = (
        signal == "resin_uncertain"
        or stages & {"evidence", "done", "claim", "claiming", "claimed", "after", "after_claim",
                     "uncertain", "mismatch", "regen_possible", "unknown", "post_claim", "after_reward"}
        or any(_claim_risk(x) for x in fields)
    )
    dispatched = "dispatch" in stages or any(x.get("dispatched") for x in fields)
    if uncertain or (dispatched and not collection):
        return _result("resin_uncertain")
    blocked_codes = {"RESIN_LOW", "PARAM_MISMATCH", "APPROVAL_INVALID", "REQUEST_INVALID", "PLAN_MISMATCH"}
    if code in blocked_codes or any(str(x.get(k, "")).upper() in blocked_codes
                                    for x in fields for k in ("code", "error_code")):
        return _result("unknown")
    if signal == "unknown" and not (code or message):
        reason = blocker or latest or "unknown"
        return _result(reason, reason not in _RECOVERY)
    if signal in _RECOVERY and blocker:
        return _result(blocker)
    if signal == "path_stuck":
        return _result(signal, collection)
    if signal == "ocr_transient":
        before = (code == "OCR_BEFORE" or stages & {"before", "pre_claim", "before_claim", "pre_dispatch"}
                  or any(x.get("dispatched") is False or x.get("claim_started") is False for x in fields)
                  or re.search(r"执行前|尚未领奖|未进入领奖|领奖前", str(message)))
        return _result(signal, bool(before) and not dispatched)
    return _result(signal)


class RecoveryTracker:
    """一次运行内按稳定步骤 ID 共用预算。只允许收紧上限，熔断后不能重置。"""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counts = {}
        self._limits = {}

    def should_abort(self, step_id: Hashable) -> bool:
        """预算是否已耗尽。最后一次获准的动作之后禁止再申请。"""
        with self._lock:
            return self._counts.get(step_id, 0) >= self._limits.get(step_id, 2)

    def try_recover(self, step_id: Hashable, diagnosis: Mapping) -> dict:
        """原子预占一次动作。返回 should_abort=True 时调用方必须立即停止。"""
        diagnosis = _mapping(diagnosis)
        kind = diagnosis.get("kind")
        operation, ceiling = _RECOVERY.get(kind, (None, 0)) if isinstance(kind, str) else (None, 0)
        requested = diagnosis.get("max_retries")
        if (diagnosis.get("severity") != "warning" or diagnosis.get("safe_to_retry") is not True
                or type(requested) is not int
                or requested < 1 or diagnosis.get("recovery_plan") != [operation]):
            ceiling = 0
        else:
            ceiling = min(ceiling, requested)
        with self._lock:
            limit = self._limits[step_id] = min(self._limits.get(step_id, ceiling), ceiling)
            count = self._counts.get(step_id, 0)
            if count >= limit:
                return dict(should_abort=True, retries=count, recovery_plan=[])
            self._counts[step_id] = count + 1
            return dict(should_abort=False, retries=count + 1, recovery_plan=[operation])
