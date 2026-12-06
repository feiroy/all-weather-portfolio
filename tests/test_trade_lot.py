"""场内份额必须落在整手网格上（2026-11-23）。

事故背景：模拟账户 11/16 建仓时，511130 记成 199.8003 股 —— 交易所根本买不到这个数。
成因是记账金额的口径不一致：老前端送「成交额 22,038」（= 200 股 × 110.19），
后端当成含费金额，扣掉 22 元佣金再除价 → 199.8003 股。

前端当天就改成送「成交额 + 佣金」（Record.vue），但接口层没有校验，
任何直接调接口的调用方还能写进非整手。这里守住接口这一层：
  · 买入零头不到一成手 → 补成整手（手续费摊薄的典型情形，199.8 应该是 200）
  · 差得多 → 向下取整，不替用户多花钱
  · 卖出 → 向下取整；清仓允许一次卖光（历史脏数据也要卖得掉）
  · 场外（lot=1）行为完全不变
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import api.server as S  # noqa: E402

# 511130 在「我的持仓」里配置为 lot=100
HOLD = {"bond_30y": {"on": True, "label": "", "funds": [
    {"code": "511130", "name": "30 年国债 ETF", "unit": "股", "lot": 100, "min_amount": 1.0, "share": 1.0}]}}
NAV = 110.19


def acct(**kw) -> dict:
    a = {"strategy": "B-RP", "holdings": HOLD, "trades": []}
    a.update(kw)
    return a


def buy(amount: float, fee: float | None = 22.0, **kw) -> dict:
    b = {"side": "买入", "code": "511130", "slot": "bond_30y", "date": "2026-11-16",
         "amount": amount, "nav": NAV, "fee": fee}
    b.update(kw)
    return b


def sell(amount: float, fee: float | None = 22.0, **kw) -> dict:
    b = {"side": "卖出", "code": "511130", "slot": "bond_30y", "date": "2026-11-20",
         "amount": amount, "nav": NAV, "fee": fee}
    b.update(kw)
    return b


class TradeLot(unittest.TestCase):
    def test_old_frontend_amount_is_rounded_up_to_lot(self):
        """老口径：金额 = 成交额（没含佣金）→ 199.8 股应该记成 200 股。"""
        t = S._trade_from_body(buy(200 * NAV), acct())
        self.assertEqual(t["shares"], 200.0)

    def test_new_frontend_amount_includes_fee(self):
        """新口径：金额 = 成交额 + 佣金，扣费后正好 200 股，不应该再被改动。"""
        t = S._trade_from_body(buy(200 * NAV + 22), acct())
        self.assertEqual(t["shares"], 200.0)

    def test_odd_amount_is_floored_not_rounded_up(self):
        """差得多就向下取整：1.5 手只能记 1 手，不能替用户多花钱。"""
        t = S._trade_from_body(buy(150 * NAV + 16, fee=16), acct())
        self.assertEqual(t["shares"], 100.0)

    def test_below_one_lot_is_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            S._trade_from_body(buy(8000), acct())
        self.assertIn("不足一手", str(ctx.exception))

    def test_otc_is_not_affected(self):
        """场外按份额，1 份起，不能套整手规则。"""
        t = S._trade_from_body({"side": "买入", "code": "007467", "slot": "divlow",
                                "date": "2026-11-16", "amount": 500, "nav": 1.65, "fee": 0}, acct())
        self.assertAlmostEqual(t["shares"], 303.0303, places=4)

    def test_unconfigured_code_is_not_guessed(self):
        """不在「我的持仓」里的标的不猜单位（161119 这种 LOF 场内外都能买）。"""
        t = S._trade_from_body({"side": "买入", "code": "161119", "slot": "credit",
                                "date": "2026-11-16", "amount": 10000, "nav": 1.8, "fee": 1}, acct())
        self.assertAlmostEqual(t["shares"], 9999 / 1.8, places=4)

    def test_sell_partial_is_floored(self):
        a = acct(trades=[{"date": "2026-11-16", "side": "买入", "slot": "bond_30y",
                          "code": "511130", "shares": 200.0, "nav": NAV, "fee": 22.0}])
        t = S._trade_from_body(sell(150 * NAV - 16, fee=16), a)
        self.assertEqual(t["shares"], 100.0)

    def test_clearing_allows_dirty_odd_shares(self):
        """历史脏数据 199.8 股：清仓时必须能一次卖光，不能被整手规则卡住。"""
        a = acct(trades=[{"date": "2026-11-16", "side": "买入", "slot": "bond_30y",
                          "code": "511130", "shares": 199.8003, "nav": NAV, "fee": 22.0}])
        t = S._trade_from_body(sell(round(199.8003 * NAV - 22, 2), fee=22.0), a)
        self.assertAlmostEqual(t["shares"], 199.8003, places=4)

    def test_selling_more_than_held_still_rejected(self):
        a = acct(trades=[{"date": "2026-11-16", "side": "买入", "slot": "bond_30y",
                          "code": "511130", "shares": 100.0, "nav": NAV, "fee": 22.0}])
        with self.assertRaises(ValueError) as ctx:
            S._trade_from_body(sell(200 * NAV - 22, fee=22.0), a)
        self.assertIn("卖不了这么多", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
