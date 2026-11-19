"""自检：一次把「页面上的数对不对」的几条硬约束全查一遍。

为什么要有这个
--------------
2026-11-16 一天之内连着出了四五个症状（收益率用净值、今日收益为空、页面变慢、净值曲线是直线），
每次都是靠用户截图 + 一句话反问才定位到根因。这些根因其实都能用同一个脚本查出来：

- 净值有没有停（`nav_freshness`）
- 行情快照新不新、覆盖全不全（`quote_checks`，读文件不联网）
- 缓存是不是旧口径（`Portfolio.used_spot`）
- 三处口径是否自洽（`plan.total` vs `equity` 末端、`by_day` 合计 vs 头卡「今日」）

用法：`scripts/doctor.py`（命令行，红/黄/绿），或 `GET /api/selftest`（JSON）。
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pandas as pd

OK, WARN, BAD = "ok", "warn", "bad"
_ICON = {OK: "绿", WARN: "黄", BAD: "红"}


def _c(cid: str, level: str, title: str, detail: str = "", fix: str = "") -> dict:
    return {"id": cid, "level": level, "icon": _ICON[level], "title": title, "detail": detail, "fix": fix}


def _days(a, b) -> int:
    return (b.date() - a.date()).days if hasattr(a, "date") else (b - a).days


# ------------------------------------------------------------------ 数据文件
def data_checks() -> list[dict]:
    """五组数据文件各自最新到哪天 —— 少扫一组，就会出「文件更新了但页面不动」。"""
    from .dataversion import data_files, newest

    out, groups = [], data_files()
    newest_map = newest(groups)
    today = date.today()
    for name, files in groups.items():
        mt, fn = newest_map.get(name, (0.0, ""))
        if not files:
            out.append(_c(f"data.{name}", WARN, f"{name}：没有文件", "这一组是空的，相关功能会没数据"))
            continue
        d = date.fromtimestamp(mt)
        lag = (today - d).days
        # 策略库是手改的配置（data/strategies.json），不是每日更新的行情：用户几个月不碰它
        # 才是常态，按 mtime 判新鲜度没有意义 —— 一过 3 天就常驻红，把预检和页面红点拖成噪音。
        # 有文件、能读就算正常（文件缺失在上面那句已经报 WARN 了）。
        level = OK if name == "策略库" else (OK if lag <= 1 else (WARN if lag <= 3 else BAD))
        out.append(_c(f"data.{name}", level, f"{name}：{len(files)} 个文件，最新 {d:%Y/%m/%d}（{fn}）",
                      fix="" if level == OK else "点页面右上「更新数据」，或跑 scripts/doctor.py --fix"))
    return out


# ------------------------------------------------------------------ 净值新鲜度
def nav_checks(acct: dict) -> list[dict]:
    from . import holdings as HG

    codes: set[str] = {str(t.get("code") or "") for t in (acct.get("trades") or [])}
    try:
        codes |= set(HG.all_codes(acct.get("holdings") or {}))
    except Exception:  # noqa: BLE001
        pass
    codes.discard("")
    out, bad, lagging = [], [], []
    try:
        import fund_lookup as FL
        expect = FL.expected_nav_date().date()
    except Exception:  # noqa: BLE001
        expect = date.today()
    for code in sorted(codes):
        last, stale = HG.nav_freshness(code)
        if not last:
            bad.append(code)
            out.append(_c(f"nav.{code}", BAD, f"{code} 没有净值", "这只基金一条净值都取不到，图表会空"))
            continue
        gap = (expect - date.fromisoformat(last)).days
        if gap > 7:
            bad.append(code)
            out.append(_c(f"nav.{code}", BAD, f"{code} 净值停在 {last}（落后 {gap} 天）",
                          "面板会把它 ffill 成一条直线，市值和今日收益都会算错",
                          "点「更新数据」，或 scripts/doctor.py --fix"))
        elif gap > 0:
            lagging.append(f"{code}({gap}天)")
    if lagging:
        out.append(_c("nav.lag", WARN, "有基金的净值还没公布：" + "、".join(lagging),
                      "场外净值一般 21:00 后才出，QDII 还会晚一天；不是故障"))
    if not bad and not lagging:
        out.append(_c("nav.ok", OK, f"净值都在最新（{len(codes)} 只）"))
    return out


# ------------------------------------------------------------------ 行情
def quote_checks(acct: dict, blocking: bool = False) -> list[dict]:
    """页面用的行情快照够不够新、覆不覆盖场内持仓。

    2026-11-19 口径变更：页面读价改成「更新数据」按钮落盘的 `data/quote_snapshot.json`，
    这条检查也就不再联网（原来是开着网页顺手打三家行情接口）。它现在回答的问题是
    「用户点开页面看到的价格，是不是他以为的那一天」：
    - 交易时段内快照还是昨天以前的 → 提醒去点更新（这时价旧了确实会看错）；
    - 快照里缺持仓代码 → 那几只只能按净值估值，页面显示「—」。

    `blocking` 保留只为兼容老调用方，已无阻塞/非阻塞之别。
    """
    from . import holdings as HG
    from . import quote as QUOTE

    codes = sorted({str(t.get("code") or "") for t in (acct.get("trades") or [])} - {""})
    need = [c for c in codes if not HG.is_otc(HG.fund_meta(acct.get("holdings") or {}, c)[1] or {})]
    if not need:
        return [_c("quote.na", OK, "没有场内持仓，不需要行情")]

    at = QUOTE.snapshot_at()
    if not at:
        return [_c("quote.none", WARN, "还没更新过行情，页面按净值估值",
                   "点「更新数据」后场内标的会按市价算，折溢价徽标才会出现")]
    got = QUOTE.stored(need)
    miss = [c for c in need if not (got.get(c) or {}).get("price")]
    at_text = f"{pd.Timestamp.fromtimestamp(at):%m/%d %H:%M}"
    out = [_c("quote.ok", OK, f"行情快照 {at_text}（{len(need) - len(miss)}/{len(need)} 只覆盖）")]

    # 只在交易时段提「今天还没更新」：周末、晚上打开页面看到昨天的价是正常的，
    # 那种时候报警只会训练用户忽略红字（2026-11-19 的教训）。
    now = pd.Timestamp.now()
    hm = (now.hour, now.minute)
    if now.dayofweek < 5 and (9, 30) <= hm <= (15, 30) and pd.Timestamp.fromtimestamp(at).date() < now.date():
        out.append(_c("quote.stale", WARN, f"今天还没更新行情，页面用的是 {at_text} 的价",
                      "盘中价会变。点「更新数据」后刷新页面", "非交易时段不用管"))
    if miss:
        out.append(_c("quote.miss", WARN, "快照里没有这几只：" + "、".join(miss),
                      "估值会退回净值，折溢价徽标不显示",
                      "更新数据时没取到（停牌 / 代码不在行情源里），下次再点一次"))
    # 折溢价只提示、不判错：QDII 暂停申购时溢价长期挂着是正常的
    wide = []
    for c in need:
        p = (got.get(c) or {}).get("premium")
        if p is not None and abs(p) > 0.05:
            wide.append(f"{c} {p * 100:+.2f}%")
    if wide:
        out.append(_c("quote.premium", WARN, "折溢价偏大：" + "、".join(wide),
                      "QDII / 暂停申购的品种常见，买之前多看一眼，不是数据错"))
    return out


# ------------------------------------------------------------------ 口径自洽
def value_checks(P) -> list[dict]:
    """三处数字必须同一个口径，否则用户会看到「总资产和日历对不上」这种无解问题。"""
    out = []
    total = float(P.plan.get("total") or 0.0)
    eq = float(P.daily["equity"].iloc[-1]) if len(P.daily) else 0.0
    diff = abs(total - eq)
    out.append(_c("value.total", OK if diff <= 1.0 else BAD,
                  f"总资产 {total:,.2f} vs 曲线末端 {eq:,.2f}（差 {diff:.2f}）",
                  fix="" if diff <= 1.0 else "plan 与 equity 不同口径：检查 _replay 最后一天是否用市价"))

    today = float(P.plan.get("today") or 0.0)
    rows = (P.by_day.get(P.last) or {}).values()
    s = float(sum(r[0] for r in rows))
    d = abs(today - s)
    out.append(_c("value.today", OK if d <= 0.01 else BAD,
                  f"头卡今日 {today:,.2f} vs 收益日历合计 {s:,.2f}（差 {d:.2f}）",
                  fix="" if d <= 0.01 else "两处取数不一致：`_today_total` 要和 by_day 同一份"))

    bad_mv = []
    for it in P.items():
        sh, px = float(it.get("shares") or 0.0), float(it.get("px") or 0.0)
        mv = float(it.get("mv") or 0.0)
        if sh > 0 and abs(mv - sh * px) > max(0.05, mv * 1e-4):
            bad_mv.append(f"{it['code']} 市值 {mv:,.2f} ≠ {sh:g}×{px}")
    out.append(_c("value.mv", OK if not bad_mv else BAD,
                  "每只持仓市值 = 份额 × 估值价" if not bad_mv else "；".join(bad_mv)))
    return out


def cache_checks(P) -> list[dict]:
    """这份 Portfolio 是不是市价口径 —— 决定页面显示的是券商的钱还是净值。"""
    out = []
    n_spot = len(P.spot or {})
    out.append(_c("cache.spot", OK if P.used_spot else WARN,
                  f"估值口径：{'市价' if P.used_spot else '净值'}（快照有价 {n_spot} 只）",
                  "" if P.used_spot else "这份快照里没有这些持仓的价；点「更新数据」重新存一份",
                  "" if P.used_spot else "页面读价只认 data/quote_snapshot.json，不会再自己去网络取"))
    return out


# ------------------------------------------------------------------ 策略权重用的是谁的基金
def strategy_checks(acct: dict) -> list[dict]:
    """内置策略的目标权重，是不是拿**我实际持有的基金**算的。

    2026-11-16 用户：「我要买场内和场外基金混合验证，如果我不问，都不知道你里面的算法策略
    都没适配」。这条检查把「哪几个位置已经换成你的基金算、哪几个没换成、为什么」摊开，
    免得又出现「换了 3 只基金，权重却和原来一样」这种没人能看出来的静默。

    相关性那一条是防「位置挂错」：把黄金联接放进 A股 位置，权重照样算得出来，
    但算的不是用户以为的那个策略。相关性低就点名，不算红（配置是用户自己定的）。
    """
    from . import holdings as HG
    from .config import ETF_META
    from .pipeline import LIVE_STRATEGY, STRATEGY_ASSETS
    import pandas as pd

    hs = acct.get("holdings") or {}
    stg = str(acct.get("strategy") or "B-Con")
    if stg.startswith("custom:"):
        return [_c("stg.custom", OK, "跟随自定义策略",
                   "自定义策略的权重本来就按策略里那几只基金算，不涉及适配")]
    name = LIVE_STRATEGY.get(stg, stg)
    assets = set(STRATEGY_ASSETS.get(name, []))
    used, skipped, odd = [], [], []
    for slot in HG.active(hs):
        if slot not in assets:
            continue
        blend, info = HG.slot_returns(hs, slot)
        label = HG.SLOT_LABEL.get(slot, slot)
        if blend is None:
            if info.get("kind") != "default":
                skipped.append(f"{label}（{info.get('why')}）")
            continue
        codes = "/".join(info["codes"])
        used.append(f"{label}→{codes}")
        dflt = str(ETF_META.get(slot, {}).get("code") or "")
        if dflt:
            ref = HG.nav_series(dflt)
            if len(ref) > 60:
                pair = pd.DataFrame({"a": blend, "b": ref.pct_change(fill_method=None)}).dropna()
                if len(pair) > 60:
                    corr = float(pair["a"].corr(pair["b"]))
                    if corr < 0.5:
                        odd.append(f"{label} 挂的 {codes} 和 {dflt} 日收益相关性只有 {corr:.2f}")
    out = []
    out.append(_c("stg.basis", OK if used else WARN,
                  f"{name} 的目标权重按你的 {len(used)} 个位置算" if used
                  else f"{name} 的目标权重按项目默认标的算（你没有换过基金）",
                  "；".join(used),
                  "" if used else "想按自己买的基金算，在「选基配置」里把位置换成你那只"))
    if skipped:
        out.append(_c("stg.skip", WARN, "这几个位置仍按项目默认标的算：" + "；".join(skipped),
                      "净值缺失或历史太短时不能替换，否则波动率会算成 0",
                      "点右上「更新数据」把净值补齐，或换一只历史够长的基金"))
    if odd:
        out.append(_c("stg.role", WARN, "位置里挂的基金和这个资产角色不太像", "；".join(odd),
                      "权重照样算得出来，但算的不是你以为的那个策略；确认一下是不是放错了位置"))
    return out


# ------------------------------------------------------------------ 策略目标框架
def backtest_checks() -> list[dict]:
    """CAGR / MDD / 波动 / 通用红线，掉出目标就红。

    读 `docs/data.json`（`py main.py` 生成），不重跑回测 —— doctor 要秒回。
    数据过期时按「最后一次回测的数」判断，生成日期写在 detail 里。
    目标值全部来自 `allweather/targets.py`，本函数只做比对，不存任何阈值。
    """
    from . import targets as TG

    path = Path(__file__).resolve().parent.parent / "docs" / "data.json"
    if not path.exists():
        return [_c("target.file", WARN, "策略目标：没有 docs/data.json",
                   "还没有跑过回测，无从比对", "跑一次 py main.py")]

    data = json.loads(path.read_text(encoding="utf-8"))
    gen = str(data.get("generated_at") or "")[:10].replace("-", "/")
    strategies = data.get("strategies") or {}
    out = []
    for t in TG.STRATEGY_TARGETS:
        entry = strategies.get(t.key)
        if not entry:
            out.append(_c(f"target.{t.label}", WARN, f"{t.label}：data.json 里没有这条策略",
                          "策略改名了？同步 allweather/targets.py 的 key"))
            continue
        rows = TG.evaluate(t, entry)
        miss = [r["metric"] for r in rows if not r["ok"]]
        out.append(_c(
            f"target.{t.label}", BAD if miss else OK,
            f"{t.label}：{'掉出目标 ' + '、'.join(miss) if miss else '全部达标'}",
            "  ".join(r["text"] for r in rows) + (f"｜回测数据 {gen}" if gen else ""),
            "" if not miss else "先分清楚是策略退化还是目标定高了：目标定高改 allweather/targets.py，退化就查策略",
        ))
    return out


# ------------------------------------------------------------------ 汇总
def run(P=None, acct: dict | None = None, blocking_quotes: bool = False,
        error: str | None = None) -> dict:
    """跑全部检查。

    P 算不出来（`error`）时也要把净值/行情那几条跑完 —— 账户页 400 最常见的原因就是
    某只基金净值断档，直接甩一句「回测引擎没返回权重表」，等于把线索丢了。
    """
    acct = acct or {}
    checks: list[dict] = []
    checks += data_checks()
    checks += nav_checks(acct)
    checks += quote_checks(acct, blocking=blocking_quotes)
    checks += strategy_checks(acct)
    checks += backtest_checks()
    if P is not None:
        checks += value_checks(P)
        checks += cache_checks(P)
    elif error:
        checks.append(_c("acct", BAD, f"账户算不出来：{error}",
                         "先看上面几条红项，通常就是同一个原因",
                         "按提示修，或 scripts/doctor.py --fix"))
    bad = [c for c in checks if c["level"] == BAD]
    warn = [c for c in checks if c["level"] == WARN]
    return {"ok": not bad, "bad": len(bad), "warn": len(warn),
            "checks": checks, "asof": f"{P.last:%Y-%m-%d}" if P is not None else None}
