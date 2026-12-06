#!/usr/bin/env python
"""服务运行态检查：常驻的接口进程有没有跟上磁盘数据。

和体检（scripts/doctor.py）分工不同，不要混在一起：

    体检 scripts/doctor.py       账户/数据的「数字对不对」——净值停在哪天、口径自洽、折溢价。
                                 看的人是用账户的人；红了就是页面上的数可能不对。
    本脚本 runtime_check.py      代码/进程的「跑得对不对」——常驻进程里的缓存失效没有。
                                 看的人是改代码的人；红了是进程该重启，账户数字本身没错。

2026-11-24 的事故正好落在后者：uvicorn 常驻，`allweather.data` 的 `lru_cache` 不会自己失效，
磁盘行情已到 11-24，进程还拿着 11-23 启动那天的 11-20。体检当晚全绿——它每次都新起进程读盘，
天生看不见别人的缓存。

    ./myenv/bin/python scripts/runtime_check.py
    ./myenv/bin/python scripts/runtime_check.py --json
    ./myenv/bin/python scripts/runtime_check.py --port 8600

判据：问活着的 :8600 `/api/update` 的 asof（= 页面顶栏「M/D 行情」的来源），
和本进程现读的 `load_panel` 末端比。
    落后            → 红，退出码 1（页面日期不动，目标权重/趋势过滤也用旧面板）
    服务没起 / 更新中 → 黄，退出码 0（这条只在常驻时才有意义，CI 上不该拦人）
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OK, WARN, BAD = "ok", "warn", "bad"
_ICON = {OK: "绿", WARN: "黄", BAD: "红"}
COLOR = {"ok": "\033[32m", "warn": "\033[33m", "bad": "\033[31m"}
DIM, RESET = "\033[2m", "\033[0m"


def _c(cid: str, level: str, title: str, detail: str = "", fix: str = "") -> dict:
    return {"id": cid, "level": level, "icon": _ICON[level], "title": title, "detail": detail, "fix": fix}


def server_state(port: str | int | None = None, timeout: float = 2.5) -> dict | None:
    """正在跑的那份接口服务的状态；服务没起就返回 None。

    **必须问活着的进程**：本进程是新起的，读到的永远是磁盘真相，
    看不见常驻进程里被 `lru_cache` 冻住的那份面板。
    """
    port = str(port or os.environ.get("PORT", "8600"))
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/update", timeout=timeout) as r:
            return json.load(r)
    except Exception:  # noqa: BLE001  连不上 = 没起服务，不算错误
        return None


def disk_asof() -> str:
    """磁盘上的行情末端日（本进程现读，等于「数据到底到哪天」）。"""
    import pandas as pd
    from allweather.data import clear_caches, load_panel

    clear_caches()                       # 同一进程里跑多次也要读到最新那份
    panel = load_panel(end=pd.Timestamp.today().strftime("%Y-%m-%d"))
    return f"{panel.index[-1]:%Y-%m-%d}"


def check(port: str | int | None = None) -> dict:
    st = server_state(port)
    if st is None:
        c = _c("live.asof", WARN, "接口服务没在跑，进程内行情没法核对",
               "这条只在服务常驻时才有意义（缓存冻住 → 页面顶栏日期不动）",
               "SKIP_BUILD=1 scripts/run_h5.sh 起来后再跑一次")
    elif st.get("running"):
        c = _c("live.asof", WARN, "服务正在更新数据，跳过进程内核对",
               "更新完成后重跑本检查即可")
    else:
        srv, disk = str(st.get("asof") or ""), disk_asof()
        same = bool(srv) and srv == disk
        c = _c("live.asof", OK if same else BAD,
               f"进程内行情与磁盘一致（{disk}）" if same
               else f"服务里还是 {srv or '—'} 的行情，磁盘已到 {disk}",
               "页面顶栏「M/D 行情」取的就是服务里这份面板" if same else
               "常驻进程的行情缓存没失效：页面日期不动、目标权重/趋势过滤也用旧面板",
               "" if same else "重启接口服务（SKIP_BUILD=1 scripts/run_h5.sh）；"
                              "根治靠数据更新后调 allweather.data.clear_caches()")
    return {"checks": [c], "ok": c["level"] != BAD, "bad": int(c["level"] == BAD),
            "warn": int(c["level"] == WARN)}


def main() -> int:
    ap = argparse.ArgumentParser(description="接口服务运行态检查（进程内行情 vs 磁盘）")
    ap.add_argument("--port", help="接口服务端口，默认 $PORT 或 8600")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    rep = check(args.port)
    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
        return 0 if rep["ok"] else 1

    print(f"\n接口服务运行态   {datetime.now():%Y/%m/%d %H:%M}")
    for c in rep["checks"]:
        print(f"{COLOR[c['level']]}[{c['icon']}]{RESET} {c['title']}")
        if c["detail"]:
            print(f"      {DIM}{c['detail']}{RESET}")
        if c["fix"]:
            print(f"      {DIM}→ {c['fix']}{RESET}")
    print()
    print(f"{COLOR['ok']}通过{RESET}" if rep["ok"] else f"{COLOR['bad']}需要处理{RESET}")
    return 0 if rep["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
