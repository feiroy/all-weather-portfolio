"""一次性工具：把「基金检索名单」上线前查过的基金尽量补回来。

为什么需要它
------------
`fund_watch`（2026-12-13）上线前，服务端对「用户查过哪只基金」**没有任何记录**：
只有缓存目录里每个代码一个 `{code}.csv`，文件名就是代码，没有来源标记，和账户基金、
内置策略标的混在一起。所以历史只能按**文件写入时间**近似 —— 最近 N 天写过、
又不属于任何账户 / 策略标的的代码，就是当时被查过（或被旧脚本拉过）的。

这一定是近似的：曾经持有后来换掉的、批量脚本拉过的，都会被算进来。
名单只影响「更新数据时顺带补到最新」，多算几只不会错，只是多几次请求。

用法
----
    ./myenv/bin/python scripts/backfill_fund_watch.py                # 默认最近 30 天
    ./myenv/bin/python scripts/backfill_fund_watch.py --days 7       # 只看最近一周
    ./myenv/bin/python scripts/backfill_fund_watch.py --dry-run      # 只打印，不写
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "streamlit_app"))

import pandas as pd  # noqa: E402

from allweather import accounts as AC  # noqa: E402
from allweather import fund_watch as FW  # noqa: E402
from allweather import holdings as HG  # noqa: E402
from allweather.config import ETF_META  # noqa: E402


def _account_codes() -> set[str]:
    out: set[str] = set()
    for rec in AC.list_accounts():
        a = AC.load(rec["id"]) or {}
        out |= {str(t.get("code") or "") for t in (a.get("trades") or [])}
        out |= set(HG.all_codes(a.get("holdings") or {}))
    return out


def _candidates(days: int) -> list[dict]:
    import fund_lookup as FL

    skip = _account_codes() | {m.get("code") for m in ETF_META.values() if m.get("code")}
    skip |= set(FW.codes(include_failed=True))          # 已在名单里的不重复
    cutoff = pd.Timestamp.now().normalize() - pd.Timedelta(days=days)
    rows = []
    for p in FL.NAV_DIR.glob("*.csv"):
        code = p.stem
        if not (code.isdigit() and len(code) == 6) or code in skip:
            continue
        ts = pd.Timestamp.fromtimestamp(p.stat().st_mtime)
        if ts < cutoff:
            continue
        rows.append({"code": code, "last": f"{ts:%Y-%m-%d %H:%M}"})
    rows.sort(key=lambda r: r["last"], reverse=True)
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30, help="只看最近 N 天有写入的缓存（默认 30）")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写名单")
    args = ap.parse_args()

    import fund_lookup as FL
    rows = _candidates(args.days)
    print(f"缓存目录：{FL.NAV_DIR}")
    print(f"候选 {len(rows)} 只（最近 {args.days} 天内写过、非账户 / 非策略标的 / 未在名单）：")
    for r in rows:
        print(f"  {r['code']}  {r['last']}")
    if args.dry_run:
        print("\n--dry-run：没有写入。")
        return 0
    added = FW.seed(rows)
    total = len(FW.load())
    print(f"\n新增 {added} 只，检索池共 {total} 只（查过的全部保留，不淘汰）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
