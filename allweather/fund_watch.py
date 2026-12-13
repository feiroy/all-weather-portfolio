"""基金检索的「检索池」：查过的基金名单（`data/fund_watch.json`），数据更新时一并拉取。

为什么有这个东西
----------------
2026-12-13 用户：「只要是查过的，就加入到自动更新的列表里，这个检索页需要有单独的一个
列表池子，数据更新时拉取。」

「更新数据」（手动按钮 + 交易日每小时自动）原来只覆盖账户里出现过的代码（`_fund_codes`），
基金检索页查的任意基金不在名单里 —— 缓存停在最后一次点「补到最新」的那天。

边界（别越界）
-------------
* 进池子只有一条路：页面真的打开过（`/api/market/fund/{code}` 每次请求都记，成功与否都记，
  本地没缓存的 404 也记 —— 下一次更新就会把它拉下来）。不做全市场预拉。
* `touch` 只写本地 JSON，**不联网**。拉数只发生在「更新数据」→ `_refresh_fund_nav`。
  **不许**为了「打开就新」在页面请求里拉、也不许起后台线程替页面拉（等同被禁的 `_kick_nav`，
  见 docs/rules/data-flow.md、tests/test_pages_offline.py）。
* 查过的**全部保留，不按数量淘汰**（用户：「只要是查过的」）。每趟更新只拉落后的
  （`fund_lookup.is_stale` 判），不落后的只读一次本地文件，池子大了成本也只在真落后那几只上。
* 连续 `MAX_FAIL` 次拉不到就不再自动试（已清盘、后端收费份额这类永远拉不回来，
  每小时白打一次接口没必要）；记录保留，用户再打开时重新计数。

文件格式
--------
    {"codes": [{"code","name","first","last","fail","err"}], "updated": "..."}
"""
from __future__ import annotations

import json
import os
import threading

import pandas as pd

from .config import DATA_DIR

PATH = DATA_DIR / "fund_watch.json"
MAX_FAIL = 3            # 连续失败几次后停止自动刷新（记录保留）
_LOCK = threading.Lock()


def _stamp() -> str:
    return pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")


def _read() -> list[dict]:
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001  没有/坏了都当空名单，不让页面因此打不开
        return []
    rows = d.get("codes") if isinstance(d, dict) else d
    return [r for r in (rows or []) if isinstance(r, dict) and str(r.get("code") or "").isdigit()]


def _write(rows: list[dict]) -> None:
    """先写临时文件再替换：写一半断电不会留下半个 JSON（与 accounts.py 同一套）。"""
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(PATH.suffix + ".tmp")
    tmp.write_text(json.dumps({"codes": rows, "updated": _stamp()}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    os.replace(tmp, PATH)


def load() -> list[dict]:
    with _LOCK:
        return _read()


def codes(include_failed: bool = False) -> list[str]:
    """要自动补的代码，最近访问在前（文件里就是这个顺序，不再排序 —— 同一分钟内的
    多次访问时间戳相同，再排序会把刚看过的挤到后面）。"""
    rows = load()
    return [str(r["code"]) for r in rows
            if include_failed or int(r.get("fail") or 0) < MAX_FAIL]


def touch(code: str, name: str = "") -> None:
    """记一次「用户看了这只」。同一天重复打开不写盘（避免每刷新一次页面就落一次文件）。"""
    code = str(code or "").strip()
    if not (code.isdigit() and len(code) == 6):
        return
    today = pd.Timestamp.now().strftime("%Y-%m-%d")
    with _LOCK:
        rows = _read()
        hit = next((r for r in rows if str(r["code"]) == code), None)
        if hit is not None:
            if str(hit.get("last") or "").startswith(today):
                return                      # 今天已经记过：不重复写盘
            hit["last"] = _stamp()
            if name:
                hit["name"] = name[:40]
            rows = [hit] + [r for r in rows if str(r["code"]) != code]   # 挪到最前＝最近访问
        else:
            rows = [{"code": code, "name": (name or "")[:40], "first": _stamp(),
                     "last": _stamp(), "fail": 0, "err": ""}] + rows
        _write(rows)                        # 全部保留，不按数量淘汰


def mark(code: str, ok: bool, msg: str = "") -> None:
    """记一次拉取结果：成功清零失败计数，失败累加（到 MAX_FAIL 就不再自动试）。"""
    code = str(code or "").strip()
    if not code:
        return
    with _LOCK:
        rows = _read()
        hit = next((r for r in rows if str(r["code"]) == code), None)
        if hit is None:
            return
        if ok:
            hit["fail"], hit["err"] = 0, ""
        else:
            hit["fail"] = int(hit.get("fail") or 0) + 1
            hit["err"] = str(msg or "")[:120]
        _write(rows)


def forget(code: str) -> bool:
    """移出名单（留给以后「从检索池删除」用；目前没人调）。"""
    code = str(code or "").strip()
    with _LOCK:
        rows = _read()
        left = [r for r in rows if str(r["code"]) != code]
        if len(left) == len(rows):
            return False
        _write(left)
        return True


def seed(entries: list[dict]) -> int:
    """回填历史名单（`scripts/backfill_fund_watch.py` 用），返回新增只数。

    2026-12-13 之前的「查过」没有任何记录：服务端只在缓存目录里留了 `{code}.csv`，
    文件名是代码、没有来源标记，和账户基金混在一起。所以回填只能按文件写入时间近似 ——
    entries 每项 `{code, last}`（`last` 用文件 mtime，别用现在，否则「最近访问」全变成今天）。
    已在名单里的代码不覆盖（它们的 last 才是真实的打开时间）。
    """
    with _LOCK:
        rows = _read()
        have = {str(r["code"]) for r in rows}
        added = 0
        for e in entries:
            code = str(e.get("code") or "").strip()
            if not (code.isdigit() and len(code) == 6) or code in have:
                continue
            when = str(e.get("last") or _stamp())
            rows.append({"code": code, "name": str(e.get("name") or "")[:40],
                         "first": when, "last": when, "fail": 0, "err": ""})
            have.add(code)
            added += 1
        rows.sort(key=lambda r: str(r.get("last") or ""), reverse=True)
        _write(rows)
        return added
