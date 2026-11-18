"""场内 ETF 的现价 / 最新净值 / 溢价率 —— 只服务于「买之前值不值这个价」。

溢价率 = 场内现价 ÷ 最新公布单位净值 − 1。

**为什么是估算值，不是交易所 IOPV**：东财行情接口的 IOPV 字段（f78）恒为空，
新浪行情也不带，项目里没有第二个实时源。所以这里用「现价 ÷ 最新单位净值」：
- 对可申购的 ETF，套利盘会把溢价压回 0 附近，估算值和真实 IOPV 差不了几个 bp，
  用来做「买之前别追高」的提示够了；
- 对**暂停申购**的 QDII（513500 这类），套利通道是断的，溢价可以长期挂着；
  它的净值还常滞后 1 天（QDII 结算慢），所以估算值只当量级参考，页面必须把 nav_date 显示出来。

数据源（都给「最近一页」，不拉历史）：
- 现价：``push2.eastmoney.com/api/qt/ulist.np/get``，``fltt=2`` 直接返回浮点，
  一次最多几十只，10 只 ETF 一个请求搞定；
- 净值：``api.fund.eastmoney.com/f10/lsjz``，一页 20 条按日期倒序，取第一条的 DWJZ。

**页面请求路径上不联网**（2026-11-19 用户定的口径）：
现价与净值只在「更新数据」按钮里拉一次，落盘到 `data/quote_snapshot.json`；
页面（`stored` / `spots_now` / `premium_of`）一律只读这个文件 —— 毫秒级、断网也能开页面。
代价是盘中价格停留在上次点按钮那一刻，所以快照时间必须显示在页面上（`quote_at`）。

拉取侧（只在按钮里跑）：
东财失败一次即熔断 10 分钟，其间直接走新浪（0.1 秒）—— 别让首选源的重试拖住按钮。
"""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

_UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Referer": "https://quote.eastmoney.com/",
}
_NAV_UA = {**_UA, "Referer": "https://fundf10.eastmoney.com/"}
_SINA_UA = {**_UA, "Referer": "https://finance.sina.com.cn/"}
_EM_QUOTE = "https://push2.eastmoney.com/api/qt/ulist.np/get"
_EM_NAV = "https://api.fund.eastmoney.com/f10/lsjz"

EM_COOLDOWN = 600.0      # 东财挂掉后多久不再试（期间直接走新浪）

# 溢价分档：阈值从高到低排，(下限, key, 文案)。用于「买入提示」的颜色与阻断级别。
BANDS = (
    (0.05, "block", "溢价过高"),
    (0.03, "high", "溢价偏高"),
    (0.02, "warn", "溢价略高"),
)
OK, DISCOUNT = "ok", "折价"

_lock = threading.Lock()
_EM_DOWN = {"until": 0.0}   # 东财熔断截止时间（见 _spots 注释）


def secid(code: str) -> str:
    """东财 secid：沪市 1.、深市 0.（5 开头是沪基，15/16 开头是深基）。"""
    return ("1." if code.startswith("5") else "0.") + code


def band(premium: float | None) -> tuple[str, str]:
    """溢价率 → (级别, 文案)。负溢价叫折价 —— 对买方是好事，不该报警。"""
    if premium is None:
        return OK, "—"
    if premium <= -0.01:
        return OK, "折价"
    for lo, key, text in BANDS:
        if premium >= lo:
            return key, text
    return OK, "正常"


def _get(url: str, params: dict, headers: dict, timeout: float = 6.0):
    r = requests.get(url, params=params, headers=headers, timeout=timeout)
    r.raise_for_status()
    return r.json()


def _retry(fn, n: int = 3, wait: float = 0.3):
    """本机走代理，东财 push2 偶发 ProxyError（RemoteDisconnected）；一次失败不代表接口挂了。"""
    last = None
    for i in range(n):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(wait * (i + 1))
    raise last


def _spots_em(codes: list[str]) -> dict[str, dict]:
    j = _get(_EM_QUOTE, {"secids": ",".join(secid(c) for c in codes),
                         "fields": "f12,f14,f2,f3,f18", "fltt": "2", "invt": "2",
                         "_": int(time.time() * 1000)}, _UA)
    out = {}
    for d in ((j.get("data") or {}).get("diff") or []):
        px = d.get("f2")
        if not isinstance(px, (int, float)) or px <= 0:
            continue                      # 停牌 / 无报价，"-" 会走到这里
        out[str(d["f12"])] = {"name": d.get("f14"), "price": float(px),
                              "chg": float(d["f3"]) / 100 if isinstance(d.get("f3"), (int, float)) else None,
                              "prev": float(d["f18"]) if isinstance(d.get("f18"), (int, float)) else None}
    if not out:
        raise RuntimeError("东财无报价")
    return out


def _spots_sina(codes: list[str]) -> dict[str, dict]:
    """兜底行情。字段：0 名称 / 1 今开 / 2 昨收 / 3 现价（不带涨跌幅，自己按昨收算）。"""
    sym = ",".join(("sh" if c.startswith("5") else "sz") + c for c in codes)
    r = requests.get("https://hq.sinajs.cn/list=" + sym, headers=_SINA_UA, timeout=6)
    r.raise_for_status()
    r.encoding = "gbk"
    out = {}
    for line in r.text.splitlines():
        if '="' not in line:
            continue
        code = line.split("hq_str_", 1)[-1].split("=", 1)[0][-6:]
        f = line.split('="', 1)[1].rstrip('";').split(",")
        if len(f) < 4:
            continue
        try:
            px, prev = float(f[3]), float(f[2])
        except ValueError:
            continue
        if px <= 0:
            continue
        out[code] = {"name": f[0], "price": px, "prev": prev or None,
                     "chg": (px / prev - 1) if prev else None}
    if not out:
        raise RuntimeError("新浪无报价")
    return out


def _spots(codes: list[str]) -> dict[str, dict]:
    """一次请求拿全部现价。东财挂了用新浪补，两路都没响应才算失败。

    **东财只试一次**（2026-11-19）：本机走公司代理时 push2 稳定 RemoteDisconnected，
    原来 `_retry(n=3, wait=0.3)` 会白等 1.8 秒才轮到新浪（新浪只要 0.14 秒就拿得到）。
    基金详情页一打开就要这个数，等 1.8 秒就是「点开一只基金卡两秒」的直接原因。
    所以：失败一次就记熔断（10 分钟不再试），期间直接走新浪。
    """
    if not codes:
        return {}
    got: dict[str, dict] = {}
    if time.time() >= _EM_DOWN["until"]:
        try:
            got.update(_spots_em(codes))
        except Exception:  # noqa: BLE001
            _EM_DOWN["until"] = time.time() + EM_COOLDOWN
    miss = [c for c in codes if c not in got]
    if miss:
        try:
            got.update(_retry(lambda: _spots_sina(miss), n=2))
        except Exception:  # noqa: BLE001
            pass
    if not got:
        raise RuntimeError("现价两路都取不到")
    return got


def _navs(codes: list[str]) -> dict[str, dict]:
    """一码一请求，取最近一页的第一条。并发跑，10 只约 1 秒。"""
    def one(code: str):
        def hit():
            j = _get(_EM_NAV, {"fundCode": code, "pageIndex": "1", "pageSize": "20",
                               "_": int(time.time() * 1000)}, _NAV_UA)
            rows = ((j.get("Data") or {}).get("LSJZList")) or []
            if not rows:
                raise RuntimeError("无净值")
            return {"nav": float(rows[0]["DWJZ"]), "nav_date": str(rows[0]["FSRQ"])[:10]}
        try:
            return code, _retry(hit, n=2)
        except Exception:  # noqa: BLE001
            return code, None

    with ThreadPoolExecutor(max_workers=8) as ex:
        return dict(ex.map(one, codes))


# ---------------------------------------------------------------- 磁盘快照（页面唯一价源）
STORE = Path(__file__).resolve().parent.parent / "data" / "quote_snapshot.json"
_store: dict = {"mtime": -1.0, "data": {}}


def _read_store() -> dict:
    """读快照文件。按 mtime 缓存 —— 每次构造 Portfolio 都会问一次，不能每问一次重解析一遍。"""
    try:
        mtime = STORE.stat().st_mtime
    except OSError:
        return {}
    with _lock:
        if _store["mtime"] == mtime:
            return _store["data"]
    try:
        data = json.loads(STORE.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001  半个文件 / 手改坏了，当没有快照
        return {}
    with _lock:
        _store.update(mtime=mtime, data=data)
    return data


def snapshot_at() -> float:
    """快照的取数时间（Unix 秒）。从没更新过就是 0 —— 页面据此显示「未更新」。"""
    return float(_read_store().get("at_ts") or 0.0)


def snapshot_age() -> float | None:
    """快照到现在过了多少秒；没有快照返回 None。"""
    at = snapshot_at()
    return None if not at else max(0.0, time.time() - at)


def _rows(codes: list[str]) -> dict[str, dict]:
    """按磁盘快照组装 现价 / 净值 / 溢价 —— 纯读文件，不发任何请求。"""
    data = _read_store()
    spots = data.get("spots") or {}
    navs = data.get("navs") or {}
    out = {}
    for c in codes:
        s = spots.get(c) or {}
        n = navs.get(c) or {}
        row = {"code": c, "name": s.get("name"), "price": s.get("price"), "chg": s.get("chg"),
               "prev": s.get("prev"), "nav": n.get("nav"), "nav_date": n.get("nav_date"),
               "premium": None, "level": "na", "level_text": "—",
               "ok": bool(s.get("price") and n.get("nav"))}
        if row["ok"]:
            p = row["price"] / row["nav"] - 1.0
            row["premium"] = round(p, 5)
            row["level"], row["level_text"] = band(p)
        out[c] = row
    return out


def stored(codes: list[str]) -> dict[str, dict]:
    """code → {name, price, chg, prev, nav, nav_date, premium, level, level_text, ok}。

    数据来自上次「更新数据」写下的快照，**不联网**。没这段快照就返回 ok=False 的占位：
    页面不显示溢价，买入计算退回净值，绝不因为行情没更新而拦住操作。
    """
    return _rows([str(c) for c in dict.fromkeys(codes) if c])


def spots_now(codes: list[str]) -> dict[str, dict]:
    """账户估值用的现价 —— **只读磁盘快照**，请求路径上不联网。

    2026-11-19 起口径变更：原来这里会「缓存有就给、没有就后台去补」，也就是页面仍在
    偷偷联网（用户问「拉数据不是更新数据按钮做的吗」）。现在页面彻底不碰网络，
    价格精度完全由按钮决定，页面靠 `at`（= 快照时间）把「这个价是什么时候的」说清楚。

    净值缺失的代码不给价：`Portfolio` 需要「价 + 净值」才能算折溢价，只给价会让
    同一页面一半按市价、一半按净值，两个口径混着显示。
    """
    data = _read_store()
    spots = data.get("spots") or {}
    navs = data.get("navs") or {}
    at = float(data.get("at_ts") or 0.0)
    out = {}
    for c in [str(c) for c in dict.fromkeys(codes) if c]:
        v = spots.get(c) or {}
        if v.get("price"):
            out[c] = {**v, "at": at, "nav": (navs.get(c) or {}).get("nav"),
                      "nav_date": (navs.get(c) or {}).get("nav_date")}
    return out


def premium_of(code: str) -> dict | None:
    """单只的溢价信息，没有快照返回 None（页面据此决定是否显示这一行）。"""
    r = _rows([str(code)]).get(str(code))
    return r if r and r.get("ok") else None


def save_snapshot(codes: list[str] | None = None) -> dict:
    """拉一次现价 + 净值，写盘成 `data/quote_snapshot.json` —— **唯一的页面价源生成点**。

    只由「更新数据」按钮调用。页面读的就是这份文件，所以这里漏一只，那只的市价就永远
    显示「—」，且没有任何自动补的机会（页面不再联网）。`codes=None` 由调用方给全量。

    现价与净值互不依赖，并发拉（串行两个来回 0.3 秒 → 并发一个 0.15 秒）。
    写盘走临时文件 + 原子替换：页面任何时刻读到的都是完整 JSON，不会撞上半个文件。
    """
    codes = [str(c) for c in dict.fromkeys(codes or []) if c]
    if not codes:
        return {"at": "", "spots": 0, "navs": 0, "missing": []}
    spots: dict[str, dict] = {}
    navs: dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=2) as ex:
        fj, nj = ex.submit(_spots, codes), ex.submit(_navs, codes)
        try:
            spots = fj.result()
        except Exception:  # noqa: BLE001  两路都没响应时留空，按钮里报一句
            spots = {}
        try:
            navs = nj.result()
        except Exception:  # noqa: BLE001
            navs = {}
    now = time.time()
    payload = {"at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(now)), "at_ts": now,
               "spots": spots, "navs": {c: v for c, v in navs.items() if v}}
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, STORE)
    with _lock:
        _store.update(mtime=STORE.stat().st_mtime, data=payload)
    return {"at": payload["at"], "spots": len(spots), "navs": len(payload["navs"]),
            "missing": [c for c in codes if c not in spots]}
