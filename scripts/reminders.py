#!/usr/bin/env python
"""看一眼现在的提醒（需要调仓 / 关注指标），改代码或排查时不用等周报。

周报月报里那段「提醒」用的就是这里调用的 `allweather/reminders.py`，
所以打印出来的内容、阈值和邮件里完全一致。

用法：
    ./myenv/bin/python scripts/reminders.py            # 只看，不写快照
    ./myenv/bin/python scripts/reminders.py --save     # 保存快照（会改变下次「与上期相比」的基准）
    ./myenv/bin/python scripts/reminders.py --scope week
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(1, str(ROOT / "streamlit_app"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="打印当前提醒")
    ap.add_argument("--save", action="store_true", help="写入快照（默认不写，避免打乱「与上期相比」）")
    ap.add_argument("--scope", default="", help="快照分区：week / month / 空（默认共享一份）")
    args = ap.parse_args(argv)

    import api.server as S
    from allweather import accounts as AC, reminders as RM

    for a in AC.list_accounts():
        P, _ = S._portfolio(a["id"])
        r = RM.check(P, a["id"], save_state=args.save, scope=args.scope)
        print(f"▍{a.get('name') or a['id']}（状态 {r['kind']}，数据 {r['asof']}）")
        for x in r["action"]:
            print(f"  ● {x['text']}")
        for x in r["watch"]:
            print(f"    {'新 ' if x['new'] else '· '}{x['text']}")
        d = r["diff"]
        if d.get("first"):
            print("    （首次记录，下次开始对比）")
        elif d["new"] or d["gone"] or d["moved"]:
            for t in d["moved"]:
                print(f"    ↕ {t}")
            for t in d["new"]:
                print(f"    ＋ {t}")
            for t in d["gone"]:
                print(f"    － {t}")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
