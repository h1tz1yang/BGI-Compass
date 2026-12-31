"""仅使用合成日志和临时目录，绝不连接 BetterGI。"""

import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from src.healer import MAX_LOG_BYTES, RecoveryTracker, diagnose, parse_recent_errors


def event(body, level="ERR", time="12:34:56.789", thread=""):
    return (f"[{time}] [{level}] [Primary:S1:P123:T1798371729000] {thread}"
            f"BetterGenshinImpact.GameTask.AutoPathing.PathExecutor\r\n{body}\r\n\r\n")


class LogTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def write(self, text, stamp="20261227"):
        path = self.folder / f"better-genshin-impact{stamp}.log"
        path.write_bytes(text.encode("utf-8-sig"))
        return path

    def test_daily_format_and_limit(self):
        self.assertEqual(parse_recent_errors(self.folder / "missing"), [])
        self.write(event("传送异常"), "20261226")
        self.write(event("战斗超时结束", "INF") + event("忽略", "DBG") +
                   event("忽略", "INF") + event("游戏窗口分辨率不是 16:9", "WRN"))
        self.write(event("伪造的错误"), "20261301")
        self.write(event("伪造的错误"), "20261227_backup")
        items = parse_recent_errors(self.folder)
        self.assertEqual([r["reason"] for r in items], ["resolution", "combat_timeout", "path_stuck"])
        self.assertEqual(items[-1]["date"], "20261226")
        self.assertIsNone(items[0]["thread"])  # T 为启动时间
        self.assertEqual(parse_recent_errors(self.folder, 1), items[:1])
        self.assertEqual(parse_recent_errors(self.folder, 0), [])
        self.assertEqual(diagnose(log_entries=items)["kind"], "env_blocked")

    def test_threads_multiline_and_duplicates(self):
        body = "任务失败\r\nSystem.Exception: 疑似卡死，尝试脱离...\r\n  at Example.Run()"
        one, two = event(body, thread="[Thread:7] "), event(body, thread="[8] ")
        self.write(one + two + one)
        items = parse_recent_errors(self.folder)
        self.assertEqual([r["thread"] for r in items], ["7", "8"])
        self.assertTrue(all(r["reason"] == "path_stuck" for r in items))
        self.assertEqual(items[0]["time"], "12:34:56.789")

    def test_hard_read_budget_and_partial_utf8(self):
        path = self.write("")
        self.write(event("树脂差额不符"), "20261226")
        data = (event("战斗超时") + "界" * MAX_LOG_BYTES + "\n" + event("传送等待超时，换台电脑吧")).encode()
        reads = []

        class CountingStream(io.BytesIO):
            def read(self, size=-1):
                reads.append(size)
                return super().read(size)

        with patch.object(Path, "open", return_value=CountingStream(data)) as opened:
            items = parse_recent_errors(path.parent)
        opened.assert_called_once_with("rb")
        self.assertEqual(reads, [MAX_LOG_BYTES])
        self.assertEqual([r["reason"] for r in items], ["path_stuck"])

    def test_redaction_by_construction(self):
        secret = ('Cookie: ltuid=123456789; ltoken=privateCookie; account_id=998877665\n'
                  'Authorization: Bearer secretToken\n{"apiKey":"neverShow", "uid":987654321}\n'
                  'X-API-Key: sk-Confidential\n用户 UID：100000001 隐私内容\n'
                  'https://example.invalid/?authkey=opaqueValue\nC:\\Users\\PrivateName\\secret')
        self.write(event(secret, "FTL") + event("公告遮挡\n" + secret))
        records = parse_recent_errors(self.folder)
        self.assertEqual([r["reason"] for r in records], ["popup_blocked", "unknown"])
        data = json.dumps([records, diagnose(message=secret), diagnose(log_entries=records)], ensure_ascii=False)
        for token in ["Cookie", "123456789", "998877665", "secretToken", "neverShow", "987654321",
                      "Confidential", "100000001", "隐私内容", "opaqueValue", "PrivateName"]:
            self.assertNotIn(token, data)

    def test_binary_and_long_lines_never_reach_a_card(self):
        path = self.write("")
        secret = (r"\\server\PrivateUser\Desktop C:\Users\PrivateUser\game /home/PrivateUser/ "
                  "UID=1234567890 api_key=HiddenApi Cookie: HiddenCookie Token=HiddenToken ")
        path.write_bytes(event(secret + "x"*360000 + "\n路径卡住\n树脂消耗无法确认").encode()
                         .replace(b"HiddenApi", b"HiddenApi\xff\xf0") + event("检测到弹窗").encode())
        events = parse_recent_errors(self.folder)
        self.assertEqual([e["reason"] for e in events], ["popup_blocked", "resin_uncertain"])
        diagnosis = diagnose("PATH_STUCK", secret, events, {"kind":"collection", "resin":"none"})
        self.assertEqual(diagnosis["kind"], "resin_uncertain")
        for token in ("PrivateUser", "1234567890", "Hidden", "Cookie", "UID", "Token", "api_key", "\ufffd"):
            self.assertNotIn(token, json.dumps([events, diagnosis], ensure_ascii=False))

    def test_combined_read_limit_across_days(self):
        self.write(event("权限不足"), "20261225")
        self.write("x" * MAX_LOG_BYTES + "\n" + event("游戏断开"), "20261226")
        self.write(event("战斗超时"))
        self.assertEqual([e["reason"] for e in parse_recent_errors(self.folder)],
                         ["combat_timeout", "window"])


class DiagnosisTests(unittest.TestCase):
    def assert_policy(self, result, kind, maximum=0, operation=None):
        self.assertEqual(set(result), {"kind", "severity", "summary", "user_action",
                                       "safe_to_retry", "max_retries", "recovery_plan"})
        self.assertEqual(result["kind"], kind)
        self.assertEqual(result["max_retries"], maximum)
        self.assertIs(result["safe_to_retry"], bool(maximum))
        self.assertEqual(result["recovery_plan"], [operation] if operation else [])
        self.assertTrue(result["user_action"] and result["summary"] and result["severity"])

    def test_game_messages(self):
        for text in ["活动弹窗遮挡", "公告挡住按钮", "月卡挡着", "检测到弹窗"]:
            with self.subTest(text=text):
                self.assert_policy(diagnose(message=text), "popup_blocked", 2, "dismiss_popup")
        for text in ["界面偏移", "传送后未确认回到主界面，停止接近秘境入口", "未确认秘境入口菜单，停止培养任务"]:
            self.assert_policy(diagnose(message=text), "ui_offset", 1, "return_home")
        for text in ["战斗超时结束", "角色阵亡", "检测到复苏界面，存在角色被击败，前往七天神像复活"]:
            self.assert_policy(diagnose(message=text), "combat_timeout")
        for text in ["发生异常", "未设置秘境奖励序号", "树脂不足", "活动任务已结束", "战斗结束"]:
            self.assert_policy(diagnose(message=text), "unknown")

    def test_only_zero_cost_collection_can_retry(self):
        for text in ["路径点执行超时，放弃整条路径", "传送异常", "此路线出现3次卡死，重试一次路线或放弃此路线！",
                     "传送等待超时，换台电脑吧", "疑似卡死，尝试脱离..."]:
            with self.subTest(text=text):
                step = dict(task={"kind": "collection"}, resin="none", dispatched=True, stage="dispatch")
                self.assert_policy(diagnose(message=text, step=step), "path_stuck", 1, "retry_route")
                for other in [None, {"kind": "domain"}, {"kind": "collection", "resin": "condensed"},
                              {"kind": "collection", "resin_cost": 20},
                              {"kind": "collection", "approvedResin": "original"}]:
                    self.assert_policy(diagnose(message=text, step=other), "path_stuck")

    def test_ocr_must_be_before_claim(self):
        self.assert_policy(diagnose("OCR_BEFORE"), "ocr_transient", 1, "reread_ocr")
        self.assert_policy(diagnose(message="OCR 未识清", step={"stage": "before"}),
                           "ocr_transient", 1, "reread_ocr")
        self.assert_policy(diagnose(message="OCR 识别失败"), "ocr_transient")
        self.assert_policy(diagnose("OCR_BEFORE", "奖励识别失败"), "resin_uncertain")
        self.assert_policy(diagnose(message="未找到可用的树脂，可能是树脂不足 或者 OCR 识别失败。"),
                           "resin_uncertain")

    def test_uncertain_overrides_all_remedies(self):
        for code in ["SPEND_MISMATCH", "RESIN_REGEN_POSSIBLE", "OCR_AFTER", "REPORT_INVALID", "RESIN_UNCERTAIN"]:
            self.assert_policy(diagnose(code, "弹窗遮挡"), "resin_uncertain")
        for text in ["原粹差额未能核实", "其他树脂变化与授权不符", "可能已领奖", "树脂自然恢复波动", "领奖后 OCR 失败"]:
            self.assert_policy(diagnose("OCR_BEFORE", text), "resin_uncertain")
        for state in [{"claimed": True}, {"expected_delta": 40, "delta": 39}, {"uncertain": True},
                      {"stage": "evidence"}, {"dispatched": True}, {"claim_started": True}, "after_claim"]:
            with self.subTest(state=state):
                self.assert_policy(diagnose("OCR_BEFORE", resin_state=state), "resin_uncertain")
        self.assert_policy(diagnose("POPUP_BLOCKED", log_entries=[{"message": "执行后树脂识别失败"}]),
                           "resin_uncertain")

    def test_conflicting_information_fails_closed(self):
        for state in [{"before": 160, "after": 141, "expected_cost": 20}, {"delta": {"original": -1}},
                      {"claim_attempted": True}, {"delta_ok": False}, "RESIN_REGEN_POSSIBLE"]:
            self.assert_policy(diagnose("POPUP_BLOCKED", resin_state=state), "resin_uncertain")
        self.assert_policy(diagnose("OCR_BEFORE", log_entries=["角色阵亡"]), "combat_timeout")
        self.assert_policy(diagnose("UI_OFFSET", log_entries=["窗口最小化"]), "env_blocked")
        self.assert_policy(diagnose("JOB_FAILED", log_entries=["月卡遮挡"]), "unknown")
        self.assert_policy(diagnose("RESIN_LOW", message="弹窗遮挡"), "unknown")
        self.assert_policy(diagnose("PATH_STUCK", step={"kind": "route"}), "path_stuck")
        self.assert_policy(diagnose("PATH_STUCK", step={"kind": "route", "resin_cost": 0}),
                           "path_stuck", 1, "retry_route")

    def test_env_specific_action(self):
        for code, text, hint in [
            ("PIPE_DISCONNECTED", "", "控制口"), ("WINDOW_MINIMIZED", "", "还原"),
            ("RESOLUTION_INVALID", "", "1920"), ("TASK_BUSY", "", "任务结束"),
            ("denied", "", "权限"), ("", "当前存在正在运行中的独立任务，请不要重复执行任务！", "任务结束"),
            ("", "游戏窗口分辨率小于 1920x1080 ！无法使用地图追踪功能！", "1920"),
            ("", "请先在启动页，启动截图器再使用本功能", "截图器"),
        ]:
            result = diagnose(code, text, log_entries=[{"message": "活动弹窗"}])
            self.assert_policy(result, "env_blocked")
            self.assertIn(hint, result["user_action"])

    def test_scan_and_task_contention_never_authorize_recovery(self):
        for code in ("SCAN_BUSY", "TASK_BUSY"):
            result = diagnose(code, "private_credential 路线卡住", step={"kind":"collection","resin":"none"})
            self.assert_policy(result, "env_blocked")
            self.assertNotIn("private_credential", str(result))
            self.assertTrue(RecoveryTracker().try_recover(1, result)["should_abort"])

    def test_severe_evidence_across_sources_and_conflicting_fields(self):
        route = dict(kind="collection", resin="none")
        for kwargs in [dict(step=dict(route, code="OCR_AFTER")), dict(step=dict(route, resin_uncertain=True)),
                       dict(step=dict(route, status="resin_uncertain")),
                       dict(resin_state={"code":"SPEND_MISMATCH"}),
                       dict(log_entries=[{"reason":"permission", "message":"领奖后识别失败"}]),
                       dict(log_entries=["传送异常", {"reason":"resin_uncertain"}])]:
            self.assert_policy(diagnose("PATH_STUCK", "游戏断开，弹窗遮挡", **kwargs), "resin_uncertain")
        for text in ["GAME_DISCONNECTED", "游戏已断线", "未连接游戏", "权限不足", "分辨率不符"]:
            self.assert_policy(diagnose("PATH_STUCK", text, step=route), "env_blocked")
            self.assert_policy(diagnose("PATH_STUCK", step=route, log_entries=["疑似卡死",text]), "env_blocked")
        for extra in [{}, {"cost":False}, {"cost":0.0}, {"resin":"none","expected_cost":20},
                      {"resin_cost":0,"resinCost":False}, {"approvedResin":"original","cost":0}]:
            self.assert_policy(diagnose("PATH_STUCK", step=dict(kind="collection", **extra)), "path_stuck")
        self.assert_policy(diagnose(step=route, log_entries=["传送异常"]), "path_stuck")

    def test_old_log_cannot_trigger_recovery(self):
        self.assert_policy(diagnose("RESIN_LOW", log_entries=["活动弹窗遮挡"]), "unknown")
        self.assert_policy(diagnose(log_entries=["不明异常", "活动弹窗遮挡"]), "unknown")


class RecoveryTests(unittest.TestCase):
    def test_single_route_reservation_and_per_step_fuse(self):
        tracker = RecoveryTracker()
        route = diagnose("PATH_STUCK", step=dict(kind="collection", cost=0))
        with ThreadPoolExecutor(max_workers=16) as pool:
            outcomes = list(pool.map(lambda i: tracker.try_recover(i%4, route), range(200)))
        for i in range(4):
            self.assertEqual(sum(not r["should_abort"] for r in outcomes[i::4]), 1)
            self.assertTrue(tracker.should_abort(i))
        for code in ("RESIN_UNCERTAIN", "ACCESS_DENIED", "GAME_DISCONNECTED", "RESOLUTION_INVALID"):
            self.assertTrue(tracker.try_recover(code, diagnose(code))["should_abort"])
            self.assertTrue(tracker.try_recover(code, route)["should_abort"])
        for invalid in [None, {"kind":[]}, dict(route, severity="critical"), dict(route, max_retries=True)]:
            self.assertTrue(RecoveryTracker().try_recover(1, invalid)["should_abort"])

    def test_shared_budget_and_sticky_abort(self):
        tracker = RecoveryTracker()
        popup = diagnose("POPUP_BLOCKED")
        self.assertFalse(tracker.should_abort("a"))
        for count in (1, 2):
            self.assertEqual(tracker.try_recover("a", popup),
                             dict(should_abort=False, retries=count, recovery_plan=["dismiss_popup"]))
        self.assertTrue(tracker.should_abort("a"))
        self.assertTrue(tracker.try_recover("a", popup)["should_abort"])
        self.assertFalse(tracker.try_recover("b", diagnose("UI_OFFSET"))["should_abort"])
        self.assertTrue(tracker.try_recover("b", popup)["should_abort"])
        self.assertTrue(tracker.try_recover("c", diagnose("SPEND_MISMATCH"))["should_abort"])
        self.assertTrue(tracker.try_recover("c", popup)["should_abort"])

    def test_cannot_inflate_or_replace_actions(self):
        tracker = RecoveryTracker()
        for item in [dict(diagnose("OCR_AFTER"), safe_to_retry=True, max_retries=1, recovery_plan=["retry_route"]),
                     dict(diagnose("UI_OFFSET"), recovery_plan=["dispatch"])]:
            self.assertTrue(tracker.try_recover(item["kind"], item)["should_abort"])
        popup = dict(diagnose("POPUP_BLOCKED"), max_retries=99)
        with ThreadPoolExecutor(max_workers=5) as pool:
            outcomes = list(pool.map(lambda _: tracker.try_recover(1, popup), range(50)))
        self.assertEqual(sum(not x["should_abort"] for x in outcomes), 2)


if __name__ == "__main__":
    unittest.main()
