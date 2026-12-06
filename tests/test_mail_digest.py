"""周报 / 月报：区间口径、内嵌曲线图、提醒模块。

守四件事（都是踩过才知道的）：

- 区间边界按日历算（周一~周日 / 月首~月末），基准日是区间前最后一个交易日；
- 明细合计必须等于区间收益 —— 对不上就是两套口径，不是「差一点」；
- 正文里的 `<img src="$curve_N$">` 和 `inline_images[].content_id` 必须一字不差，
  差一个字符图就变成一行乱码文字；
- 提醒的「新增 / 已解除 / 变化」靠快照对比，首次运行不许把所有条目都标成「新」。
"""
from __future__ import annotations

import importlib.util
import io
import json
import pathlib
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "scripts" / "mail_digest.py"


def _load():
    spec = importlib.util.spec_from_file_location("aw_mail_digest", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _has_accounts() -> bool:
    try:
        from allweather import accounts as AC
        return bool(AC.list_accounts())
    except Exception:  # noqa: BLE001
        return False


class SpanCase(unittest.TestCase):
    def test_week_is_monday_to_sunday(self):
        m = _load()
        start, end = m._cal_span(pd.Timestamp("2026-11-22 21:50"), "week")   # 周日
        self.assertEqual(f"{start:%Y-%m-%d}", "2026-11-16")
        self.assertEqual(f"{end:%Y-%m-%d}", "2026-11-22")

    def test_month_is_first_to_last(self):
        m = _load()
        start, end = m._cal_span(pd.Timestamp("2026-11-23"), "month")
        self.assertEqual(f"{start:%Y-%m-%d}", "2026-11-01")
        self.assertEqual(f"{end:%Y-%m-%d}", "2026-11-30")

    def test_labels_follow_house_style(self):
        """日期口径见 docs/rules/h5-ui.md：具体日 2026/11/16，月期间 2026年11月。"""
        m = _load()
        self.assertEqual(m._range_text(pd.Timestamp("2026-11-22"), "week"), "2026/11/16 — 2026/11/22")
        self.assertEqual(m._range_text(pd.Timestamp("2026-11-23"), "month"), "2026年11月")
        self.assertEqual(m._subject(pd.Timestamp("2026-11-22"), "week"), "11/16—11/22")
        self.assertEqual(m._subject(pd.Timestamp("2026-11-23"), "month"), "2026年11月")

    def test_base_is_last_trading_day_before_window(self):
        m = _load()
        d = pd.DataFrame({"pnl": [0.0, 1.0, 2.0], "equity": [100.0, 101.0, 102.0]},
                         index=pd.to_datetime(["2026-11-13", "2026-11-16", "2026-11-20"]))
        span = m._span(SimpleNamespace(daily=d), pd.Timestamp("2026-11-22"), "week")
        self.assertEqual(f"{span['base']:%Y-%m-%d}", "2026-11-13", "上周五才是本周的期初")
        self.assertEqual(f"{span['asof']:%Y-%m-%d}", "2026-11-20", "数据到最后一个交易日为止")


@unittest.skipUnless(_has_accounts(), "没有账户数据，跳过")
class RealDataCase(unittest.TestCase):
    """拿真实账户对账：曲线的末值 = 卡片的区间收益率，明细合计 = 区间收益。"""

    @classmethod
    def setUpClass(cls):
        import sys
        sys.path.insert(0, str(ROOT))
        sys.path.insert(1, str(ROOT / "streamlit_app"))
        import api.server as S
        from allweather import accounts as AC
        cls.S = S
        cls.accs = [(a["id"], S._portfolio(a["id"])) for a in AC.list_accounts()]

    def test_fund_sum_equals_period_gain(self):
        m = _load()
        for aid, (P, a) in self.accs:
            row = m._acct(P, a, pd.Timestamp.now(), "month", self.S)
            s = sum(r["amt"] for r in row["funds"])
            self.assertAlmostEqual(s, row["gain"], delta=0.02, msg=f"{aid} 明细合计与区间收益不一致")

    def test_curve_ends_at_reported_pct(self):
        m = _load()
        for aid, (P, a) in self.accs:
            row = m._acct(P, a, pd.Timestamp.now(), "month", self.S)
            dates, pct = m._curve(P, row["span"])
            if not pct:
                continue
            self.assertAlmostEqual(pct[-1], row["gain_pct"], delta=0.01,
                                   msg=f"{aid} 曲线末值和卡片收益率对不上")
            self.assertEqual(len(dates), len(pct))


@unittest.skipUnless(_has_accounts(), "没有账户数据，跳过")
class HtmlCase(unittest.TestCase):
    def _build(self, period="month"):
        m = _load()
        # 锚在「数据里最后一个交易日」，不用 now()：月初第一天跑测试时本月才 0 个交易日，
        # 曲线点数不足、build_html 不产图，这条就会红（2026-12-01 就是这样红的，
        # 与发信逻辑无关）。发信时刻本来就是月末/周末，锚在数据日才和真实场景一致。
        import api.server as S
        from allweather import accounts as AC
        P, _ = S._portfolio(AC.list_accounts()[0]["id"])
        days = pd.DatetimeIndex(P.daily.index) if len(P.daily) else pd.DatetimeIndex([])
        now = days[-1] if len(days) else pd.Timestamp.now()
        if len(days):
            # 月初（比如 12/2）本月只有一天数据，曲线点不够、build_html 不产图 —— 退到
            # 上一个有数据的月末，那里本月交易日 ≥2，才和「月末/周末发信」的真实场景一致。
            same = days[(days.year == now.year) & (days.month == now.month)]
            if len(same) < 2:
                earlier = days[days < (same[0] if len(same) else days[-1])]
                if len(earlier):
                    now = earlier[-1]
        tmp = tempfile.mkdtemp(prefix="aw_test_", dir="/private/tmp")
        body, images = m.build_html(now, period, img_dir=tmp, save_state=False)
        return m, body, images

    def test_placeholder_matches_content_id(self):
        _, body, images = self._build()
        self.assertTrue(images, "月报应该有曲线图")
        for im in images:
            self.assertIn(f'src="{im["content_id"]}"', body,
                          "正文里的占位符必须和 content_id 一字不差，否则图不会被替换")
            self.assertTrue(pathlib.Path(im["file_path"]).exists())
            self.assertTrue(im["content_id"].startswith("$") and im["content_id"].endswith("$"))

    def test_reminder_card_present(self):
        _, body, _ = self._build()
        self.assertIn("提醒", body)
        # 有提醒要有 ●（需要处理）或以「这一期没有」收尾，不能整块消失
        self.assertTrue("●" in body or "没有要处理的调仓" in body)

    def test_reminder_inside_account_card_not_on_top(self):
        """2026-12-02 用户：提醒和调仓方式要在**每个账户**前面，不再统一堆在信首。"""
        from allweather import accounts as AC
        _, body, _ = self._build()
        names = [a.get("name") or a["id"] for a in AC.list_accounts()]
        self.assertLess(body.index(names[0]), body.index("提醒"), "提醒跟在账户名后面")
        self.assertLess(body.index("提醒"), body.index("本月收益"), "提醒在收益数字之前")
        self.assertEqual(body.count(">提醒<") + body.count("提醒："), len(names),
                         "每个账户各一份提醒（没有提醒的账户写一句「这期没事」）")


class SendCase(unittest.TestCase):
    def _run(self, m, argv, stdout='{"mail_id": "x"}'):
        seen = {}

        def fake_run(cmd, **kw):
            seen["payload"] = json.loads(cmd[-1])
            return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

        with patch.object(m, "build_html",
                          lambda now, period, img_dir=None, save_state=True:
                          ("<div>正文</div>", [{"content_id": "$curve_0$", "file_path": "/tmp/x.png"}])), \
             patch.object(m.subprocess, "run", fake_run), \
             redirect_stdout(io.StringIO()):
            rc = m.main(argv)
        return rc, seen

    def test_payload_carries_inline_images(self):
        m = _load()
        rc, seen = self._run(m, ["--period", "month", "--force", "--no-refresh"])
        self.assertEqual(rc, 0)
        p = seen["payload"]
        self.assertEqual(p["content_type"], "html")
        self.assertEqual(p["inline_images"][0]["content_id"], "$curve_0$")
        self.assertEqual(p["to"]["emails"], ["1004013491@qq.com"])

    def test_month_skipped_when_not_month_end(self):
        m = _load()
        sent = []
        with patch.object(m.subprocess, "run", lambda *a, **k: sent.append(1)), \
             patch.object(m, "build_html", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不该建正文"))), \
             redirect_stdout(io.StringIO()):
            rc = m.main(["--period", "month", "--no-refresh"])
        self.assertEqual(rc, 0)
        self.assertEqual(sent, [], "非月末不许发月报")


class ReminderCase(unittest.TestCase):
    """提醒的对比逻辑：不碰真实 data/reminders（用临时目录 + save_state=False）。"""

    def _snap(self):
        return {"asof": "2026-11-20", "at": "2026-11-20 21:50",
                "status": {"kind": "calm"}, "orders": {"n": 0, "buy": 0.0, "sell": 0.0, "liq": 0},
                "slots": {"gold": {"label": "通胀↑黄金", "now": 0.10, "tgt": 0.20, "dev": -0.10}},
                "dd": -0.03, "cash": 0.02, "loss": {}}

    def test_first_run_not_marks_new(self):
        from allweather import reminders as RM
        snap = self._snap()
        with patch.object(RM, "snapshot", lambda P: snap):
            res = RM.check(None, "t", prev={}, save_state=False, scope="week")
        self.assertTrue(res["diff"]["first"])
        self.assertEqual([w["new"] for w in res["watch"]], [False] * len(res["watch"]),
                         "首次运行没有上期，不许把条目标成「新」")

    def test_second_run_reports_change(self):
        from allweather import reminders as RM
        snap = self._snap()
        prev = {"alerts": {"dev:gold": {"level": "warn", "text": "old", "name": "「通胀↑黄金」偏离",
                                        "v": -0.04, "step": 0.03, "unit": "pp"}}}
        with patch.object(RM, "snapshot", lambda P: snap):
            res = RM.check(None, "t", prev=prev, save_state=False, scope="week")
        self.assertFalse(res["diff"]["first"])
        self.assertTrue(any("偏离" in m for m in res["diff"]["moved"]),
                        "偏离从 4pp 走到 10pp，应该报「数值变了」")
        self.assertTrue(res["watch"][0]["new"] is False, "同一条目还算不上「新增」")

    def test_state_file_per_scope(self):
        from allweather import reminders as RM
        self.assertEqual(RM._state_path("main", "week").name, "main__week.json")
        self.assertEqual(RM._state_path("main", "").name, "main.json")

    def test_broken_state_is_treated_as_first(self):
        from allweather import reminders as RM
        tmp = pathlib.Path(tempfile.mkdtemp(prefix="aw_rm_", dir="/private/tmp"))
        (tmp / "x__week.json").write_text("{坏掉的 json", encoding="utf-8")
        with patch.object(RM, "STATE_DIR", tmp):
            self.assertEqual(RM.load_prev("x", "week"), {}, "坏文件不能把整封信搞崩")


if __name__ == "__main__":
    unittest.main()
