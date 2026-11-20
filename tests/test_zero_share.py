"""位置内占比 0% 的口径：**不准备持有**（2026-11-20 用户定）。

原来 0 在两处含义相反：
  - 调仓计划按 `share_of` 算，目标是 0 → 卖出全部；
  - 「新钱怎么分」里 `float(x) or 1.0` 又把它变成 1.0 → 全额买回来，而且分母用原始和，
    实测 1 万块能分出 2 万（0% 那只拿 1 万、100% 那只也拿 1 万）。
用户的要求：「0 就是不准备持有的意思，把他的份额全部清掉，新的也不买，全当没有」。

所以 0 的唯一定义：目标权重 0 → 有份额就清仓、新钱一分不给、整个位置全 0 时这个位置
当作不存在（权重让给别的位置）。「没配过占比」是另一回事，仍然等权兜底（老配置迁移）。
"""
import pandas as pd
import pytest

from allweather import holdings as HG
from allweather.portfolio import Portfolio


def _f(code, otc, share=None):
    f = {"code": code, "name": code, "unit": "份额" if otc else "股", "lot": 1 if otc else 100}
    if share is not None:
        f["share"] = share
    return f


def _acct(funds_by_slot, trades=()):
    return {"name": "t", "kind": "模拟", "strategy": "B-RP", "capital": 0, "created": "2026-11-14",
            "trades": list(trades),
            "holdings": {s: {"on": True, "funds": fs} for s, fs in funds_by_slot.items()}}


# ---------------------------------------------------------------- 配置层
def test_explicit_zero_is_kept_by_norm_and_share_of():
    h = HG._norm_slot({"on": True, "funds": [{"code": "161119", "share": 1.0},
                                            {"code": "511130", "share": 0.0}]})
    assert [f["share"] for f in h["funds"]] == [1.0, 0.0]
    assert HG.share_of(h) == [1.0, 0.0]


def test_unset_share_still_falls_back_to_equal():
    """没配过 ≠ 配成 0：老配置迁移、刚建的位置必须等权，不能一开始就清仓。"""
    assert HG.share_of({"funds": [{"code": "A"}, {"code": "B"}]}) == [0.5, 0.5]
    assert HG._norm_slot({"code": "161119", "unit": "份额"})["funds"][0]["share"] == 1.0


def test_all_zero_slot_means_hold_nothing():
    h = {"on": True, "funds": [{"code": "A", "share": 0.0}, {"code": "B", "share": 0.0}]}
    assert HG.share_of(h) == [0.0, 0.0]


def test_plan_invest_skips_zero_and_never_doubles_the_money():
    slots = [{"slot": "credit", "w": 1.0, "mv": 0.0,
              "items": [{"code": "161119", "x": 1.0}, {"code": "511130", "x": 0.0}]}]
    out = HG.plan_invest(slots, 10000)
    assert {o["code"]: round(o["amount"], 2) for o in out} == {"161119": 10000.0}


def test_plan_invest_gives_all_zero_slot_money_to_others():
    slots = [{"slot": "credit", "w": .5, "mv": 0.0,
              "items": [{"code": "A", "x": 0.0}, {"code": "B", "x": 0.0}]},
             {"slot": "gold", "w": .5, "mv": 0.0, "items": [{"code": "C", "x": 1.0}]}]
    out = HG.plan_invest(slots, 10000)
    assert [o["code"] for o in out] == ["C"] and out[0]["amount"] == pytest.approx(10000)


def test_add_fund_keeps_existing_ratios_and_does_not_revive_zero():
    h = HG._norm_slot({"on": True, "funds": [{"code": "A", "share": .5}, {"code": "B", "share": 0.0}]})
    h = HG.add_fund(h, "C")
    assert [round(f["share"], 3) for f in h["funds"]] == [0.5, 0.0, 0.5]


def test_remove_fund_does_not_promote_zero():
    """叉掉 A 不会把本来就在清仓路上的 B 顶成 100%。"""
    h = HG._norm_slot({"on": True, "funds": [{"code": "A", "share": 1.0}, {"code": "B", "share": 0.0}]})
    h = HG.remove_fund(h, "A")
    assert HG.codes(h) == ["A", "B"]              # 记录留着，引擎才卖得掉
    assert HG.share_of(h) == [0.0, 0.0]


# ---------------------------------------------------------------- 叉掉 = 占比 0
def test_remove_is_exactly_zero_share():
    """用户 2026-11-20：叉和 0 必须是一个意思 —— 不再持有，并且要卖出。"""
    h = HG._norm_slot({"on": True, "funds": [{"code": "A", "share": 1.0}, {"code": "B", "share": 0.0}]})
    gone = HG.remove_fund(h, "A")
    assert gone["funds"][0]["closed"] is True
    # 叉掉 A 的结果，和「把 A 的占比手填成 0」必须完全一样
    as_zero = HG._norm_slot({"on": True, "funds": [{"code": "A", "share": 0.0},
                                                   {"code": "B", "share": 0.0}]})
    assert HG.share_of(gone) == HG.share_of(as_zero) == [0.0, 0.0]
    assert HG.holding_slots({"credit": gone}) == []        # 算权重时当作不存在
    assert HG.active({"credit": gone}) == ["credit"]       # 调仓仍要遍历，把份额卖掉


def test_remove_last_fund_makes_slot_hold_nothing_but_still_sellable():
    h = HG._norm_slot({"on": True, "funds": [{"code": "A", "share": 1.0}]})
    h = HG.remove_fund(h, "A")
    assert HG.codes(h) == ["A"]                            # 不删记录
    assert HG.share_of(h) == [0.0]
    assert HG.holding_slots({"ene": h}) == []
    assert HG.slot_of("A", {"ene": h}) == "ene"            # 还认得它属于哪个位置（要卖）


def test_remove_then_plan_sells_everything():
    """叉掉之后调仓就是卖出全部 —— 原来叉掉 = 记录没了 = 不卖，和 0% 相反。"""
    funds = [_f("161119", True, 1.0), _f("511130", False, 0.0)]
    p0 = _portfolio(funds)
    shares = next(r["shares"] for r in p0.plan["rows"] if r["code"] == "511130")
    h = HG.remove_fund(HG._norm_slot({"on": True, "funds": funds}), "511130")
    p = Portfolio(_acct({"credit": h["funds"]}, TRADE), W)
    row = next(r for r in p.plan["rows"] if r["code"] == "511130")
    assert row["side"] == "卖出" and row["liq"] is True
    assert row["qty"] == pytest.approx(shares)


def test_removed_fund_gets_no_new_money():
    h = HG.remove_fund(HG._norm_slot({"on": True, "funds": [
        _f("161119", True, 1.0), _f("511130", False, 0.0)]}), "511130")
    assert [round(x, 4) for x in HG.share_of(h)] == [1.0, 0.0]
    out = HG.plan_invest([{"slot": "credit", "w": 1.0, "mv": 0.0,
                           "items": [{"code": f["code"], "x": x}
                                     for f, x in zip(h["funds"], HG.share_of(h))]}], 10000)
    assert [o["code"] for o in out] == ["161119"]


def test_restore_fund_gets_a_positive_share_back():
    h = {"on": True, "funds": [{"code": "A", "share": .5}, {"code": "B", "share": .5}]}
    h = HG.remove_fund(h, "B")
    assert HG.share_of(h) == [1.0, 0.0]
    h = HG.restore_fund(h, "B")
    assert h["funds"][1]["closed"] is False
    assert [round(x, 3) for x in HG.share_of(h)] == [0.5, 0.5]      # 回到可持有的占比


def test_add_fund_revives_removed_one():
    h = {"on": True, "funds": [{"code": "A", "share": .5}, {"code": "B", "share": .5}]}
    h = HG.remove_fund(h, "B")
    h2 = HG.add_fund(h, "B")                                        # 再点一次「加一只」
    assert h2["funds"][1]["closed"] is False and HG.share_of(h2)[1] > 0
    assert len(h2["funds"]) == 2                                    # 不会变成重复的两行


def test_purge_fund_really_drops_the_record():
    h = {"on": True, "funds": [{"code": "999999", "share": 0.0}]}
    h = HG.purge_fund(h, "999999")
    assert HG.funds(h) == [] and HG.codes(h) == []
    assert HG.active({"ene": h}) == []                              # 位置也不再遍历它


def test_holding_slots_skips_all_zero_position():
    h = {"hs300": {"on": True, "funds": [{"code": "A", "share": 0.0}]},
         "gold": {"on": True, "funds": [{"code": "B", "share": 1.0}]}}
    assert HG.active(h) == ["hs300", "gold"]        # 调仓仍要遍历它，把份额卖掉
    assert HG.holding_slots(h) == ["gold"]          # 但算权重时当作不存在


def test_weight_of_all_zero_position_goes_to_others():
    h = {"hs300": {"on": True, "funds": [{"code": "A", "share": 0.0}]},
         "gold": {"on": True, "funds": [{"code": "B", "share": 1.0}]}}
    w = HG.slot_weights({"hs300": .5, "gold": .5}, h)
    assert w["hs300"] == 0 and w["gold"] == pytest.approx(1.0)


def test_position_with_one_zero_fund_keeps_its_weight():
    """位置里还有一只 100% 的 → 位置本身照常持有，权重不变。"""
    h = {"hs300": {"on": True, "funds": [{"code": "A", "share": 1.0}, {"code": "B", "share": 0.0}]},
         "gold": {"on": True, "funds": [{"code": "C", "share": 1.0}]}}
    w = HG.slot_weights({"hs300": .5, "gold": .5}, h)
    assert w["hs300"] == pytest.approx(.5) and w["gold"] == pytest.approx(.5)


# ---------------------------------------------------------------- 调仓层
TRADE = [
    {"date": "2026-11-16", "side": "买入", "slot": "credit", "code": "161119",
     "shares": 5886.0, "nav": 1.699, "fee": 5.0},
    {"date": "2026-11-16", "side": "买入", "slot": "credit", "code": "511130",
     "shares": 100, "nav": 110.19, "fee": 22.0},
]
W = pd.Series({"credit": 1.0})


def _portfolio(funds):
    p = Portfolio(_acct({"credit": funds}, TRADE), W)
    if any(r["px"] <= 0 for r in p.plan["rows"]):
        pytest.skip("本地缺这几只基金的净值缓存")
    return p


def test_zero_share_fund_is_liquidated():
    """0% 的那只有份额 → 计划里就是卖出全部，目标权重 0。"""
    p = _portfolio([_f("161119", True, 1.0), _f("511130", False, 0.0)])
    row = next(r for r in p.plan["rows"] if r["code"] == "511130")
    assert row["w_tgt"] == 0
    assert row["side"] == "卖出" and row["qty"] == pytest.approx(100)
    assert row["liq"] is True
    assert row["amount"] == pytest.approx(100 * row["px"])


def test_zero_share_fund_without_holding_shows_note():
    p = Portfolio(_acct({"credit": [_f("161119", True, 1.0), _f("511130", False, 0.0)]}), W)
    if any(r["px"] <= 0 for r in p.plan["rows"]):
        pytest.skip("本地缺这几只基金的净值缓存")
    row = next(r for r in p.plan["rows"] if r["code"] == "511130")
    assert row["side"] == "" and row["note"] == "占比 0，不持有"


def test_sibling_absorbs_liquidated_money():
    """清仓出来的钱要落到同位置其余基金上，不能挂在现金里（位置整体看着没偏也要动）。"""
    p = _portfolio([_f("161119", True, 1.0), _f("511130", False, 0.0)])
    plan = p.plan
    assert plan["sell"] > 0 and plan["buy"] > 0
    assert plan["buy"] <= plan["sell"] + plan["cash"] + 0.01
    assert plan["need"] == pytest.approx(0, abs=0.01)      # 不需要额外掏钱
    assert plan["buy"] == pytest.approx(plan["sell"], rel=0.02)
