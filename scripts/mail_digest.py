#!/usr/bin/env python
"""把「周总结 / 月总结」发到邮箱，给定时任务用。

2026-11-23 用户：「每周日给我发一下每周总结，每月最后一天发一下每月总结」。

和每日简报的关系：取数口径、金额格式、涨跌色、卡片排版全部复用 `brief.py`，
这里只多一件每日没有的事 —— **区间**：

- 周：本周一 ~ 周日（周日本身不交易，实际数据到周五）；
- 月：本月 1 日 ~ 月末（最后一天 21:50 发，当天净值已公布）。

三条口径，和页面上量到的一致：

- 区间收益 = 期末累计盈亏 − 期初累计盈亏。累计盈亏本身已经扣掉买入/卖出的本金变化，
  所以相减就是「这段时间赚的」，不会把新投的钱算成收益；
- 区间收益率分母是**期初总资产**，和「今日收益率 = 今日收益 / 昨日总资产」同一个写法；
- 每只基金的「区间」列是该基金自己的价格涨跌（期末价 / 期初价），与持仓份额变化无关；
  「本期」列才是它对账户的金额贡献。

数据日不是区间末日（周日、月末逢周末）时，卡片底部照写「数据截至 X」，
不把周五的净值说成今天的。
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "streamlit_app"))

MAIL_TO = [x.strip() for x in os.environ.get("AW_MAIL_TO", "1004013491@qq.com").split(",") if x.strip()]
EPS = 0.005


def _load(name: str):
    spec = importlib.util.spec_from_file_location(f"aw_{name}", ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cal_span(now, period: str):
    """区间边界（日历口径，与账户数据无关）：周一~周日 / 月首~月末。"""
    import pandas as pd

    if period == "week":
        start = now.normalize() - pd.Timedelta(days=int(now.weekday()))
        return start, start + pd.Timedelta(days=6)
    start = now.normalize().replace(day=1)
    return start, start + pd.offsets.MonthEnd(0)


def _span(P, now, period: str) -> dict:
    """区间 + 基准日。base = 区间开始前最后一个有数据的交易日（账户是新建的就没有）。"""
    start, end = _cal_span(now, period)
    d = P.daily
    if not len(d):
        return {"start": start, "end": end, "asof": now.normalize(), "base": None}
    before = d.index[d.index < start]
    return {"start": start, "end": end, "asof": d.index[-1], "base": before[-1] if len(before) else None}


def _fund_rows(P, held: dict, span: dict, names: dict, cum: dict | None = None) -> tuple[list[dict], int]:
    """每只基金在区间里的金额贡献 + 它自己的价格涨跌 + 它自己的累计。返回 (行, 数据日未出净值的只数)。

    「未出」只按**数据日**那一刻算，不按区间里任何一天：某只基金月中漏一天、后来补上了，
    不该整月都挂着待公布。

    `cum` 是 {代码: (累计金额, 累计收益率)}，来自 `Portfolio.holding()` 的 hold / hold_pct
    （2026-12-01 用户要求明细里也带累计）；区间内已清仓的代码没有这个数，留空显示「—」。
    """
    cum = cum or {}
    asof, base = span["asof"], span["base"]
    d = P.daily
    # 区间内新建的账户没有期初：价格基准退到区间内第一天有数据的交易日
    p0 = base
    if p0 is None:
        inside = d.index[(d.index >= span["start"]) & (d.index <= asof)]
        p0 = inside[0] if len(inside) else None
    amt: dict[str, float] = {}
    traded: set[str] = set()
    for dt, rows in P.by_day.items():
        if dt > asof or (base is not None and dt <= base):
            continue
        for c, (p, _pct, _state, act) in rows.items():
            c = str(c)
            amt[c] = amt.get(c, 0.0) + float(p or 0)
            if act:
                traded.add(c)
    # 数据日没出净值的：金额里那部分是 0，标题下给一行说明，不逐只挂标签
    # （一行 +14.79 旁边写「待公布」自相矛盾）
    pend = 0
    for c, v in (P.by_day.get(asof) or {}).items():
        if v[2] and abs(float(v[0] or 0)) < EPS and str(c) in (set(held) | traded):
            pend += 1
    out = []
    for code in set(held) | set(amt) | traded:
        px0 = P.px_on(code, p0) if p0 is not None else None
        px1 = P.px_on(code, asof)
        chg = ((px1 / px0 - 1) * 100) if (px0 and px1 and px0 > 0) else None
        out.append({"code": code,
                    "name": held.get(code) or names.get(code) or code,
                    "amt": amt.get(code, 0.0),
                    "chg": chg,
                    "cum": cum.get(code, (None, None))[0],
                    "cum_pct": cum.get(code, (None, None))[1]})
    out.sort(key=lambda r: -r["amt"])
    return out, pend


def _acct(P, a: dict, now, period: str, S) -> dict:
    """一个账户在区间内的汇总（数字全部来自 Portfolio，不在这重算）。"""
    span = _span(P, now, period)
    d, asof, base = P.daily, span["asof"], span["base"]
    summ = P.summary()

    held: dict[str, str] = {}
    cum: dict[str, tuple] = {}
    for it in P.items():
        if it.get("dup"):
            continue
        h = P.holding(it)
        if h.get("held"):
            held[str(h.get("code"))] = h.get("name") or str(h.get("code"))
            if h.get("hold") is not None:
                cum[str(h.get("code"))] = (float(h["hold"]), h.get("hold_pct"))

    funds, pend = _fund_rows(P, held, span, P.period().get("funds") or {}, cum)

    new = False
    if len(d) and base is not None:
        gain = float(d.loc[asof, "pnl"]) - float(d.loc[base, "pnl"])
        eq_base = float(d.loc[base, "equity"])
        gain_pct = gain / eq_base * 100 if eq_base > 0 else None
    elif len(d):
        # 区间内新建：没有期初，就按「建仓那天」当起点（那天的累计盈亏本来就是 0），
        # 分母取那天的总资产 —— 和曲线图用的起点完全一致，两个数不会打架
        inside = d.loc[d.index >= span["start"]]
        gain = float(d.loc[asof, "pnl"])
        eq0 = float(inside["equity"].iloc[0]) if len(inside) else 0.0
        gain_pct, new = (gain / eq0 * 100 if eq0 > 0 else None), True
    else:
        gain, gain_pct = 0.0, None

    return {"id": a.get("id") or a.get("name") or "", "name": a.get("name") or a.get("id") or "",
            "strategy": S._strategy_name(a.get("strategy")) if a.get("strategy") else "",
            "gain": gain, "gain_pct": gain_pct, "new": new,
            "pnl": float(summ.get("pnl") or 0), "pnl_pct": summ.get("pnl_pct"),
            "funds": funds, "pend": pend, "span": span}


def _curve(P, span: dict) -> tuple[list, list]:
    """区间内每个交易日的累计收益率（%），期初那一行为基准。

    分母用期初总资产、分子用累计盈亏的变化 —— 和卡片上的「区间收益 / 区间收益率」同一口径，
    所以曲线的末值一定等于卡片上那个百分数（对不上就说明哪里算错了）。
    """
    d = P.daily
    asof, base = span["asof"], span["base"]
    if not len(d):
        return [], []
    d = d.loc[:asof]
    if base is not None:
        seg = d.loc[d.index > base]
        pnl0, eq0 = float(d.loc[base, "pnl"]), float(d.loc[base, "equity"])
    else:                       # 区间内新建：从区间内第一条算起，起点即 0（建仓那天累计盈亏本来就是 0）
        seg = d.loc[d.index >= span["start"]]
        if not len(seg):
            return [], []
        pnl0, eq0 = 0.0, float(seg["equity"].iloc[0])
    if eq0 <= 0 or len(seg) < 2:
        return [], []
    return list(seg.index), [(float(v) - pnl0) / eq0 * 100 for v in seg["pnl"]]


def _range_text(now, period: str) -> str:
    """日期口径见 docs/rules/h5-ui.md：具体日 2026/11/16，月期间 2026年11月。"""
    start, end = _cal_span(now, period)
    return f"{start:%Y/%m/%d} — {end:%Y/%m/%d}" if period == "week" else f"{start:%Y年%-m月}"


def _subject(now, period: str) -> str:
    start, end = _cal_span(now, period)
    return f"{start:%m/%d}—{end:%m/%d}" if period == "week" else f"{start:%Y年%-m月}"


def build_html(now, period: str, *, img_dir=None, save_state: bool = True):
    """整封邮件正文（HTML 卡片，和每日简报同一套版式与色值）。

    返回 (html, images)：images 是 `inline_images` 里那一项（content_id ↔ PNG 路径），
    正文里对应位置写的是 `<img src="$curve_0$">` —— 两边一字不差才会被替换成真图。
    """
    import api.server as S
    from allweather import accounts as AC
    from allweather.mailchart import curve_png

    B = _load("brief")
    kind = "周报" if period == "week" else "月报"
    label = "本周" if period == "week" else "本月"
    ids = [x["id"] for x in AC.list_accounts()]
    cards, images = [], []

    for i, aid in enumerate(ids):
        P, a = S._portfolio(aid)
        row = _acct(P, a, now, period, S)

        tag = (f'<span style="display:inline-block;margin-left:8px;padding:0 8px;border-radius:999px;'
               f'background:{B.BRAND_SOFT};color:{B.BRAND};font-size:11px;line-height:20px;'
               f'vertical-align:2px;">{B._esc(row["strategy"])}</span>') if row["strategy"] else ""
        rows = [f'<tr><td style="padding:18px 20px 6px;font-size:15px;font-weight:600;color:{B.INK};">'
                f'{B._esc(row["name"])}{tag}</td></tr>']
        # 提醒 + 调仓清单：跟在**这个账户**的名字后面、收益数字之前（2026-12-02 用户：
        # 「提醒和调仓方式需要在每个账户前面显示，而不是统一显示在最上面，每月的提醒也需要改」）。
        # 快照仍按周 / 月分开写，「与上期相比」的口径不变。
        rows.append(B.reminder_html(P, aid, scope=period, save_state=save_state,
                                    empty_text="这一期没有要处理的调仓，也没有指标跨越提醒线。"))

        gain_s, pnl_s = B._money(row["gain"]), B._money(row["pnl"])
        st, sp, stack = B._fit_totals(gain_s, pnl_s)
        gc, pc = B._tone(row["gain"]), B._tone(row["pnl"])
        lab = f"font-size:11px;letter-spacing:1px;color:{B.MUTED};"
        hero = (f'<div class="aw-hero" style="margin-top:5px;font-size:{st}px;line-height:1.1;'
                f'font-weight:600;font-family:{B.MONO};color:{gc};overflow-wrap:anywhere;">'
                f'{B._esc(gain_s)}</div>')
        sub = "" if row["gain_pct"] is None else (
            f'<div style="margin-top:5px;font-size:12px;font-family:{B.MONO};color:{gc};">'
            f'{B._esc(B._pct(row["gain_pct"]))}</div>')
        if row["new"]:
            sub += (f'<div style="margin-top:5px;font-size:11px;color:{B.MUTED};">'
                    f'区间内新建，按成立以来计</div>')
        pnl_block = (f'<div style="margin-top:9px;font-size:{sp}px;line-height:1.2;font-weight:600;'
                     f'font-family:{B.MONO};color:{pc};overflow-wrap:anywhere;">{B._esc(pnl_s)}</div>'
                     f'<div style="margin-top:4px;font-size:11px;font-family:{B.MONO};color:{pc};">'
                     f'{B._esc(B._pct(row["pnl_pct"]))}</div>')

        if stack:
            rows.append(f'<tr><td style="padding:8px 20px 0;"><div style="{lab}">{label}收益</div>'
                        f'{hero}{sub}<div style="margin-top:12px;"><div style="{lab}">累计收益</div>'
                        f'{pnl_block}</div></td></tr>')
        else:
            rows.append(f'<tr><td style="padding:8px 20px 0;">'
                        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">'
                        f'<tr><td valign="top"><div style="{lab}">{label}收益</div>{hero}{sub}</td>'
                        f'<td align="right" valign="top"><div style="{lab}">累计收益</div>'
                        f'{pnl_block}</td></tr></table></td></tr>')

        if row["pend"]:
            rows.append(f'<tr><td style="padding:10px 20px 0;font-size:11px;line-height:1.6;'
                        f'color:{B.MUTED};">数据日有 {row["pend"]} 只净值未出，{label}收益只含已公布部分'
                        f"</td></tr>")

        # 区间曲线：正文里只放占位符，真图走 inline_images（邮件客户端不执行 JS，只能内嵌图片）
        if img_dir is not None:
            dates, pct = _curve(P, row["span"])
            png = curve_png(dates, pct, Path(img_dir) / f"curve_{i}.png") if len(pct) >= 2 else None
            if png is not None:
                cid = f"$curve_{i}$"
                images.append({"content_id": cid, "file_path": str(png)})
                rows.append(f'<tr><td style="padding:14px 20px 2px;">'
                            f'<img src="{cid}" width="520" alt="{label}收益曲线" '
                            f'style="display:block;width:100%;max-width:520px;height:auto;border:0;">'
                            f"</td></tr>")

        if row["funds"]:
            # 四列：本期（这段时间赚的）／区间（这只自己的价格涨跌）／累计（成立到今天的持有收益）。
            # 2026-12-01 用户：「明细表每只基金加累计」—— 累计金额与累计收益率都要有。
            th = f"padding:0 0 6px;font-size:11px;color:{B.MUTED};letter-spacing:.5px;"
            trs = ['<tr class="aw-thead">'
                   f'<td style="{th}">基金</td>'
                   f'<td align="right" width="76" style="{th}">{label}</td>'
                   f'<td align="right" width="50" style="{th}">区间</td>'
                   f'<td align="right" width="80" style="{th}">累计</td></tr>']
            for r in row["funds"]:
                cell = f"padding:9px 0;border-top:1px solid {B.HAIR};"
                ncell = f"{cell}padding-left:7px;"   # 四列挤在一起，数字之间要留缝
                code_line = (f'<div style="margin-top:1px;font-size:11px;font-family:{B.MONO};'
                             f'color:{B.MUTED};line-height:1.3;">{B._esc(r["code"])}</div>')
                amt_s = f"{r['amt']:+,.2f}"
                chg_s = "—" if r["chg"] is None else f"{r['chg']:+.2f}%"
                if r.get("cum") is None:
                    cum_cell = (f'<td align="right" width="80" style="{ncell}vertical-align:top;'
                                f'font-size:12px;color:{B.MUTED};">—</td>')
                else:
                    cum_cell = (f'<td align="right" width="80" style="{ncell}vertical-align:top;">'
                                f'<div style="font-family:{B.MONO};font-size:12px;line-height:1.25;'
                                f'color:{B._tone(r["cum"])};overflow-wrap:anywhere;">'
                                f'{B._esc(f"{r["cum"]:+,.2f}")}</div>'
                                f'<div style="margin-top:1px;font-family:{B.MONO};font-size:11px;'
                                f'line-height:1.25;color:{B._tone(r.get("cum_pct"))};">'
                                f'{B._esc("—" if r.get("cum_pct") is None else f"{r["cum_pct"]:+.2f}%")}</div></td>')
                trs.append("<tr>"
                           f'<td style="{cell}"><div style="font-size:13px;color:{B.SUB};line-height:1.45;">'
                           f'{B._esc(r["name"])}</div>{code_line}</td>'
                           f'<td align="right" width="76" style="{ncell}font-family:{B.MONO};font-size:12px;'
                           f'color:{B._tone(r["amt"])};vertical-align:top;overflow-wrap:anywhere;">'
                           f'{B._esc(amt_s)}</td>'
                           f'<td align="right" width="50" style="{ncell}font-family:{B.MONO};font-size:11px;'
                           f'color:{B._tone(r["chg"])};vertical-align:top;">{B._esc(chg_s)}</td>'
                           f"{cum_cell}"
                           "</tr>")
            rows.append(f'<tr><td style="padding:14px 20px 4px;">'
                        f'<table role="presentation" class="aw-funds" width="100%" cellpadding="0" '
                        f'cellspacing="0" border="0" style="border-collapse:collapse;">'
                        f'{"".join(trs)}</table></td></tr>')

        # 数据日不是区间末日就如实写（周日、月末逢周末都会这样）
        rows.append(f'<tr><td style="padding:0 20px 16px;font-size:11px;color:{B.MUTED};">'
                    f'数据截至 {row["span"]["asof"]:%Y/%m/%d}</td></tr>')
        cards.append(f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
                     f'style="{B.CARD_BOX}">{"".join(rows)}</table>')

    head = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="max-width:560px;margin:0 auto;font-family:{B.SANS};">'
            '<tr><td style="padding:2px 0 14px 4px;">'
            f'<div style="font-size:11px;letter-spacing:3px;color:{B.SUB};">收益{kind}</div>'
            f'<div style="margin-top:6px;font-size:24px;font-weight:600;font-family:{B.MONO};'
            f'color:{B.INK};">{_range_text(now, period)}</div></td></tr></table>')
    if not cards:
        body = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
                f'style="{B.CARD_BOX}"><tr><td style="padding:22px 20px;font-size:13px;color:{B.SUB};">'
                f"还没有账户。</td></tr></table>")
    else:
        spacer = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
                  'style="max-width:560px;margin:0 auto;"><tr><td style="height:16px;line-height:16px;'
                  'font-size:0;">&nbsp;</td></tr></table>')
        body = spacer.join(cards)
    return (f'<div style="background:{B.PAGE};padding:26px 14px;">{head}{body}</div>', images)


def build_text(now, period: str) -> str:
    """纯文本兜底（`--text` / 邮件之外的排查用），一个账户一段。不写提醒快照。"""
    import api.server as S
    from allweather import accounts as AC, reminders as RM

    kind = "周报" if period == "week" else "月报"
    label = "本周" if period == "week" else "本月"
    B = _load("brief")
    out = [f"【收益{kind}】{_range_text(now, period)}"]
    for a in AC.list_accounts():
        P, _ = S._portfolio(a["id"])
        row = _acct(P, a, now, period, S)
        rem = RM.check(P, a["id"], save_state=False, scope=period)
        out.append(f"▍{row['name']}" + (f" · {row['strategy']}" if row["strategy"] else ""))
        for x in rem["action"]:
            out.append(f"！{x['text']}")
        if rem["action"]:
            for o in B._order_rows(P)[:8]:
                out.append(f"　{o['side']} {o['name']}（{o['code']}）"
                           f"{o['qty']:,.2f} {o['unit']} ≈ ¥{o['amt']:,.2f}")
        for x in rem["watch"]:
            out.append(f"　· {x['text']}")
        d = rem["diff"]
        if not d.get("first") and (d["new"] or d["gone"] or d["moved"]):
            out.append(f"　与上期相比：新增 {len(d['new'])}、解除 {len(d['gone'])}、"
                       f"变化 {len(d['moved'])}")
        pct = "" if row["gain_pct"] is None else f"（{row['gain_pct']:+.2f}%）"
        out.append(f"{label} {row['gain']:+,.2f}{pct}" + ("　区间内新建，按成立以来计" if row["new"] else ""))
        if row["pend"]:
            out.append(f"数据日有 {row['pend']} 只净值未出，{label}收益只含已公布部分")
        out.append(f"累计 {row['pnl']:+,.2f}（{row['pnl_pct']:+.2f}%）")
        for r in row["funds"]:
            chg = "—" if r["chg"] is None else f"{r['chg']:+.2f}%"
            cum = "" if r.get("cum") is None else (
                f"　累计 {r['cum']:+,.2f}"
                + ("" if r.get("cum_pct") is None else f"（{r['cum_pct']:+.2f}%）"))
            out.append(f"　{r['name']} {r['amt']:+,.2f}　{chg}{cum}")
        out.append(f"　数据截至 {row['span']['asof']:%Y/%m/%d}")
        out.append("")
    return "\n".join(out)


def _refresh(now) -> str:
    """交易日才补数据（周末补不到东西，白跑）。复用 mail_brief 的同一个 `_do_update()`。"""
    if now.weekday() >= 5:
        return "今天是周末，跳过取数"
    MB = _load("mail_brief")
    return MB._refresh(now)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把周报 / 月报发到邮箱")
    ap.add_argument("--period", choices=("week", "month"), required=True)
    ap.add_argument("--no-refresh", action="store_true", help="不先补数据（默认交易日会补一次）")
    ap.add_argument("--dry-run", action="store_true", help="只打印正文，不发邮件、不补数据")
    ap.add_argument("--text", action="store_true", help="打印纯文本版")
    ap.add_argument("--force", action="store_true", help="月报不再校验「今天是不是月末」")
    args = ap.parse_args(argv)

    import pandas as pd

    now = pd.Timestamp.now()
    # 月报的定时任务在 28/29/30/31 都会触发（每月天数不定），这里自己认「最后一天」。
    if args.period == "month" and not args.force:
        if now.day != (now + pd.offsets.MonthEnd(0)).day:
            print(f"今天不是月末（{now:%m/%d}），月报不发")
            return 0

    if not args.no_refresh and not args.dry_run:
        try:
            print(_refresh(now), file=sys.stderr)
        except Exception as e:  # noqa: BLE001  补数据失败不该连邮件一起吞掉
            print(f"检查数据日失败（{str(e)[:100]}），按现有数据发", file=sys.stderr)

    if args.text:
        print(build_text(now, args.period))
        return 0

    # 曲线 PNG 落在临时目录里：正文只引用占位符，真图在发送时作为 inline_images 上传，
    # 发完就连目录一起删（这些图没有留存价值，留下只会让 /tmp 越来越乱）
    img_dir = Path(tempfile.mkdtemp(prefix="aw_digest_", dir="/private/tmp" if Path("/private/tmp").exists() else None))
    try:
        body, images = build_html(now, args.period, img_dir=img_dir, save_state=not args.dry_run)
        subject = f"收益{'周报' if args.period == 'week' else '月报'} {_subject(now, args.period)}"
        if args.dry_run:
            # 预览要能看见图：把占位符换成真的本地路径（正式发送时才由 inline_images 替换）
            prev = body
            for j, im in enumerate(images):
                keep = Path(f"/private/tmp/aw_digest_preview_{j}.png")
                shutil.copyfile(im["file_path"], keep)
                prev = prev.replace(f'src="{im["content_id"]}"', f'src="{keep}"')
            Path("/private/tmp/aw_digest_preview.html").write_text(prev, encoding="utf-8")
            print(f"{subject}\n（正文 {len(body)} 字节，{len(images)} 张曲线图；"
                  f"预览见 /private/tmp/aw_digest_preview.html）")
            return 0

        # 正文文件必须落在 CLI 允许的目录（项目目录或 /private/tmp），否则报 893006
        base = Path("/private/tmp") if Path("/private/tmp").exists() else ROOT
        with tempfile.NamedTemporaryFile("w", suffix=".html", delete=False, encoding="utf-8", dir=base) as f:
            f.write(body)
            path = f.name
        try:
            payload = {"to": {"emails": MAIL_TO}, "subject": subject,
                       "file_path": path, "content_type": "html"}
            if images:
                payload["inline_images"] = images
            r = subprocess.run(["wecom-cli", "mail", "send", "--json",
                                json.dumps(payload, ensure_ascii=False)],
                               capture_output=True, text=True)
            out, err = (r.stdout or "").strip(), (r.stderr or "").strip()
            # CLI 会 exit 0 却回一段错误 JSON，所以内容里出现 "code" 也判失败（同 mail_brief.py）
            if r.returncode != 0 or '"code"' in out:
                print(f"发送失败：{err or out[-400:]}")
                return 1
            print(f"已发送「{subject}」→ {', '.join(MAIL_TO)}")
            return 0
        finally:
            Path(path).unlink(missing_ok=True)
    finally:
        shutil.rmtree(img_dir, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
