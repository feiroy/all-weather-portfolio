#!/usr/bin/env python
"""每天收盘后的收益简报：按账户分开，各自报今天赚了多少、每只各多少、累计多少。

用户 2026-11-19：

    workbuddy 每天给我发的消息改成当天的收益，每一个基金的收益和总收益，
    以及累计收益都给推过来，不要说更新了数据
    分账号展示，不要混在一块展示，并且能优化下展示吗，不好看

所以这里不出现「更新」「快照」「覆盖」这类运维词，也**不把多个账户的持仓揉在一起** ——
一个账户一段，段内先总后细。纯文本没有颜色，涨跌靠 ▲ / ▼ 区分（手机上一眼能扫）。

三条硬约束：

- **净值没出就直说「今天的净值还没出来」**，绝不拿昨天的数字顶今天（见 docs/rules/h5-ui.md）；
- **只读本地文件，不联网、不需要 H5 服务在跑** —— 和页面共用 `Portfolio`，
  三个数（今日 / 每只 / 累计）和页面上是同一份算法；
- **明细加总必须等于「今日」**：状态说没出、金额却已算出来的（场内实时价跨日）要照常显示。
"""
from __future__ import annotations

import html as _html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "streamlit_app"))   # fund_lookup 在这里

import pandas as pd  # noqa: E402

from allweather import accounts as AC  # noqa: E402

EPS = 0.005          # 小于半分钱就算平，别写成 +0.00 让人以为漏了


def _server():
    """借接口层的 `_portfolio` / `_strategy_name`：口径和页面完全一致，不在这重写。"""
    import api.server as S
    return S


def _money(v: float) -> str:
    """+1,234.56 / -89.10：带符号 + 千分位。"""
    return f"{v:+,.2f}"


def _pct(v) -> str:
    return "—" if v is None else f"{float(v):+.2f}%"


def _mark(day: float) -> str:
    """纯文本没有红绿，用箭头替代涨跌色（企业微信里一眼能扫）。"""
    if day > EPS:
        return "▲"
    if day < -EPS:
        return "▼"
    return "·"


def _fund_rows(P) -> tuple[list[dict], int]:
    """每只持仓的结构化数据，按今日盈亏从高到低。返回 (行, 待公布只数)。

    文本版和邮件版都从这里拿数据，避免两份取数逻辑各算一遍。
    """
    rows: list[dict] = []
    pending = 0
    for it in P.items():
        if it.get("dup"):                 # 同一只基金挂多个位置时只报一次，否则金额会重复
            continue
        h = P.holding(it)
        if not h.get("held"):
            continue
        name = h.get("name") or h.get("code")
        code = h.get("code") or it.get("code") or ""
        day = float(h.get("day") or 0)
        # 只有「状态说没出 且 金额确实为 0」才算待公布。有的基金状态没置位但金额已经算出来
        # （场内实时价跨日），那时金额是计入总数的 —— 写「待公布」会让明细加总对不上总数。
        if h.get("day_state") and abs(day) < EPS:
            pending += 1
            rows.append({"name": name, "code": code, "day": None, "pct": None})
            continue
        rows.append({"name": name, "code": code, "day": day, "pct": h.get("day_pct")})
    rows.sort(key=lambda r: (r["day"] is None, -(r["day"] or 0)))
    return rows, pending


def _fund_lines(P) -> tuple[list[str], int]:
    """企业微信纯文本用：每只一行，带 ▲/▼ 和全角缩进。"""
    rows, pending = _fund_rows(P)
    out = []
    for r in rows:
        if r["day"] is None:
            out.append(f"　· {r['name']} 待公布")
        else:
            out.append(f"　{_mark(r['day'])} {r['name']} {_money(r['day'])}（{_pct(r['pct'])}）")
    return out, pending


def _acct_block(S, aid: str, now: pd.Timestamp) -> str:
    """一个账户一段。段内固定「标题 → 今日 → 累计 → 明细」，账户之间靠 ▍ 和空行分开。"""
    P, a = S._portfolio(aid)
    summ = P.summary()
    title = f"▍{a.get('name') or aid}" + (f" · {S._strategy_name(a.get('strategy'))}" if a.get("strategy") else "")
    asof = str(summ.get("asof") or "")

    # 数据日不是今天就到此为止：报昨天的数字正是在撒谎（2026-11-19 用户要求）
    if asof != f"{now:%Y-%m-%d}":
        return "\n".join([title, f"今天的净值还没出来（最新 {asof[5:].replace('-', '/')}），21:00 后公布"])

    lines, pending = _fund_lines(P)
    if summ.get("today_state") == "待更新":
        today = f"今日 待公布（{pending or summ.get('today_pending') or 0} 只净值未出）"
    else:
        today = f"今日 {_money(summ['today'])}（{_pct(summ['today_pct'])}）"
        if pending:
            today += f" · {pending} 只未出"
    out = [title, today, f"累计 {_money(summ['pnl'])}（{_pct(summ['pnl_pct'])}）"]
    if lines:
        out += ["", *lines]
    return "\n".join(out)


def _acct_block_mail(S, aid: str, now: pd.Timestamp) -> str:
    """邮件版一段：Markdown 表格，比纯文本更容易扫（邮件客户端都能渲染）。"""
    P, a = S._portfolio(aid)
    summ = P.summary()
    stg = f" · {S._strategy_name(a.get('strategy'))}" if a.get("strategy") else ""
    title = f"## {a.get('name') or aid}{stg}"
    asof = str(summ.get("asof") or "")
    if asof != f"{now:%Y-%m-%d}":
        return f"{title}\n\n今天的净值还没出来（最新 {asof[5:].replace('-', '/')}），21:00 后公布。"

    rows, pending = _fund_rows(P)
    if summ.get("today_state") == "待更新":
        today = f"待公布（{pending or summ.get('today_pending') or 0} 只未出）"
    else:
        today = f"**{_money(summ['today'])}**（{_pct(summ['today_pct'])}）"
        if pending:
            today += f" · {pending} 只未出"
    out = [title, "", "| 今日收益 | 累计收益 |", "|---|---|",
           f"| {today} | **{_money(summ['pnl'])}**（{_pct(summ['pnl_pct'])}） |"]
    if rows:
        out += ["", "| 基金 | 今日收益 | 涨跌 |", "|---|---:|---:|"]
        for r in rows:
            if r["day"] is None:
                out.append(f"| {r['name']} | 待公布 | — |")
            else:
                out.append(f"| {r['name']} | {_money(r['day'])} | {_pct(r['pct'])} |")
    return "\n".join(out)


def build_mail(now: pd.Timestamp | None = None) -> str:
    """整封邮件的 Markdown 正文：标题 + 每个账户一张表。"""
    now = now or pd.Timestamp.now()
    S = _server()
    ids = [x["id"] for x in AC.list_accounts()]
    head = f"# 收益简报 · {now:%Y年%-m月%-d日}"
    if not ids:
        return f"{head}\n\n还没有账户。"
    return "\n\n".join([head] + [_acct_block_mail(S, aid, now) for aid in ids]) + "\n"


# ── 邮件 HTML 版 ─────────────────────────────────────────────────────────────
# 色值照抄 web/src/style.css 的 token（--up / --down / --ink / --sub / --muted / --line），
# 邮件和页面才是同一套观感；涨红跌绿这条也一样，别在邮件里另起一套。
UP, DOWN, FLAT = "#C52828", "#16703B", "#6B7280"
INK, SUB = "#111827", "#4B5563"
# 小字（标签 / 代码 / 待公布 / 未出只数）不能再用 --muted #9CA3AF：它在白底只有 2.54:1，
# 11px 下基本糊成一片。改成 FLAT 同一个中性灰 #6B7280（4.83:1），量过再写。
MUTED = "#6B7280"
LINE, HAIR, BRAND, BRAND_SOFT, PAGE = "#EEF0F3", "#F3F4F6", "#1E40AF", "#EEF2FF", "#F5F6F8"
# 卡片边缘：LINE #EEF0F3 对页面底只有 1.06:1，手机上卡片边界等于没有；
# #DDE1E6 对页面底 1.21、对白 1.31，刚好能看出轮廓又不抢内容。
EDGE = "#DDE1E6"
MONO = "'SF Mono',ui-monospace,Menlo,Consolas,monospace"
SANS = "-apple-system,BlinkMacSystemFont,'PingFang SC','Noto Sans SC','Microsoft YaHei',sans-serif"
CARD_BOX = (f"max-width:560px;margin:0 auto;background:#fff;border:1px solid {EDGE};"
            f"border-radius:14px;border-collapse:separate;font-family:{SANS};")


def _esc(v) -> str:
    """基金名里可能带 & < 之类，一律转义再用。"""
    return _html.escape("" if v is None else str(v), quote=True)


def _tone(v) -> str:
    """涨红跌绿，平盘灰（与 H5 的 --up / --down 是同一对色值）。"""
    if v is None:
        return MUTED
    if v > EPS:
        return UP
    if v < -EPS:
        return DOWN
    return FLAT


def _short(iso: str) -> str:
    """2026-11-18 → 11/18，和文本版口径一致。"""
    return iso[5:].replace("-", "/") if len(iso) >= 10 else iso


MONO_W = 0.62   # 等宽字体里数字/符号的字宽 ≈ 0.62em，用来估一行数字占多宽
# 按最窄的 320 视口算可用宽度：320 − 页面留白 28 − 边框 2 − 卡片内边距 40 = 250。
# 之前按 300 算（对应 375），在 320 上稍长一点的数字就会溢出；宁可 375 上偶尔早换行，
# 也不能在小屏上把数字裁掉 —— 邮箱里裁掉等于没有这个数。
NARROW = 250


def _text_w(s: str, size: int) -> float:
    """粗估这段字在 size 字号下有多宽：数字/符号按 0.62em，中文按 1em。"""
    return sum(size if ord(c) > 0x2E80 else size * MONO_W for c in s)


def _fit_totals(today_s: str, pnl_s: str) -> tuple[int, int, bool]:
    """两个总数并排时各用多大字号；挤不下就退成上下两行（第三位 True）。

    2026-11-19 用户问「收益大的时候会不会今日和累计重在一起」—— 实测百万级时
    累计会被挤出卡片右边。所以这里按字符数估宽度：先缩字号，缩到底还挤就换行，
    绝不让两个数撞在一起。缩到 24px 以下就不缩了 —— 再小「今日」就不像主角了。
    """
    for st, sp in ((30, 19), (27, 17), (24, 15)):
        if _text_w(today_s, st) + _text_w(pnl_s, sp) + 26 <= NARROW:
            return st, sp, False
    st = next((s for s in (26, 24, 22, 20, 18) if _text_w(today_s, s) <= NARROW), 16)
    sp = next((s for s in (18, 17, 16, 15, 14) if _text_w(pnl_s, s) <= NARROW), 13)
    return st, sp, True


def _fund_table_html(funds: list[dict]) -> str:
    """明细表：名字占满左边，金额和涨跌靠右等宽对齐，手机上竖着扫得下来。"""
    th = f"padding:0 0 6px;font-size:11px;color:{MUTED};letter-spacing:.5px;"
    trs = ['<tr class="aw-thead">'
           f'<td style="{th}">基金</td>'
           f'<td align="right" style="{th}">今日</td>'
           f'<td align="right" width="64" style="{th}">涨跌</td>'
           "</tr>"]
    for r in funds:
        cell = f"padding:9px 0;border-top:1px solid {HAIR};"
        code = _esc(r.get("code") or "")
        code_line = (f'<div style="margin-top:1px;font-size:11px;font-family:{MONO};'
                     f'color:{MUTED};line-height:1.3;">{code}</div>') if code else ""
        if r["day"] is None:
            trs.append("<tr>"
                       f'<td style="{cell}"><div style="font-size:13px;color:{MUTED};line-height:1.45;">'
                       f'{_esc(r["name"])}</div>{code_line}</td>'
                       f'<td align="right" colspan="2" style="{cell}font-size:12px;color:{MUTED};">待公布</td>'
                       "</tr>")
            continue
        c = _tone(r["day"])
        amt, pct = _esc(_money(r["day"])), _esc(_pct(r["pct"]))
        trs.append("<tr>"
                   f'<td style="{cell}"><div style="font-size:13px;color:{SUB};line-height:1.45;">'
                   f'{_esc(r["name"])}</div>{code_line}</td>'
                   f'<td align="right" style="{cell}font-family:{MONO};font-size:13px;color:{c};'
                   f'overflow-wrap:anywhere;vertical-align:top;">{amt}</td>'
                   f'<td align="right" style="{cell}font-family:{MONO};font-size:12px;color:{c};'
                   f'overflow-wrap:anywhere;vertical-align:top;">{pct}</td>'
                   "</tr>")
    return ('<table role="presentation" class="aw-funds" width="100%" cellpadding="0" '
            f'cellspacing="0" border="0" style="border-collapse:collapse;">{"".join(trs)}</table>')


def _acct_card_html(S, aid: str, now: pd.Timestamp) -> str:
    """一个账户一张白卡：名字+策略标签 → 今日（主角）+累计（次角）并排 → 每只明细。"""
    P, a = S._portfolio(aid)
    summ = P.summary()
    name = _esc(a.get("name") or aid)
    stg = a.get("strategy")
    tag = ""
    if stg:
        tag_name = _esc(S._strategy_name(stg))
        tag = (f'<span style="display:inline-block;margin-left:8px;padding:0 8px;'
               f'border-radius:999px;background:{BRAND_SOFT};color:{BRAND};font-size:11px;'
               f'line-height:20px;vertical-align:2px;">{tag_name}</span>')
    rows = [f'<tr><td style="padding:18px 20px 6px;font-size:15px;font-weight:600;color:{INK};">'
            f"{name}{tag}</td></tr>"]

    asof = str(summ.get("asof") or "")
    if asof != f"{now:%Y-%m-%d}":
        # 净值没出就直说，不摆一张全是旧数的表（同一天已被纠正两次）
        rows.append(f'<tr><td style="padding:6px 20px 20px;font-size:13px;line-height:1.75;'
                    f'color:{SUB};">今天的净值还没出来'
                    f'<span style="color:{MUTED}">（最新 {_short(asof)}）</span>，21:00 后公布'
                    f"</td></tr>")
    else:
        funds, pending = _fund_rows(P)

        # 今日是主角、累计是次角，两个总数都摆在卡片顶部（2026-11-19 用户：
        # 「今日是主角，累计是次角，都很重要，都需要放前面」）—— 并排而不是堆叠，
        # 免得两个总数纵向各占一层、中间再夹分隔线，把明细压到很下面。
        pnl = float(summ.get("pnl") or 0)
        pc = _tone(pnl)
        pnl_s = _money(pnl)
        pnl_txt, pnl_pct_txt = _esc(pnl_s), _esc(_pct(summ.get("pnl_pct")))
        if summ.get("today_state") == "待更新":
            cnt = pending or summ.get("today_pending") or 0
            today_s, tc, tail = "待公布", MUTED, ""
            sub = f'<div style="margin-top:5px;font-size:12px;color:{MUTED};">{cnt} 只净值未出</div>'
        else:
            today = float(summ.get("today") or 0)
            today_s, tc = _money(today), _tone(today)
            tail = (f'<span style="font-family:{SANS};font-size:11px;color:{MUTED};">'
                    f'　· {pending} 只未出</span>') if pending else ""
            sub = (f'<div style="margin-top:5px;font-size:12px;font-family:{MONO};color:{tc};">'
                   f'{_esc(_pct(summ.get("today_pct")))}{tail}</div>')

        # 金额一大就按长度缩字号，缩到底还挤就改成上下两行（用户 2026-11-19 问会不会撞一起）
        st, sp, stack = _fit_totals(today_s, pnl_s)
        hero = (f'<div class="aw-hero" style="margin-top:5px;font-size:{st}px;line-height:1.1;'
                f'font-weight:600;font-family:{MONO};color:{tc};'
                f'overflow-wrap:anywhere;">{_esc(today_s)}</div>')
        lab = f"font-size:11px;letter-spacing:1px;color:{MUTED};"
        if stack:
            # 换成上下两行时，累计也用「标签在上、数字在下」，和今日一样对左，
            # 涨跌幅跟在数字后面 —— 千万级也不会被挤成孤立的一行。
            rows.append(
                f'<tr><td style="padding:8px 20px 0;">'
                f'<div style="{lab}">今日收益</div>{hero}{sub}'
                f'<div style="margin-top:12px;"><div style="{lab}">累计收益</div>'
                f'<div style="margin-top:5px;font-size:{sp}px;line-height:1.2;font-weight:600;'
                f'font-family:{MONO};color:{pc};overflow-wrap:anywhere;">{pnl_txt}'
                f'<span style="margin-left:4px;font-size:12px;font-weight:400;">'
                f'（{pnl_pct_txt}）</span></div></div></td></tr>')
        else:
            rows.append(
                f'<tr><td style="padding:8px 20px 0;">'
                f'<table role="presentation" class="aw-totals" width="100%" cellpadding="0" '
                f'cellspacing="0" border="0"><tr>'
                f'<td valign="top"><div style="{lab}">今日收益</div>{hero}{sub}</td>'
                f'<td align="right" valign="top"><div style="{lab}">累计收益</div>'
                f'<div style="margin-top:9px;font-size:{sp}px;line-height:1.2;font-weight:600;'
                f'font-family:{MONO};color:{pc};overflow-wrap:anywhere;">{pnl_txt}</div>'
                f'<div style="margin-top:4px;font-size:11px;font-family:{MONO};color:{pc};">'
                f'{pnl_pct_txt}</div></td>'
                f'</tr></table></td></tr>')

        if funds:
            rows.append(f'<tr><td style="padding:14px 20px;">{_fund_table_html(funds)}</td></tr>')
        else:
            rows.append('<tr><td style="padding:0 20px 18px;font-size:0;line-height:0;">&nbsp;</td></tr>')

    return (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="{CARD_BOX}">{"".join(rows)}</table>')


def build_mail_html(now: pd.Timestamp | None = None) -> str:
    """整封邮件的 HTML 正文：浅灰底 + 每个账户一张白卡，涨跌带颜色。

    正文只用行内样式、只用 table 排版 —— 有些客户端会剥掉 <style>，也不认 flex/grid。
    顶部那段 <style> 只是增强：窄屏把两个总数从并排改成上下两行。被剥掉也不影响读，
    行内字号本身已按 320 视口的可用宽度算过（见 NARROW）。
    """
    now = now or pd.Timestamp.now()
    S = _server()
    ids = [x["id"] for x in AC.list_accounts()]
    # ≤320 时两栏再也挤不下，硬放会把数字断成竖条（2026-11-19 实测 187px 就是这样）；
    # ≤250（手机 200% 缩放）再缩一档字号，并把明细表摊成每行一块，别把金额挤成竖排。
    narrow = ('<style>@media only screen and (max-width:320px){'
              '.aw-totals,.aw-totals tbody,.aw-totals tr,.aw-totals td{'
              'display:block!important;width:auto!important;}'
              '.aw-totals td{text-align:left!important;}'
              '.aw-totals td+td{margin-top:12px;}}'
              '@media only screen and (max-width:250px){'
              '.aw-hero{font-size:20px!important;}'
              '.aw-funds,.aw-funds tbody,.aw-funds tr,.aw-funds td{'
              'display:block!important;width:auto!important;}'
              '.aw-funds td{text-align:left!important;}'
              '.aw-funds tr.aw-thead{display:none!important;}}'
              '</style>')
    head = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" '
            f'style="max-width:560px;margin:0 auto;font-family:{SANS};">'
            '<tr><td style="padding:2px 0 14px 4px;">'
            f'<div style="font-size:11px;letter-spacing:3px;color:{SUB};">收益简报</div>'
            f'<div style="margin-top:6px;font-size:24px;font-weight:600;font-family:{MONO};'
            f'color:{INK};">{now:%Y/%m/%d}</div></td></tr></table>')
    if not ids:
        body = (f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                f'border="0" style="{CARD_BOX}"><tr><td style="padding:22px 20px;font-size:13px;'
                f'color:{SUB};">还没有账户。</td></tr></table>')
    else:
        spacer = ('<table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
                  'border="0" style="max-width:560px;margin:0 auto;"><tr><td style="height:16px;'
                  'line-height:16px;font-size:0;">&nbsp;</td></tr></table>')
        body = spacer.join(_acct_card_html(S, aid, now) for aid in ids)
    return f'{narrow}<div style="background:{PAGE};padding:26px 14px;">{head}{body}</div>'


def build(now: pd.Timestamp | None = None) -> str:
    """全部账户，按账户列表顺序（实盘通常在前）。一个账户一段，不混排。"""
    now = now or pd.Timestamp.now()
    S = _server()
    ids = [x["id"] for x in AC.list_accounts()]
    head = f"【收益简报】{now:%m/%d}"
    if not ids:
        return f"{head}\n还没有账户"
    if len(ids) == 1:
        return f"{head}\n\n{_acct_block(S, ids[0], now)}"
    blocks = [_acct_block(S, aid, now) for aid in ids]
    return f"{head}\n\n" + "\n\n".join(blocks)


def main() -> int:
    # `brief.py --mail` 输出邮件正文（Markdown），给 scripts/mail_brief.py 用
    if len(sys.argv) > 1 and sys.argv[1] == "--mail":
        print(build_mail())
        return 0
    # 保留单账户用法：`brief.py sim-c01062` 只打那一个账户，方便手动排查
    if len(sys.argv) > 1:
        S = _server()
        print(_acct_block(S, sys.argv[1], pd.Timestamp.now()))
    else:
        print(build())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
