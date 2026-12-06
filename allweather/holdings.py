"""我的持仓：把策略的 8 个资产位置映射到**我自己实际买的基金**。

为什么要有这一层
----------------
策略（V3c / V3-B）算的是「资产位置」的目标权重：增长↑权益(A股)、增长↑权益(海外)、
收益垫、增长↓10Y、增长↓30Y、通胀↑黄金、通胀↑有色、通胀↑能源。
原版代码把这 8 个位置写死了 8 个场内 ETF 代码，实际买入的基金一换，
建仓/调仓/记账/指标全都对不上。

这里把「位置 → 基金」变成可编辑的配置，存 data/holdings.json：
    {"holdings": {"hs300": {"on": true, "funds": [
        {"code": "110020", "name": "...", "unit": "份额", "lot": 1,
         "min_amount": 10, "share": 0.6},
        {"code": "000961", "name": "...", "share": 0.4}]}}, "updated": "..."}

一个位置可以挂**多只**同类基金（share = 该位置内资金占比，全为 0 时按等权），
也可以一只都不挂（funds 为空 = 这个位置暂时不持有，权重让给同桶别的位置）。
旧的单只写法 {"code": "...", "unit": "..."} 在 load/save 时自动迁移成 funds 单元素。

口径说明（重要）
----------------
- 持仓市值、浮盈浮亏、账户净值：一律用**我自己那只基金的单位净值**（支付宝口径）。
- 策略目标权重、回测理论净值：仍然用项目默认的 8 个代码算，不去动策略。
- 「项目默认基金同期收益」：用同样 8 个位置的默认代码、同样的目标权重、
  同样月末再平衡重放出来的净值，只用来做对照，说明「换基金换来了多少差异」。
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from .config import DATA_DIR, ETF_META, BUCKET_GROUPS

HOLDINGS_FILE = DATA_DIR / "holdings.json"

# 位置 → 所属桶（用于把策略权重按桶汇总，再跟我自己的持仓比）
SLOT_BUCKET = {a: b for b, members in BUCKET_GROUPS.items() for a in members}
# 老配置里 bond_10y / bond_30y 的桶名就是自身，BUCKET_GROUPS 已覆盖，兜底防缺失
for _a in ("hs300", "us_sp500", "credit", "bond_10y", "bond_30y", "gold", "nonferr", "ene", "divlow"):
    SLOT_BUCKET.setdefault(_a, _a)

SLOTS = ["hs300", "us_sp500", "credit", "bond_10y", "bond_30y", "gold", "nonferr", "ene", "divlow"]
BASE_SLOTS = SLOTS      # 内置 9 个位置；账户里还可以有自定义位置（见 slots_of）
SLOT_LABEL = {
    "hs300": "增长↑权益(A股)", "us_sp500": "增长↑权益(海外)", "credit": "收益垫(信用债)",
    "bond_10y": "增长↓10Y国债", "bond_30y": "增长↓30Y国债", "gold": "通胀↑黄金",
    "nonferr": "通胀↑有色", "ene": "通胀↑能源", "divlow": "增长↑红利低波",
}

# 桶名（不同策略下桶的粒度不同，统一成这 8 个位置级别的桶来比）
BUCKET_LABEL = SLOT_LABEL

# 单只基金的可配置字段（位置 dict 里 funds 的元素）
_FUND_KEYS = ("code", "name", "unit", "lot", "min_amount", "share", "closed")


def _fund(f: dict) -> dict:
    """把一只基金补齐成完整字段（缺省：场内按股 100 一手、场外按份额 1 元起）。

    ``share`` 区分「没配过」和「配成 0」：没配过留 ``None``（后面按等权兜底），
    显式写 0 就是 0 —— 0 的语义见 `_norm_slot`。
    ``closed`` 只是页面用来把「不持有」的几只折进折叠区的标记，**语义完全等于 share=0**
    （叉掉 = 设 0，见 `remove_fund`）；引擎不看它，只看 share。
    """
    code = str(f.get("code") or "").strip()
    unit = str(f.get("unit") or "股")
    sh = f.get("share")
    return {
        "code": code,
        "name": str(f.get("name") or ""),
        "unit": unit,
        "lot": int(f.get("lot") or (100 if unit == "股" else 1)),
        "min_amount": float(f.get("min_amount") or 1.0),
        "share": None if sh is None else float(sh),
        "closed": bool(f.get("closed")),
    }


def _norm_slot(h: dict | None) -> dict:
    """位置配置规范化：统一成 {"on": bool, "label": str, "funds": [...]}；旧的单只结构自动迁移。

    位置内占比（share）的口径（2026-11-20 用户定：0 = 不准备持有）：
    - **一只都没配过**（老配置迁移、刚建的位置）→ 等权，否则整只基金分不到钱；
    - **显式 0** → 就是 0：这只当没有，调仓卖出全部，新钱一分不给（见 `share_of` / `plan_invest`）；
    - 有部分配了、部分没配 → 没配的按 0 算（等同于不持有），不让「漏填」变成「自动分钱」。
    """
    h = h if isinstance(h, dict) else {}
    raw = h.get("funds")
    if not isinstance(raw, list):
        raw = [{k: h[k] for k in _FUND_KEYS if h.get(k) is not None}] if h.get("code") else []
    out = [_fund(f) for f in raw if isinstance(f, dict) and str(f.get("code") or "").strip()]
    if out and all(f["share"] is None for f in out):
        for f in out:
            f["share"] = round(1.0 / len(out), 6)
    else:
        for f in out:
            f["share"] = max(0.0, float(f["share"] or 0.0))
    # label 只有自定义位置（绑定自定义策略时自动建的）才会有值；内置位置留给 SLOT_LABEL
    return {"on": bool(h.get("on", True)), "label": str(h.get("label") or ""), "funds": out}


def slots_of(holdings: dict | None) -> list[str]:
    """账户实际拥有的位置：内置 9 个在前（只保留配置里存在的），自定义位置按配置顺序跟在后面。

    为什么位置不再写死 9 个：自定义策略可以加第 10 只基金（科技 ETF、纳指…），
    账本按「位置」记账和分钱，没有位置它的权重只能被摊到别的位置上（2026-11-11 用户要求支持）。
    内置顺序固定，是为了让所有页面的位置顺序不随 dict 插入顺序漂移。
    """
    h = holdings or {}
    return [s for s in BASE_SLOTS if s in h] + [s for s in h if s not in BASE_SLOTS]


def slot_label(holdings: dict | None, slot: str) -> str:
    """位置显示名：内置用固定表，自定义位置用配置里的 label（没写就用它挂的第一只基金名）。"""
    if slot in SLOT_LABEL:
        return SLOT_LABEL[slot]
    h = (holdings or {}).get(slot) or {}
    if h.get("label"):
        return str(h["label"])
    fs = funds(h)
    return (fs[0].get("name") or fs[0]["code"]) if fs else slot


def slot_for_key(holdings: dict | None, key: str) -> str | None:
    """策略资产 key 落在账户的哪个位置：同名位置优先；否则找**内置位置里挂着这只基金代码**的那个。

    为什么：用户先在内置位置上换好了场外基金（收益垫挂 161119、A股挂 006131），再把同样用这些代码的
    自定义策略「用它实盘」——原来会再给 161119 / 006131 各建一个同名位置，内置的那几个随后被关掉，
    选基配置里一只基金出现两次、名字也变成基金全称（2026-11-14 用户：「选基配置里都乱了」）。
    """
    h = holdings or {}
    key = str(key)
    if key in h:
        return key
    for s in BASE_SLOTS:
        if s in h and key in codes(h[s]):
            return s
    return None


def ensure_slots(holdings: dict, strategy_funds: dict) -> tuple[dict, list[str]]:
    """给自定义策略里的每只基金备好位置，返回 (新 holdings, 新建的位置名)。

    - 策略资产 key 与内置位置同名（hs300 / credit …）→ 已经有位置，原样不动；
    - 策略用的是 6 位代码且能归一成内置资产（511220 → credit）→ 也已有位置；
    - 账户的内置位置里已经挂着这只基金（credit 挂了 161119）→ 用那个位置，不另建；
    - 真正的新基金（159915 这种）→ 建一个同名位置，默认开着、挂上去。
    只补不改：用户在这个位置上换过基金、改过占比，一律保留。
    """
    out = {s: _norm_slot(v) for s, v in (holdings or {}).items()}
    added: list[str] = []
    for key, info in (strategy_funds or {}).items():
        key = str(key)
        if not key or slot_for_key(out, key):
            continue
        code = str(info.get("code") or key)
        name = str(info.get("name") or code)
        out[key] = {"on": True, "label": name,
                    "funds": [_fund({"code": code, "name": name,
                                     "unit": default_unit(code), "share": 1.0})]}
        added.append(key)
    return out, added


def funds(h: dict | None) -> list[dict]:
    """某位置挂的所有基金（兼容旧的单只 {"code": ...} 写法，保证老配置能读）。"""
    if not isinstance(h, dict):
        return []
    raw = h.get("funds")
    if isinstance(raw, list):
        return [_fund(f) for f in raw if isinstance(f, dict) and str(f.get("code") or "").strip()]
    if str(h.get("code") or "").strip():
        return [_fund({k: h[k] for k in _FUND_KEYS if h.get(k) is not None})]
    return []


def codes(h: dict | None) -> list[str]:
    """某位置挂的基金代码列表（可能 0 只、1 只、多只）。"""
    return [f["code"] for f in funds(h)]


def share_of(h: dict | None) -> list[float]:
    """位置内各基金的资金占比，按顺序与 funds() 对齐，已归一化到 1。

    显式 0 = 不准备持有（2026-11-20 用户定的口径）：原样返回 0，不再被「全 0 补等权」兜回来。
    只有**一只都没配过占比**时才等权，那是老配置迁移/刚建位置的状态。
    """
    fs = funds(h)
    if not fs:
        return []
    if all(f.get("share") is None for f in fs):
        return [1.0 / len(fs)] * len(fs)
    raw = [max(0.0, float(f.get("share") or 0.0)) for f in fs]
    total = sum(raw)
    if total <= 0:                  # 全部显式 0 → 这个位置一只都不持有
        return [0.0] * len(fs)
    return [x / total for x in raw]


def all_codes(holdings: dict) -> list[str]:
    """配置里出现过的全部基金代码（去重、保序）。"""
    out: list[str] = []
    for s in slots_of(holdings):
        for c in codes(holdings.get(s, {})):
            if c not in out:
                out.append(c)
    return out


def fund_meta(holdings: dict, code: str) -> tuple[str | None, dict]:
    """代码 → (位置, 该基金配置)；配置里没有时返回 (None, {})。"""
    for s in slots_of(holdings):
        for f in funds(holdings.get(s, {})):
            if f["code"] == code:
                return s, f
    return None, {}


def add_fund(h: dict | None, code: str, name: str = "", unit: str | None = None) -> dict:
    """往某个位置加一只基金；新基金拿一份「平均占比」的钱。

    unit 为空时按代码猜（场外份额 / 场内股），猜错了在「我的持仓」表里改。
    已有基金**按原比例保留**，新基金补一份平均占比 —— 不能像原来那样把大家全设成等权，
    否则位置里被设成 0%（准备清仓）的那只会被顺手复活。
    已经在「不持有」里的那只再点一次「加一只」，等于把它恢复（走 `restore_fund`）。
    """
    slot = _norm_slot(h)
    for f in slot["funds"]:
        if f["code"] == code:
            return restore_fund(slot, code) if f["closed"] or not f["share"] else slot
    pos = [float(f["share"] or 0.0) for f in slot["funds"]]
    unit_w = (sum(pos) / len([p for p in pos if p > 0])) if any(p > 0 for p in pos) else 1.0
    slot["funds"].append(_fund({"code": code, "name": name or code,
                               "unit": unit or default_unit(code), "share": unit_w}))
    return slot


def remove_fund(h: dict | None, code: str) -> dict:
    """叉掉一只基金 = 占比设 0（用户 2026-11-20：「叉和 0 必须是一个意思，都表示不再持有、并且要卖出」）。

    所以这里**不真删记录**：真删掉，引擎就查不到这只了，现有份额会变成「配置外持仓」，
    既不卖也不再管 —— 和「占比 0」给出的建议正好相反。
    现在只把 share 置 0、打上 ``closed`` 标记（仅用于页面折叠显示），
    调仓照旧无条件卖光、新钱一分不给，两条路径完全同一套逻辑。

    要彻底抹掉记录（手滑加错了代码、从没持有过）用 `purge_fund`。
    """
    slot = _norm_slot(h)
    for f in slot["funds"]:
        if f["code"] == code:
            f["share"], f["closed"] = 0.0, True
    return slot


def restore_fund(h: dict | None, code: str) -> dict:
    """把「不持有」的那只恢复回来：去掉 closed，占比给一份「位置内现有正占比的平均值」。

    恢复出来的占比不能是 0（那还是清仓），也不能把其余几只挤成 0；
    位置里一只正占比都没有时按等权。
    """
    slot = _norm_slot(h)
    live = [f for f in slot["funds"] if not f["closed"]]
    pos = [f["share"] for f in live if f["share"] and f["share"] > 0]
    unit_w = (sum(pos) / len(pos)) if pos else round(1.0 / max(1, len(live) + 1), 6)
    for f in slot["funds"]:
        if f["code"] == code:
            f["closed"], f["share"] = False, round(float(unit_w), 6)
    return slot


def purge_fund(h: dict | None, code: str) -> dict:
    """彻底删掉这只基金的记录（加错了才用）。

    删了以后引擎就不知道你还有它 —— 手上如果真有份额，会变成「配置外持仓」，
    既不会自动卖也不会再买。想清仓请用叉掉（= 占比 0）。
    """
    slot = _norm_slot(h)
    slot["funds"] = [f for f in slot["funds"] if f["code"] != code]
    return slot


def _default_holdings() -> dict:
    """默认持仓 = 项目原来的 8 个场内代码（与回测口径一致）。"""
    out = {}
    for s in SLOTS:
        meta = ETF_META.get(s, {})
        out[s] = {"on": True, "funds": [_fund({
            "code": meta.get("code", ""),
            "name": meta.get("name", s),
            "unit": "股",       # 场内按股，100 股/手
            "lot": 100,
            "share": 1.0,       # 单只满仓，别落到「没配过」再被等权兜底
        })]}
    return out


def load() -> dict:
    """读取持仓配置；不存在/损坏时回落到默认（原版 8 个代码）。"""
    if HOLDINGS_FILE.exists():
        try:
            data = json.loads(HOLDINGS_FILE.read_text(encoding="utf-8"))
            if isinstance(data.get("holdings"), dict):
                return {"holdings": {s: _norm_slot(v) for s, v in data["holdings"].items()},
                        "updated": data.get("updated", "")}
        except Exception:  # noqa: BLE001
            pass
    return {"holdings": _default_holdings(), "updated": ""}


def save(holdings: dict) -> None:
    HOLDINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    body = {"holdings": {s: _norm_slot(v) for s, v in (holdings or {}).items()},
            "updated": pd.Timestamp.now().strftime("%Y-%m-%d %H:%M")}
    HOLDINGS_FILE.write_text(json.dumps(body, ensure_ascii=False, indent=1), encoding="utf-8")


def active(holdings: dict) -> list[str]:
    """启用的位置（开关打开且至少挂了一只基金）。内置在前、自定义在后。"""
    return [s for s in slots_of(holdings)
            if holdings.get(s, {}).get("on", True) and codes(holdings.get(s, {}))]


def holding_slots(holdings: dict) -> list[str]:
    """**会真正持有**的位置：在 `active()` 里，且位置内至少有一只占比 > 0。

    「占比 0 = 不准备持有」（2026-11-20）：一只都不持有的位置，算目标权重时当作不存在，
    它的权重按 `slot_weights` 的规则让给同桶/其他位置。
    调仓仍然遍历 `active()` —— 那个位置手上可能还有份额要卖掉，不能直接把它从 `active` 里去掉。
    """
    return [s for s in active(holdings) if any(x > 0 for x in share_of(holdings.get(s, {})))]


def apply_strategy_slots(holdings: dict, assets, held=()) -> tuple[dict, list[str], list[str]]:
    """按策略的资产池给**内置**位置定开关，返回 (新 holdings, 打开的位置, 关闭的位置)。

    - 策略要用的位置 → 打开（换到保守增强时 10 年国债必须开着，否则它的权重会被摊给别的位置）；
    - 策略不用的位置 → 关闭，但 ``held`` 里有持仓的不关：关掉就看不到也卖不掉了；
    - 自定义位置（绑定自定义策略时建的）一律不动，由 ensure_slots 管。
    为什么要有：新建账户原来 9 个位置全开，风险平价 / V3c 根本不用 10 年国债，
    页面上却勾着，看着像要买（2026-11-14 用户：「如果没有，默认不要勾选」）。
    """
    use, keep = set(assets or ()), set(held or ())
    out = {s: _norm_slot(v) for s, v in (holdings or {}).items()}
    opened, closed = [], []
    for s in BASE_SLOTS:
        if s not in out:
            continue
        want = s in use or (s in keep and out[s]["on"])
        if want != out[s]["on"]:
            out[s]["on"] = want
            (opened if want else closed).append(s)
    return out, opened, closed


def slot_of(code: str, holdings: dict) -> str | None:
    """按基金代码反查位置（用于记账时自动归位）。"""
    for s, h in holdings.items():
        if code in codes(h):
            return s
    return None


def reset_to_default() -> dict:
    """恢复成项目默认的 8 个代码。"""
    h = _default_holdings()
    save(h)
    return h


def price_series(code: str) -> pd.Series:
    """场内 ETF 的二级市场收盘价序列（data/price_{资产}.csv）。

    只有 ETF_META 里登记过的场内标的才有：场外基金申购赎回都按净值成交，没有第二个价，
    这里返回空 Series，调用方据此隐藏「市价走势」。

    文件名不是 asset 名的一律照抄：短融那只的历史文件叫 ``price_bond_short_etf.csv``。
    """
    asset = next((s for s, m in ETF_META.items() if str(m.get("code")) == str(code)), None)
    if not asset:
        return pd.Series(dtype=float)
    fname = {"bond_short": "bond_short_etf"}.get(asset, asset)
    fp = DATA_DIR / f"price_{fname}.csv"
    if not fp.exists():
        return pd.Series(dtype=float)
    try:
        d = pd.read_csv(fp, parse_dates=["date"]).dropna(subset=["close"]).set_index("date").sort_index()
        s = pd.to_numeric(d["close"], errors="coerce").dropna()
        return s[s > 0].rename(code)
    except Exception:  # noqa: BLE001  格式不对就当没有，别让详情页整个挂掉
        return pd.Series(dtype=float)


def nav_detail_series(code: str, detail_dir: Path | None = None) -> pd.Series | None:
    """项目自带的净值明细（data/nav_detail/{asset}.csv）→ 复权单位净值。

    8 个默认的场内 ETF 走这里：它们的单位净值已经按支付宝口径整理好
    （平常按单位净值之比，分红日用官方日涨幅），不需要再联网。
    """
    if detail_dir is None:
        detail_dir = DATA_DIR / "nav_detail"
    if not detail_dir.exists():
        return None
    # data/nav_detail/{回测资产}.csv 里只有日期和净值，没有代码列，
    # 所以通过「回测资产 → 默认代码」反查文件（ETF_META 是单一事实源）
    detail_files = {
        "hs300": "hs300", "us_sp500": "us_sp500", "credit": "bond_credit",
        "bond_10y": "bond_10y_etf", "bond_30y": "bond_30y_etf", "gold": "gold",
        "nonferr": "nonferr", "ene": "ene",
    }
    fname = next((f for s, f in detail_files.items() if ETF_META.get(s, {}).get("code") == code), None)
    if not fname:
        return None
    fp = detail_dir / f"{fname}.csv"
    if fp.exists():
        try:
            d = pd.read_csv(fp, parse_dates=["date"]).dropna(subset=["unit_nav"]).set_index("date").sort_index()
            chg = pd.to_numeric(d.get("daily_chg"), errors="coerce")
            chg = chg.fillna(pd.to_numeric(d.get("acc_nav"), errors="coerce").pct_change() * 100)
            r_nav = d["unit_nav"] / d["unit_nav"].shift(1) - 1     # 单位净值之比
            use_chg = r_nav.isna() | ((r_nav - chg / 100).abs() > 0.0005)   # 分红/拆分日改用官方日涨幅
            r = r_nav.where(~use_chg, chg / 100).fillna(0.0)
            idx = (1 + r).cumprod()
            return (idx * float(d["unit_nav"].iloc[-1]) / float(idx.iloc[-1])).rename(code)
        except Exception:  # noqa: BLE001
            return None
    return None


def nav_series(code: str, ensure=False) -> pd.Series:
    """取某只基金的复权净值序列（口径 = 支付宝「历史业绩」）。

    先查项目自带的净值明细（8 个默认 ETF 都有），没有再走 fund_lookup 的场外缓存，
    ensure=True 时允许联网补拉。

    Args:
        code: 6 位基金代码
        ensure: True 时缓存过期会联网拉取（慢）

    Returns:
        index=date 的净值 Series；取不到时为空 Series。
    """
    s = nav_detail_series(code)
    if s is not None and len(s):
        return s
    try:
        import importlib
        FL = importlib.import_module("fund_lookup")
    except ImportError:  # pragma: no cover - 非 Streamlit 环境
        return pd.Series(dtype=float)
    try:
        if ensure:
            FL.ensure_fresh(code)
        out = FL.build_nav(code)          # 注意：不能用 `or`，Series 的真值判断会抛 ValueError
        return out if out is not None and len(out) else pd.Series(dtype=float)
    except Exception as exc:  # noqa: BLE001
        print(f"[holdings] nav_series({code}) 失败: {type(exc).__name__}: {exc}")
        return pd.Series(dtype=float)


# ---------------------------------------------------------------- 净值新鲜度
def _fl():
    """fund_lookup 只在 Streamlit/接口进程里有（streamlit_app 在 sys.path 上）。"""
    try:
        import importlib
        return importlib.import_module("fund_lookup")
    except ImportError:  # pragma: no cover - 纯计算环境
        return None


def nav_freshness(code: str) -> tuple[str | None, bool]:
    """(末端净值日, 是否落后于应公布日)。**只报状态，不联网、不排队补**。

    场外基金的净值是「拉一次存一份」的：没人拉就永远停在最后那天，而面板会把它
    ffill 到今天 —— 画出来是一条毫无波动的直线。2026-11-16 用户
    「黄金的净值怎么都没了呢」，其实是 000217 的本地缓存停在 10-23，
    10-23 的 2.9019 被一路平推到 11-16，看着像净值断了。

    2026-11-19 起**不再在页面路径上补拉**：原来落后会顺手起线程调 `ensure_fresh`，
    也就是打开基金详情页仍在偷偷联网（用户：「拉数据不是更新数据按钮做的吗」）。
    现在补净值只归「更新数据」按钮（`api/server.py: _refresh_fund_nav`），
    页面拿这个 bool 只做一件事 —— 告诉用户净值停在哪天、去点更新。

    场内 ETF 走项目自带的 data/nav_detail（由数据更新脚本维护），这里不联网。
    """
    s = nav_series(code)
    if not len(s):
        return None, False
    last = s.index[-1]
    stamp = f"{last:%Y-%m-%d}"
    if nav_detail_series(code) is not None:     # 自带明细，不归这里管
        return stamp, False
    FL = _fl()
    if FL is None:
        return stamp, False
    try:
        behind = last < FL.nav_target(code)           # QDII 晚一天，别报「落后」
    except Exception:  # noqa: BLE001  判断不了就当新鲜，别乱报警
        return stamp, False
    return stamp, bool(behind)


def nav_panel(holdings: dict, ensure=False) -> pd.DataFrame:
    """所有持仓基金的净值面板（列 = **基金代码**，一个位置多只时就有多列）。"""
    cols = {}
    for s in active(holdings):
        for code in codes(holdings[s]):
            if code in cols:
                continue
            s_ = nav_series(code, ensure=ensure)
            if len(s_):
                cols[code] = s_
    if not cols:
        return pd.DataFrame()
    return pd.DataFrame(cols).sort_index().ffill()


# ---------------------------------------------------------------- 按我的基金算策略权重
# 2026-11-16 用户：「我要买场内和场外基金混合验证，如果我不问，都不知道你里面的算法策略都没适配」。
#
# 内置三策略（B-Con / B-RP / V3c）的目标权重原来是拿项目默认的 8 只 ETF 序列算的：
# 波动率、相关系数、75 日均线全在 510300 / 511220 / 518850 上算，然后把权重发给我用
# 006131 / 161119 / 000217 去买。换成场外联接以后波动率变了（CSI300 联接 16.2% vs ETF 17.1%），
# 风险平价分给它的钱自然不一样 —— 不是 bug，是「策略算的是别人的基金」。
#
# 这里补上适配：一个位置挂了几只基金，就按位置内占比把它们各自的日收益加权合成一条，
# 从「这几只都有数据」那天起替换掉面板对应列；更早的段落仍用项目默认标的（拼接，
# 不缩短回测区间）。趋势均线只看最近 75 个交易日，拼接点远在窗口外，不影响判断。

_SUB_MIN_OBS = 130          # 少于这么多交易日，权重窗口 / 均线攒不满，宁可沿用默认标的
_SUB_MAX_GAP = 7            # 净值停在这么多天前 → 尾部是平线，波动率会算成 0


def slot_returns(holdings: dict, slot: str, min_obs: int = _SUB_MIN_OBS,
                 max_gap_days: int = _SUB_MAX_GAP, end=None) -> tuple[pd.Series | None, dict]:
    """一个位置上「我挂的这几只基金」合成的日收益 + 说明。

    多只时按位置内占比加权：某天只有部分基金有净值，就只在有净值的那几只里加权，
    不会因为缺一天把收益摊薄成一半。

    Returns:
        (日收益 Series, 说明 dict)。该位置不该替换时返回 (None, 说明)，
        说明里 ``kind`` = ``"default"`` 表示「挂的就是项目默认那只」（不算问题）。
    """
    end = pd.Timestamp(end) if end is not None else pd.Timestamp.today()
    fs, sh = funds(holdings.get(slot, {})), share_of(holdings.get(slot, {}))
    if not fs:
        return None, {"slot": slot, "kind": "empty", "why": "这个位置没挂基金"}
    dflt = str(ETF_META.get(slot, {}).get("code") or "")
    if len(fs) == 1 and fs[0]["code"] == dflt:
        return None, {"slot": slot, "kind": "default", "why": "就是项目默认标的"}
    cols: dict[str, pd.Series] = {}
    wts: dict[str, float] = {}
    for f, w in zip(fs, sh):
        code = f["code"]
        if float(w) <= 0:
            continue
        s = nav_series(code)
        if len(s) < 2:
            return None, {"slot": slot, "code": code, "kind": "error",
                          "why": f"{code} 一条净值都取不到"}
        gap = (end - s.index[-1]).days
        if gap > max_gap_days:
            return None, {"slot": slot, "code": code, "kind": "error",
                          "why": f"{code} 净值只到 {s.index[-1]:%Y/%m/%d}（落后 {gap} 天）"}
        if len(s) < min_obs:
            return None, {"slot": slot, "code": code, "kind": "error",
                          "why": f"{code} 只有 {len(s)} 个交易日净值，攒不满权重窗口"}
        cols[code] = s.pct_change(fill_method=None).iloc[1:]
        wts[code] = float(w)
    if not cols:
        return None, {"slot": slot, "kind": "empty", "why": "位置内没有可用的基金"}
    R = pd.DataFrame(cols)
    wv = pd.Series(wts).reindex(R.columns).astype(float)
    tot = R.notna().astype(float).mul(wv, axis=1).sum(axis=1)
    blend = R.fillna(0.0).mul(wv, axis=1).sum(axis=1) / tot.where(tot > 0)
    start = max(R[c].first_valid_index() for c in R.columns)
    if start is None:
        return None, {"slot": slot, "kind": "error", "why": "净值全空"}
    blend = blend.where(blend.index >= start)
    names = {}
    for c in cols:
        try:
            import importlib
            names[c] = importlib.import_module("fund_lookup").fund_name(c) or c
        except Exception:  # noqa: BLE001
            names[c] = c
    return blend, {"slot": slot, "kind": "used", "codes": list(cols),
                   "names": names, "since": f"{start:%Y-%m-%d}",
                   "shares": {c: round(float(wts[c]), 4) for c in cols}}


def substitute_returns(rets: pd.DataFrame, holdings: dict,
                       min_obs: int = _SUB_MIN_OBS,
                       max_gap_days: int = _SUB_MAX_GAP) -> tuple[pd.DataFrame, dict]:
    """把面板里「项目默认标的」的收益列，换成我实际持有的基金。

    Returns:
        (新收益面板, ``{"used": [...], "skipped": [...]}``)。
        used/skipped 是给页面和自检看的：换了哪几只、哪几只没换成、为什么。

    ``corr`` = 我的基金和项目默认标的的日收益相关系数。偏低（<0.5）说明这个位置上放的
    基金和这个资产角色不是一回事（比如把黄金联接放在 A股位置），权重算出来不是用户想要的，
    自检会给黄项点名。
    """
    out = rets.copy()
    used: list[dict] = []
    skipped: list[dict] = []
    end = rets.index[-1] if len(rets) else None
    for slot in active(holdings):
        if slot not in rets.columns:
            continue
        blend, info = slot_returns(holdings, slot, min_obs, max_gap_days, end)
        info["label"] = slot_label(holdings, slot)
        if blend is None:
            if info.get("kind") != "default":
                skipped.append(info)
            continue
        b = blend.reindex(rets.index)
        base = rets[slot]
        pair = pd.DataFrame({"a": b, "b": base}).dropna()
        if len(pair) > 60:
            info["corr"] = round(float(pair["a"].corr(pair["b"])), 3)
        used.append(info)
        out[slot] = base.where(b.isna(), b)
    return out, {"used": used, "skipped": skipped}


def holdings_sig(hs: dict | None) -> str:
    """选基配置指纹：位置开关 + 每只基金的代码和位置内占比。

    用来给「按持仓算出来的策略权重」做缓存键：改了哪只基金就换指纹，缓存自动失效。
    接口层和 Streamlit 必须用同一个算法，否则一边刷新一边还拿旧权重。
    """
    out = []
    for s in sorted(hs or {}):
        h = hs[s] if isinstance(hs.get(s), dict) else {}
        out.append(f'{s}:{int(bool(h.get("on", True)))}:' + ",".join(
            f"{c}={x:.4f}" for c, x in zip(codes(h), share_of(h))))
    return ";".join(out)


def slot_weights(w: dict, holdings: dict) -> dict[str, float]:
    """策略权重（按资产 key）→ 落到我启用的位置上，合计 1。

    策略资产和我的位置大多一一对应，直接取用。对不上的两种情况：
    - 策略有、我没有位置（B-RP 的 bond_short）；
    - 我有位置但关掉了 / 没挂基金 / 一只都不持有（位置内占比全是 0）。
    这部分权重**先按比例分给同桶里还开着、且本身有目标的位置**（bond_short → credit），
    同桶一个都接不住（都关了，或都被趋势过滤清成 0）才全局归一。

    原来一律全局归一：B-RP 的短融 20% 被摊到股票、黄金上，算出来的已不是 B-RP。
    同桶里目标为 0 的位置不接：那是趋势过滤刚清掉的，不能靠这条路把它复活。
    """
    if not isinstance(w, dict):
        w = dict(w)      # 调用方传进来的可能是 pandas Series
    act, live = active(holdings), holding_slots(holdings)
    if not act:
        return {}
    if not live:
        return {s: 0.0 for s in act}
    raw = {s: float(w.get(s, 0) or 0) for s in live}
    # 策略 key 是基金代码、而这只基金挂在某个内置位置上（161119 挂在收益垫）→ 权重直接给那个位置
    left = {}
    for a, v in w.items():
        v = float(v or 0)
        if a in raw or v <= 0:
            continue
        s = slot_for_key(holdings, a)
        if s in raw:
            raw[s] += v
        else:
            left[a] = v
    for a, v in left.items():
        mates = [s for s in live if SLOT_BUCKET.get(s) == SLOT_BUCKET.get(a, a) and raw[s] > 0]
        base = sum(raw[s] for s in mates)
        if base <= 0:
            continue                         # 同桶接不住 → 留给下面的全局归一
        for s in mates:
            raw[s] += v * raw[s] / base
    total = sum(raw.values())
    if total <= 0:
        return {s: 0.0 for s in act}
    # 一只都不持有的位置显式给 0（含在返回值里），调用方不会 KeyError，权重也不会漏在它身上
    return {s: float(raw.get(s, 0.0)) / total for s in act}


def unplaced_assets(w: dict, holdings: dict) -> dict[str, str]:
    """策略里有权重、但在我这儿落不到同名位置上的资产 → 去向说明（换策略预览用）。

    ``{"bond_short": "并入收益垫(信用债)"}`` / ``{"xxx": "同桶无位置，按比例摊给全部位置"}``
    """
    if not isinstance(w, dict):
        w = dict(w)
    act = active(holdings)
    out: dict[str, str] = {}
    for a, v in w.items():
        if a in act or float(v or 0) <= 0 or slot_for_key(holdings, a) in act:
            continue
        mates = [s for s in act if SLOT_BUCKET.get(s) == SLOT_BUCKET.get(a, a)
                 and float(w.get(s, 0) or 0) > 0]
        out[a] = ("并入" + "、".join(SLOT_LABEL.get(s, s) for s in mates)) if mates \
            else "同桶无位置，按比例摊给全部位置"
    return out


def default_codes(holdings: dict) -> dict[str, str]:
    """项目默认代码（ETF_META），用于「项目默认基金同期收益」对照。

    自定义位置在 ETF_META 里没有条目，退回它自己挂的第一只 —— 那个位置本来就是围绕那只基金建的。
    """
    out = {}
    for s in active(holdings):
        code = ETF_META.get(s, {}).get("code", "")
        if not code:
            fs = codes(holdings.get(s, {}))
            code = fs[0] if fs else ""
        out[s] = code
    return out


def default_unit(code: str, otc: bool | None = None) -> str:
    """猜买卖单位：场外按份额申购，场内按股（100 股一手）。

    Args:
        code: 基金代码，兜底规则：0xxxxx 场外、5/15/16 开头场内
        otc: 由基金申购状态查出来的结论（fund_lookup 的 purchase 表），优先于兜底规则

    只是默认值，判断错了在「我的持仓」表里改「买卖单位」一列即可。
    """
    try:
        import importlib
        FL = importlib.import_module("fund_lookup")
        if otc is None and code:
            otc = FL.is_otc(code)
    except Exception:  # noqa: BLE001
        pass
    if otc is not None:
        return "份额" if otc else "股"
    return "份额" if str(code).startswith("0") else "股"


def is_otc(h: dict) -> bool:
    """场外基金（按份额/金额申购）→ True；场内（按股、100 股一手）→ False。"""
    return str(h.get("unit", "股")) == "份额"


def plan_invest(slots: list[dict], amount: float) -> list[dict]:
    """定投分配：把一笔新钱按目标权重分下去，**只买不卖**。

    和「再平衡」的区别在钱的总量：
    - 再平衡：总资产不变，把现有仓位调回目标比例，可能同时有买有卖；
    - 定投：新增一笔钱（先进现金），目标市值要按**投后总额**重算，
      谁差得多谁多拿，已经超配的位置一分不给，剩下的再按目标权重摊掉。

    首次定投（还没有持仓）时缺口正好是 ``w × amount``，退化成「按目标权重均分」。

    位置内占比 0 = 不准备持有（2026-11-20 用户口径）：这只**一分钱不给**，
    该位置的钱由同位置其余基金按比例分；整个位置一只都不持有时，这个位置
    当作不存在，它的权重让给还能买的位置（否则这笔钱会悬空分不完）。

    Args:
        slots: [{"slot": 位置 key, "w": 位置目标权重(0~1),
                 "mv": 该位置当前市值, "items": [{"code", "x"(位置内占比), ...}]}]
        amount: 这次投入的金额（元）

    Returns:
        [{"slot", "code", "x", "amount"}]，amount 合计 ≈ 传入金额。
    """
    amount = float(amount or 0)
    if amount <= 0 or not slots:
        return []

    def live_items(s: dict) -> list[dict]:
        """这个位置真正会拿钱的基金：x>0 才算，x 缺省按等权 1.0，0/负数直接排除。"""
        out = []
        for it in (s.get("items") or []):
            if not it.get("code"):
                continue
            x = it.get("x")
            x = 1.0 if x is None else float(x)
            if x > 0:
                out.append({"code": it["code"], "x": x})
        return out

    # 只有挂了基金、且净值齐全的位置才买得动；没挂基金/缺净值/全是 0% 的位置仍计入总市值
    # （它的钱是真实存在的），但它的那份预算要让给能买的位置，否则钱会分不完。
    buyable = [(s, live_items(s)) for s in slots]
    buyable = [(s, its) for s, its in buyable if its]
    if not buyable:
        return []
    wsum = sum(float(s.get("w") or 0) for s, _ in buyable)
    if wsum <= 0:                       # 权重全 0（策略没给）→ 均分，避免整笔钱没处去
        wsum = float(len(buyable))
        w_of = {s["slot"]: 1.0 / len(buyable) for s, _ in buyable}
    else:
        w_of = {s["slot"]: float(s.get("w") or 0) / wsum for s, _ in buyable}
    base = sum(float(s.get("mv") or 0) for s in slots)
    target_total = base + amount

    need = {s["slot"]: max(0.0, w_of[s["slot"]] * target_total - float(s.get("mv") or 0))
            for s, _ in buyable}
    tot_need = sum(need.values())
    if tot_need <= 0:                   # 全都超配（例如刚大跌后按市值算不再缺）→ 按权重摊
        alloc = {k: amount * w for k, w in w_of.items()}
    elif tot_need >= amount:            # 缺口比这笔钱还大 → 按缺口比例分
        alloc = {k: amount * v / tot_need for k, v in need.items()}
    else:                               # 缺口都补上还有剩 → 剩下的按目标权重摊
        left = amount - tot_need
        alloc = {k: need[k] + left * w_of[k] for k in need}

    out = []
    for s, items in buyable:
        a = float(alloc.get(s["slot"], 0.0))
        if a <= 0:
            continue
        xs = sum(it["x"] for it in items)          # 分子分母同一个口径，不会再翻倍
        for it in items:
            out.append({"slot": s["slot"], "code": it["code"], "x": it["x"],
                        "amount": a * it["x"] / xs})
    return out


def order_quantity(h: dict, amount: float, nav: float, fee_rate: float = 0.0) -> tuple[float, float]:
    """把目标金额换成可下单的数量与实际金额。

    场内：按 100 股取整；场外：按元，受最小申购金额限制（默认 1 元）。
    返回 (数量, 实际金额)；净值为 0/缺失时返回 (0, 0)。

    场外的 `amount` 是**实付金额**（含申购费），份额要扣掉费再除净值 —— 和
    `_trade_from_body` 的 `shares = (amount - fee) / nav` 同一口径。不传 `fee_rate`
    时按 0 处理，即「金额全用于买份额」（老调用点的行为不变）。
    """
    if not nav or nav <= 0 or amount <= 0:
        return 0.0, 0.0
    if is_otc(h):
        min_amt = float(h.get("min_amount") or 1.0)
        amt = amount if amount >= min_amt else (min_amt if amount > 0 else 0.0)
        return (amt * (1.0 - float(fee_rate or 0.0))) / nav, amt
    lot = int(h.get("lot") or 100)
    shares = int(amount / nav / lot) * lot
    return float(shares), shares * nav


def period_performance(daily: pd.DataFrame, flows: pd.Series | None = None,
                       freq: str = "Y") -> list[dict]:
    """账户按年 / 按月切段：每段赚了多少钱、收益率多少、期内最深回撤多少。

    daily：index 是日期，必须含 equity（总资产）和 nav（账户单位净值）。
      nav 是「总资产 ÷ 份额」，转入按当时净值折份额，所以 **nav 本身已经扣掉入金的影响**，
      `nav 末期 / nav 期初 − 1` 就是这段时间真实的收益率。
    flows：index 是日期、值是当天净入金（转入为正、转出为负）；缺省当 0。

    每段的算法：
      期初总资产 = 上一段最后一个交易日的总资产（第一段 = 当天总资产 − 当天净入金，
                   即「打钱进来之前」的账户，通常是 0）
      收益（元） = 期末总资产 − 期初总资产 − 期内净入金
      收益率     = 期末 nav / 期初 nav − 1（第一段期初 nav 取 1.0，账户建仓日按面值起步）
      期内回撤   = 期内 nav 相对「期内最高点」的最大跌幅（每段重新起算，不跨段累计）

    收益（元）和收益率各回答一个问题：前者是「这段时间账户多/少了多少钱」，
    后者是「不管中间加了多少钱，这份钱本身涨跌了几个点」。加了钱不等于赚了钱，
    所以两者一定对不上，表里要并排给。

    返回**最新的一段在前**，每项：period / start / end / eq0 / eq1 / flow / pnl / ret / mdd / days。
    """
    if daily is None or len(daily) == 0:
        return []
    d = daily.copy()
    if "equity" not in d.columns or "nav" not in d.columns:
        return []
    d = d.sort_index()
    f = (flows.reindex(d.index).fillna(0.0) if flows is not None
         else pd.Series(0.0, index=d.index))
    freq = "Y" if str(freq).upper().startswith("Y") else "M"
    key = pd.Series(d.index, index=d.index).dt.to_period(freq)
    out: list[dict] = []
    prev_eq = prev_nav = None
    for per, block in d.groupby(key, sort=True):
        eq = block["equity"].astype(float)
        nav = block["nav"].astype(float)
        flow = float(f.loc[block.index].sum())
        if prev_eq is None:
            # 第一段：期初 = 第一天总资产 − 当天入金（否则「刚转入就建仓」会被算成一笔收益）
            first_flow = float(f.loc[block.index[0]])
            eq0 = float(eq.iloc[0]) - first_flow
            nav0 = 1.0          # 建仓日按面值 1.0 起步，第一段把当天的手续费一起算进收益
        else:
            eq0, nav0 = prev_eq, prev_nav
        eq1 = float(eq.iloc[-1])
        nav1 = float(nav.iloc[-1])
        peak = nav.cummax()
        mdd = float((nav / peak - 1).min()) if len(nav) else 0.0
        out.append({
            "period": (f"{per.year}年" if freq == "Y" else f"{per.year}年{per.month}月"),
            "start": block.index[0], "end": block.index[-1],
            "eq0": eq0, "eq1": eq1, "flow": flow,
            "pnl": eq1 - eq0 - flow,
            "ret": (nav1 / nav0 - 1) if nav0 > 0 else 0.0,
            "mdd": mdd, "days": int(len(block)),
        })
        prev_eq, prev_nav = eq1, nav1
    return list(reversed(out))
