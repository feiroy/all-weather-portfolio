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
        day = float(h.get("day") or 0)
        # 只有「状态说没出 且 金额确实为 0」才算待公布。有的基金状态没置位但金额已经算出来
        # （场内实时价跨日），那时金额是计入总数的 —— 写「待公布」会让明细加总对不上总数。
        if h.get("day_state") and abs(day) < EPS:
            pending += 1
            rows.append({"name": name, "day": None, "pct": None})
            continue
        rows.append({"name": name, "day": day, "pct": h.get("day_pct")})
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
