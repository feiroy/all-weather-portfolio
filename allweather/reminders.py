"""提醒：要不要调仓、关注指标有没有变。

两条线，混在一起就没法读，所以分开：

- **调仓**（action）：策略目标权重和实际持仓对不上，且已经能下单 —— 直接用
  `Portfolio.status()` 判，规则只在 `portfolio.py::_plan` 一处，这里不另算一套买卖。
  另有一种「偏离到了但下不了单」（stuck：不足一手 / 卖出不够买），那也要说，
  否则用户只会看到「偏离 3pp」却不知道为什么没人叫他动手。
- **关注指标**（watch）：偏离、回撤、现金占比、单只浮亏、目标权重变动。
  这些都不等于「现在必须动手」，但**变了**才值得说 —— 所以每次运行留一份快照，
  下次拿快照比，只报「新增 / 已解除 / 数值变了」。天天不动的数字重复念一遍等于没提醒。

状态文件：`data/reminders/<账户id>.json`，一个账户一份，跟着账户 id 走（改账户名不影响）。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from . import holdings as HG
from .config import DATA_DIR

STATE_DIR = DATA_DIR / "reminders"

# 阈值：和 alerts.py 的监控线保持一致，别两套口径
DEV_WARN = 0.05        # 单桶偏离 5pp → 关注
DEV_URGENT = 0.12      # 单桶偏离 12pp → 需要动
DD_WARN = 0.12         # 账户回撤 12%
CASH_WARN = 0.15       # 现金占比 15%
LOSS_WARN = -0.15      # 单只浮亏 15%
W_SHIFT = 0.02         # 目标权重变动 2pp 才报（小于这个数多半是波动率窗口在动）


def _state_path(aid: str, scope: str = "") -> Path:
    """一个账户一份快照。周报和月报分开存（`main__week.json` / `main__month.json`）：
    混着存的话，月报会拿「上周」当上期，「与上期相比」就变成一句假话。"""
    return STATE_DIR / (f"{aid}__{scope}.json" if scope else f"{aid}.json")


def load_prev(aid: str, scope: str = "") -> dict:
    """上次的快照；没有或读坏了都当首次（提醒宁可少说，也不能因为坏文件整封信发不出去）。"""
    p = _state_path(aid, scope)
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def save(aid: str, snap: dict, scope: str = "") -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    p = _state_path(aid, scope)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)


def _slots(P) -> list[dict]:
    """每个位置一行：现在多少、目标多少、差多少（口径来自 plan，和页面同源）。"""
    out = []
    for it in P.plan["rows"]:
        if not it.get("slot_first"):
            continue
        out.append({"slot": it["slot"], "label": HG.slot_label(P.holdings, it["slot"]),
                    "now": float(it.get("slot_w") or 0), "tgt": float(it.get("slot_tgt_w") or 0),
                    "dev": float(it.get("dev") or 0)})
    return out


def _dd(P) -> float:
    d = P.daily
    if not len(d) or "nav" not in d:
        return 0.0
    nav = d["nav"].astype(float)
    return float((nav / nav.cummax() - 1).min())


def snapshot(P) -> dict:
    """这一刻的全部指标，存下来给下次对比。"""
    st = P.status()
    p = P.plan
    slots = _slots(P)
    loss = {}
    for it in P.items():
        if it.get("dup"):
            continue
        h = P.holding(it)
        if h.get("held") and h.get("hold_pct") is not None:
            loss[str(h["code"])] = {"name": h.get("name") or h["code"], "pl": float(h["hold_pct"]) / 100}
    total = float(p.get("total") or 0)
    return {
        "asof": str(P.summary().get("asof") or ""),
        "at": f"{pd.Timestamp.now():%Y-%m-%d %H:%M}",
        "status": st,
        "orders": {"n": int(st.get("n") or 0) if st.get("kind") == "orders" else 0,
                   "buy": float(st.get("buy") or 0), "sell": float(st.get("sell") or 0),
                   "liq": int(st.get("liq") or 0)},
        "slots": {s["slot"]: {"label": s["label"], "now": s["now"], "tgt": s["tgt"], "dev": s["dev"]}
                  for s in slots},
        "dd": _dd(P),
        "cash": (float(P.cash or 0) / total) if total > 0 else 0.0,
        "loss": loss,
    }


def _fmt(v: float, unit: str) -> str:
    return f"{v*100:+.1f}pp" if unit == "pp" else f"{v*100:+.1f}%"


def _cur_alerts(snap: dict) -> dict:
    """这一刻应当提示的条目。key 稳定（`dev:gold`），下次才能一对一比。"""
    out: dict = {}

    def add(key, level, text, name, v, step, unit, baseline=False):
        out[key] = {"level": level, "text": text, "name": name, "v": v, "step": step, "unit": unit,
                    "baseline": baseline}

    for slot, s in snap["slots"].items():
        dev = s["dev"]
        if abs(dev) >= DEV_WARN:
            lvl = "urgent" if abs(dev) >= DEV_URGENT else "warn"
            add(f"dev:{slot}", lvl,
                f"「{s['label']}」现在 {s['now']*100:.1f}%，目标 {s['tgt']*100:.1f}%，"
                f"{'超出' if dev > 0 else '低于'} {abs(dev)*100:.1f} 个百分点",
                f"「{s['label']}」偏离", dev, 0.03, "pp")
        # 目标权重自己变了（策略换腿 / 趋势过滤触发），和「偏离」是两件事。
        # 它平时不占版面（baseline=True 不进 watch），只在**变了**的时候出现。
        if s.get("tgt") is not None:
            add(f"tgt:{slot}", "info", f"「{s['label']}」目标权重 {s['tgt']*100:.1f}%",
                f"「{s['label']}」目标权重", s["tgt"], W_SHIFT, "pp", baseline=True)

    if snap["dd"] <= -DD_WARN:
        add("dd", "warn", f"账户最大回撤 {snap['dd']*100:.2f}%，超过 {DD_WARN*100:.0f}% 提醒线",
            "最大回撤", snap["dd"], 0.02, "pct")
    if snap["cash"] >= CASH_WARN:
        add("cash", "warn", f"现金占比 {snap['cash']*100:.1f}%，超过 {CASH_WARN*100:.0f}%，钱在闲着",
            "现金占比", snap["cash"], 0.03, "pct")
    for code, l in snap["loss"].items():
        if l["pl"] <= LOSS_WARN:
            add(f"loss:{code}", "warn",
                f"{l['name']}（{code}）浮亏 {l['pl']*100:.1f}%，超过 {abs(LOSS_WARN)*100:.0f}%",
                f"{l['name']} 浮亏", l["pl"], 0.03, "pct")
    return out


def _diff(cur: dict, prev: dict) -> dict:
    """跟上次比：新增 / 已解除 / 数值变了。首次运行（没有快照）就不硬比。"""
    if not prev:
        return {"first": True, "new": [], "gone": [], "moved": []}
    new = [a["text"] for k, a in cur.items() if k not in prev]
    gone = [prev[k]["text"] for k in prev if k not in cur]
    moved = []
    for k, a in cur.items():
        b = prev.get(k)
        if not b or "v" not in b:
            continue
        if abs(a["v"] - b["v"]) >= a["step"]:
            moved.append(f"{a['name']}：{_fmt(b['v'], a['unit'])} → {_fmt(a['v'], a['unit'])}")
    return {"first": False, "new": new, "gone": gone, "moved": sorted(moved)}


def check(P, aid: str, *, prev: dict | None = None, save_state: bool = True, scope: str = "") -> dict:
    """算这一期的提醒。prev 不给就去读上次的快照。"""
    snap = snapshot(P)
    if prev is None:
        prev = load_prev(aid, scope)
    cur = _cur_alerts(snap)
    diff = _diff(cur, prev.get("alerts") or {})

    st = snap["status"]
    action = []
    if st.get("kind") == "orders":
        txt = f"需要调仓 {st['n']} 笔：买入 ¥{st['buy']:,.0f}、卖出 ¥{st['sell']:,.0f}"
        if st.get("liq"):
            txt += f"，其中清仓 {st['liq']} 笔"
        action.append({"level": "urgent", "text": txt})
    elif st.get("kind") == "stuck":
        # 偏离到了却下不了单：说清原因，别让用户以为系统漏了
        why = st.get("note") or "缺口 ¥{:,.0f}".format(float(st.get("gap") or 0))
        action.append({"level": "warn",
                       "text": f"偏离已经到 {st['max_dev']*100:.1f}pp，但这轮下不了单（{why}）"})

    # 首次运行没有上期可比，所有条目都不该打「新」——那是「第一次看到」，不是「这期新增」
    has_prev = bool(prev.get("alerts"))
    watch = [{"level": a["level"], "text": a["text"], "new": has_prev and k not in (prev.get("alerts") or {})}
             for k, a in sorted(cur.items(), key=lambda kv: (kv[1]["level"] != "urgent", kv[0]))
             if not a.get("baseline")]

    if save_state:
        snap["alerts"] = cur
        save(aid, snap, scope)

    return {"asof": snap["asof"], "kind": st.get("kind") or "calm",
            "action": action, "watch": watch, "diff": diff,
            "has_any": bool(action or watch)}
