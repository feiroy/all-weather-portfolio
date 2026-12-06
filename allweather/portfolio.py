"""账户视图：一个账户的持仓、收益、调仓计划 —— 不依赖 Streamlit 的纯计算层。

H5 前端（api/server.py）和 Streamlit 版（streamlit_app/app.py）共用这一份：
账户重放、今日收益、调仓计划、结论、收益/本金指数、按入金节奏折算基准 —— 只在这里算，
两个前端只管展示，数字天然一致。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import pandas as pd

from . import holdings as HG
from . import fees as FEES
from .config import ETF_META

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "streamlit_app"))
import fund_lookup as FL  # noqa: E402

# 账户模型：只有「买入 / 卖出」，没有资金转入转出，账户本身不持有现金 ——
# 钱全部在基金里。本金（净投入）= Σ买入金额 − Σ卖出净额，由买卖直接推导。
# 下面两个常量仅用于「忽略」历史台账里遗留的资金流水，不再参与任何计算。
MONEY_IN = ("转入", "入金")
MONEY_OUT = ("转出", "出金")
LEGACY_MONEY = MONEY_IN + MONEY_OUT


def _at_ts(stamp) -> float:
    try:
        return float(stamp or 0)
    except (TypeError, ValueError):
        return 0.0


def _at_text(stamp) -> str:
    """行情取数时间戳 → `11/17 13:02`（页面用它区分「净值日」和「行情时间」）。"""
    v = _at_ts(stamp)
    return time.strftime("%m/%d %H:%M", time.localtime(v)) if v > 0 else ""


def min_order(tgt_amt: float, asset: float = 0.0) -> float:
    """单只基金值不值得单独下一笔。

    门槛按**账户规模**的 0.5% 定，不是按这一只的目标金额 —— 后者对重仓惩罚过重：
    161119 目标 6.7 万，5% 就是 3,377 元，欠配 2,500 也不提示（2026-11-16 用户：
    「怎么不提示我买入 161119」）。传了 asset 用前者，没传退回旧口径（兼容 streamlit）。
    """
    if asset > 0:
        return max(100.0, abs(asset) * 0.005)
    return max(1.0, abs(tgt_amt) * 0.05)


class Portfolio:
    """acct：账户文件内容（含 trades / holdings）；target_w：资产 key → 目标权重（策略算好的）。"""

    def __init__(self, acct: dict, target_w):
        self.has_acct = acct is not None
        self.acct = acct or {}
        self.holdings = ({s: HG._norm_slot(v) for s, v in self.acct["holdings"].items()}
                         if self.acct.get("holdings") else HG._default_holdings())
        self.panel = HG.nav_panel(self.holdings)
        self._navcache: dict[str, pd.Series] = {}
        self._rawcache: dict[str, pd.DatetimeIndex] = {}
        self._priceraw: dict[str, pd.DatetimeIndex] = {}
        # 场外买入的份额要按成交日净值重算（见 _fix_otc_buy_nav）—— 必须在重放、
        # held_on、卖出手数校验之前统一改好，否则同一笔买入在每个地方份额不一样。
        self.trades = self._fix_otc_buy_nav(list(self.acct.get("trades") or []))
        self.first_trade: dict[str, pd.Timestamp] = {}
        for t in self.trades:
            if t.get("side") not in ("买入", "卖出"):
                continue
            try:
                d = pd.Timestamp(t["date"])
            except Exception:  # noqa: BLE001
                continue
            c = str(t.get("code") or "")
            if c and (c not in self.first_trade or d < self.first_trade[c]):
                self.first_trade[c] = d
        # 场内实时价：估值口径要跟券商 App 一致（能变现的是市价，不是净值）。
        # 放在重放之前取，重放最后一天才能直接用市价算市值 —— 这样曲线终点、头卡总资产、
        # 收益日历三者是同一口径，不会各差一个折溢价。失败就空着退回净值。
        self._trade_codes = sorted({str(t.get("code") or "") for t in self.trades} - {""})
        self._spot: dict[str, dict] = {}
        self._spot_at = 0.0
        self.daily, self.pos, self.cost, self.cash, self.units = self._replay()
        self.last = self.panel.index[-1] if len(self.panel) else pd.Timestamp.today().normalize()
        self.slot_w = HG.slot_weights(target_w, self.holdings)
        self.active_codes = {c for s in HG.active(self.holdings) for c in HG.codes(self.holdings[s])}
        self.cfg_codes = set(HG.all_codes(self.holdings))
        self.plan = self._plan()
        self.used_spot = bool(self._spot)        # 这份 plan 是不是市价口径（见 api 层的缓存判断）

    def spot_ready(self) -> bool:
        """行情现在到位了没有（会触发一次 2 秒节流的取数）。"""
        return bool(self.spot)


    # ------------------------------------------------------------ 净值
    def _spot_prices(self) -> dict[str, dict]:
        """场内 ETF 的二级市场价（券商口径）。取不到的代码不会出现在结果里。

        **不阻塞**：缓存里有就用，没有就先按净值算一遍、后台去补（`quote.spots_now`）。
        这个函数在每次构造 Portfolio 时都会跑，同步等行情会把整个服务拖住。
        """
        if not self._trade_codes:
            return {}
        try:
            from . import quote as QUOTE
            return QUOTE.spots_now(self._trade_codes)
        except Exception:  # noqa: BLE001  —— 行情挂了就退回净值，绝不让页面 500
            return {}

    @property
    def spot(self) -> dict[str, dict]:
        """行情快照。**每次都问一遍**，不把构造时那一份存死。

        api 层会把 Portfolio 实例缓存好几分钟（`_P`），构造时行情可能还没拉回来 ——
        存死就等于市价永远不生效（2026-11-16 实测：接口里 spot=False、页面上净值口径）。
        底层是内存字典查询，2 秒节流一次，代价可以忽略。
        """
        now = time.time()
        if now - self._spot_at > 2.0:
            self._spot_at, self._spot = now, self._spot_prices()
        return self._spot

    def px_now(self, code: str, col: pd.Series) -> tuple[float, float]:
        """(当前价, 昨日同口径价)。场内取市价，场外/取不到取净值。

        两个价格必须同口径：拿市价配净值算「今日收益」，会把折溢价当成当天涨跌。
        所以市价那条用行情给的当日涨跌幅反推昨收。
        """
        nav_px = float(col.iloc[-1]) if len(col) else 0.0
        nav_prev = float(col.iloc[-2]) if len(col) > 1 else nav_px
        if self._is_otc(code):
            return nav_px, nav_prev
        q = self.spot.get(str(code))
        if not q or nav_px <= 0:
            return nav_px, nav_prev
        px = float(q["price"])
        chg = q.get("chg")
        try:
            chg = float(chg) if chg is not None else None
        except (TypeError, ValueError):
            chg = None
        prev = (px / (1.0 + chg)) if (chg is not None and chg > -1) else nav_prev
        return px, prev

    def quote_at(self, code: str | None = None) -> str:
        """场内实时价是什么时候取的（`11/17 13:02`）；没有实时价就返回空串。

        **为什么页面上要有两个日期**：`asof` 是净值面板的最后一天（场外基金当天的
        净值 21:00 后才公布），而场内 ETF 的市值 / 收益率是按二级市场实时价算的。
        同一个「今日收益」里，场内那部分已经是今天的行情、场外那部分还停在上一净值日，
        只写一个日期就会像算错了 —— 2026-11-17 用户：「30 年国债 ETF 这个收益率是
        今天的，为啥数据展示还是 16 号」。

        取的是**这份 plan 算价时用的那一份行情**（item 上的 `spot_at`），不是「现在几点」：
        接口层会把 Portfolio 缓存几分钟，拿当前时间去配几分钟前的价，就又对不上了。
        """
        rows = [x for x in self.plan["rows"] if x.get("spot")] if code is None else \
               [x for x in self.items() if x["code"] == code and x.get("spot")]
        stamps = [_at_ts(x.get("spot_at")) for x in rows]
        stamps = [s for s in stamps if s > 0]
        return _at_text(max(stamps)) if stamps else ""

    def _is_otc(self, code: str) -> bool:
        """本账户里是不是**场外**持有 —— 看配置的买卖单位，不看有没有场内行情。

        161119 是 LOF，场内有报价，但用户是场外申购的、赎回也按净值。拿它的市价估值
        会凭空多出一个折价（2026-11-16 实测 -0.09%，账户级差 57 元）。
        """
        meta = HG.fund_meta(self.holdings, code)[1]
        return HG.is_otc(meta) if meta else HG.default_unit(code) == "份额"

    def nav(self, code: str) -> pd.Series:
        if code in self.panel.columns:
            col = self.panel[code].dropna()
            if len(col):
                return col
        if code not in self._navcache:
            self._navcache[code] = HG.nav_series(code)
        return self._navcache[code]

    def raw_dates(self, code: str) -> pd.DatetimeIndex:
        """真正公布过净值的日子（面板做过 ffill，拿它判断「当天有没有净值」永远为真）。"""
        if code not in self._rawcache:
            try:
                s = HG.nav_series(code)
                self._rawcache[code] = pd.DatetimeIndex(s.dropna().index) if len(s) else pd.DatetimeIndex([])
            except Exception:  # noqa: BLE001
                self._rawcache[code] = pd.DatetimeIndex([])
        return self._rawcache[code]

    def nav_published(self, code: str) -> pd.Series:
        """只保留**真正公布过净值**的那些日子（把面板 ffill 出来的点全部去掉）。

        净值面板为了对齐交易日会一路 ffill：场外基金当天净值 21:00 后才出，图就会多出
        一段「把昨天复制成今天」的水平线，tooltip 还把 11/17 的净值标成 11/18
        —— 2026-11-18 用户：「都没数据的情况下你不能瞎画，把 17 号的结果当成 18 号的结果」。

        估值（px_on / nav_on）仍然用 ffill 后的面板：份额要按最新净值计价，
        没有新净值时沿用上一份是对的。**画图**才需要这份「只有真数据」的序列。
        """
        col = self.nav(code)
        raw = self.raw_dates(code)
        if not len(col) or not len(raw):
            return col
        return col.loc[col.index.isin(raw)]

    def nav_on(self, code: str, day) -> float | None:
        col = self.nav(code)
        if not len(col):
            return None
        sub = col.loc[:pd.Timestamp(day)]
        return float(sub.iloc[-1]) if len(sub) else None

    def nav_exact(self, code: str, day) -> float | None:
        """那天**真的公布过**的净值；没公布就返回 None（`nav_on` 会往前 ffill 到上一份）。

        场外买入的份额必须按成交日净值算，而 `nav_on` 在净值没出时会悄悄拿上一交易日的
        净值顶上 —— 11/16 买入只能拿到 11/13 的 1.8157（实际 11/16 是 1.8129），
        份额少算 52 份、007467 多算 110 份，一直错到 2026-12-01 与东财对账才发现。
        这个函数用来区分「这是当天的净值」和「这是 ffilled 出来的旧净值」。
        """
        d = pd.Timestamp(day)
        raw = self.raw_dates(code)
        if not len(raw) or d not in raw:
            return None
        col = self.nav(code)
        if d in col.index:
            v = float(col.loc[d])
            return v if v > 0 else None
        return self.nav_on(code, d)

    def nav_date_on(self, code: str, day) -> pd.Timestamp | None:
        """`nav_on(code, day)` 那个数**实际是哪一天**的净值。

        记账页要把它显示出来：11/16 买入时页面拿到的净值其实是 11/13 的，
        只写「净值 1.8157」看不出这是旧值，用户就照着记了（2026-12-01 对账才发现）。
        """
        raw = self.raw_dates(code)
        if not len(raw):
            return None
        sub = raw[raw <= pd.Timestamp(day)]
        return sub[-1] if len(sub) else None

    def _fix_otc_buy_nav(self, trades: list[dict]) -> list[dict]:
        """场外买入：份额按**成交日公布的净值**重算，金额不动。

        起因（2026-12-01 与东方财富对账）：11/16 买入，那天净值 21:00 后才公布，记账页
        只能拿到 ffill 出来的 11/13 旧净值 —— 161119 记 1.8157（实际 1.8129）少 52 份，
        007467 记 1.6528（实际 1.6801）多 110 份，账户累计虚高 87 元，其中 007467 的
        −163.50 亏损被算成了 +18.99。

        净值还没出时保持记录值，等它公布后下一次加载自动纠正（自愈，不依赖前端）。
        场内不处理：那边的「nav」本来就是真实成交价，收盘价跟它无关。
        """
        out = []
        for t in trades:
            t = dict(t)
            code = str(t.get("code") or "")
            sh, px = float(t.get("shares") or 0), float(t.get("nav") or 0)
            if t.get("side") == "买入" and code and sh > 0 and px > 0 and self._is_otc(code):
                real = self.nav_exact(code, t.get("date"))
                if real and abs(real - px) > 1e-9:
                    t["shares"] = sh * px / real     # 金额 sh*px 不变，只换净值
                    t["nav"] = real
            out.append(t)
        return out

    def px_on(self, code: str, day) -> float | None:
        """某个交易日的**估值价**：场内取当日收盘市价，场外取净值。

        历史点原来一律按净值估（`nav_on`），于是同一条曲线里「今天按市价、昨天以前按
        净值」，折溢价的变化被算成当天涨跌。用户拿市价手算就会对不上 —— 2026-11-17：
        「把市价也填进去，我计算的时候需要用市值计算，因为场内用的是市价计算的收益」。
        场内 `data/price_*.csv` 本来就有历史收盘价，没有理由历史用另一个口径。
        """
        if self._is_otc(code):
            return self.nav_on(code, day)
        try:
            p = HG.price_series(code)
            if len(p):
                sub = p.loc[:pd.Timestamp(day)]
                if len(sub):
                    v = float(sub.iloc[-1])
                    if v > 0:
                        return v
        except Exception:  # noqa: BLE001  取不到就退回净值，绝不因此让整个账户算不出来
            pass
        return self.nav_on(code, day)

    def live_px_day(self, code: str, day) -> bool:
        """这一天的「实时市价」是不是就是当天的价（场内 ETF）。

        收盘价序列（data/price_*.csv）要等行情落盘，总是比实时行情晚一步：15:00 收盘后
        实时价已经是收盘价，但 `price_dates` 里还没有这一天。这时候收益其实已经算得出来，
        不能因为「还没落盘」就显示待更新 —— 2026-11-18 用户：「净值都收到了，但是收益
        算不出来？」。场外没有实时价，只能等净值，所以直接返回 False。
        """
        if self._is_otc(code):
            return False
        q = self.spot.get(str(code)) or {}
        at = _at_ts(q.get("at"))
        if at <= 0:
            return False
        return pd.Timestamp(at, unit="s").normalize() == pd.Timestamp(day).normalize()

    def price_series_live(self, code: str) -> pd.Series:
        """场内收盘价序列 + 当天的实时价（收盘价 CSV 落盘晚，图不能因此少一天）。

        `price_*.csv` 由行情任务批量写，比实时行情慢一步：头上「场内市价 110.65（11/18 21:05）」
        已经有了，市价走势却停在 11/17 —— 用户看到的就是「图怎么没画出来」（2026-11-18）。
        """
        s = HG.price_series(code)
        if self._is_otc(code):
            return s
        q = self.spot.get(str(code)) or {}
        px = float(q.get("price") or 0)
        at = _at_ts(q.get("at"))
        if px <= 0 or at <= 0:
            return s
        day = pd.Timestamp(at, unit="s").normalize()
        if len(s) and day <= s.index[-1]:
            return s
        return pd.concat([s, pd.Series([px], index=pd.DatetimeIndex([day]))])

    def price_dates(self, code: str) -> pd.DatetimeIndex:
        """真正有收盘价的日子（场内）；场外返回净值日期。`state` 用它判断当天有没有价。"""
        if self._is_otc(code):
            return self.raw_dates(code)
        if code not in self._priceraw:
            try:
                s = HG.price_series(code)
                self._priceraw[code] = pd.DatetimeIndex(s.dropna().index) if len(s) else pd.DatetimeIndex([])
            except Exception:  # noqa: BLE001
                self._priceraw[code] = pd.DatetimeIndex([])
        return self._priceraw[code]

    # ------------------------------------------------------------ 重放（app.py::_replay_holdings）
    def _replay(self):
        created = self.acct.get("created")
        p = self.panel
        idx = p.index[p.index >= pd.Timestamp(created)] if (len(p) and created) else pd.DatetimeIndex([])
        if len(idx) == 0:
            idx = p.index[-1:] if len(p) else pd.DatetimeIndex([])
        capital = float(self.acct.get("capital") or 0)
        if len(idx) == 0:
            return pd.DataFrame(), {}, {}, capital, capital
        buckets: dict = {}
        for t in self.trades:
            try:
                d = pd.Timestamp(t.get("date"))
            except Exception:  # noqa: BLE001
                continue
            buckets.setdefault(idx[min(int(idx.searchsorted(d)), len(idx) - 1)], []).append(t)
        # cash 恒为 0：账户不留钱，买入即投入、卖出即收回（见文件头账户模型说明）。
        # units/last_nav 只用于备查的时间加权净值 nav_twr。
        cash, units, last_nav = 0.0, max(1e-9, capital), 1.0
        pos: dict[str, float] = {}
        cost: dict[str, float] = {}
        rows = []
        prev_mv: dict[str, float] = {}
        self.by_day = {}          # 日期 → {代码: (收益元, 收益率%, 状态, 动作)}（收益日历点开某天用）
        for d in idx:
            flow: dict[str, float] = {}
            bought: dict[str, list] = {}   # 代码 → [当日买入份额, 当日买入金额]（仅场外建仓当日按成交价估值）
            for t in buckets.get(d, []):
                code = str(t.get("code", "") or "")
                sh = float(t.get("shares", 0) or 0)
                px = float(t.get("nav", 0) or 0)
                fee = float(t.get("fee", 0) or 0)
                side = t.get("side")
                if side == "买入" and code and sh > 0:
                    if px <= 0:
                        px = self.nav_on(code, d) or 0
                    # 场外份额已在 __init__ 的 _fix_otc_buy_nav 里按成交日净值改好，
                    # 这里拿到的就是「金额 / 成交日净值」，不用再算一遍。
                    # 买入 = 往组合里投钱（账户不经手现金），本金随之增加
                    amt = sh * px + fee
                    units += amt / (last_nav if last_nav > 0 else 1.0)
                    flow[code] = flow.get(code, 0.0) + amt
                    prev = pos.get(code, 0.0)
                    cost[code] = ((prev * cost.get(code, 0.0) + amt) / (prev + sh)) if (prev + sh) > 0 else px
                    pos[code] = prev + sh
                    b = bought.setdefault(code, [0.0, 0.0])
                    b[0] += sh
                    b[1] += amt - fee        # 只算买入价那部分，手续费不进估值基准
                elif side == "卖出" and code and sh > 0:
                    if px <= 0:
                        px = self.nav_on(code, d) or 0
                    # 卖出 = 把钱拿回口袋（不留在账户里），本金随之收回
                    net = sh * px - fee
                    units = max(1e-9, units - net / (last_nav if last_nav > 0 else 1.0))
                    flow[code] = flow.get(code, 0.0) - net
                    pos[code] = pos.get(code, 0.0) - sh
                    if pos[code] <= 1e-9:
                        pos.pop(code, None)
                        cost.pop(code, None)
                # 历史台账里遗留的「转入 / 转出」：本模型没有资金进出，直接忽略
            # 最后一天（也就是「今天」）用实时市价：场内 ETF 能变现的是二级市场价。
            # 更早的日子用当日收盘价（`px_on`）—— 和最后一天同一个口径，否则曲线里
            # 「昨天以前按净值、今天按市价」，折溢价的变化会被算成某一天的涨跌。
            is_last = d == idx[-1]
            cur_mv: dict[str, float] = {}
            for c, sh in pos.items():
                v = self.px_now(c, self.nav(c))[0] if is_last else self.px_on(c, d)
                if not v:
                    continue
                # 只有**场外**买入当天不承担涨跌：成交价就是当日净值（T 日净值），
                # 当天收益 = −手续费。之前 11/16 那天凭空记 −205.60，一半是因为场外
                # 用了 11/13 的旧净值当成交价，换了净值就没了。
                # **场内不能这么干**（2026-12-02 用户：「场内买的时候是当天的市价，当天
                # 就有收益，不要改错了」）：ETF 是按盘中市价成交的，当天收盘价与成交价
                # 的差就是真实盈亏，照常按收盘价估值（下面 sh * v 那条路）。
                b = bought.get(c) if self._is_otc(c) else None
                if b and b[0] > 0:
                    bsh = min(float(b[0]), sh)
                    cur_mv[c] = float(b[1]) * (bsh / float(b[0])) + (sh - bsh) * v
                else:
                    cur_mv[c] = sh * v
            mv = sum(cur_mv.values())
            day = {}
            for code in set(prev_mv) | set(cur_mv) | set(flow):
                if code in pos and code not in cur_mv:
                    continue
                a, b, f = prev_mv.get(code, 0.0), cur_mv.get(code, 0.0), flow.get(code, 0.0)
                pnl, base = b - a - f, a + max(f, 0.0)
                raw = self.price_dates(code)
                act = "" if abs(f) < 1e-9 else ("买入" if f > 0 else ("清仓" if code not in pos else "卖出"))
                # 「有价可算」= 有交易（当天必然有成交价）/ 净值已公布 / 收盘价已落盘 /
                # 场内今天的实时价就是当天的价。只看收盘价序列会把「净值到了、收盘价还
                # 没落盘」误判成待更新，把已经算好的那句收益藏起来（2026-11-18）。
                has_px = (bool(act) or d in raw or d in self.raw_dates(code)
                          or (is_last and self.live_px_day(code, d)))
                state = "" if has_px else ("待更新" if (not len(raw) or d > raw[-1]) else "无净值")
                day[code] = (pnl, (pnl / base * 100) if base > 0 else None, state, act)
            self.by_day[d] = day
            prev_mv = cur_mv
            eq = cash + mv          # cash 恒 0：账户不留钱，总资产就是持仓市值
            last_nav = eq / units if units > 0 else 1.0
            # nav_twr：时间加权单位净值（买入按当时净值折份额），备查；页面上的 nav 是「收益 / 本金」口径
            # net_in：当日净投入变化（买入 + / 卖出 −），直接取自上面已算好的 flow，
            # 保证与重放逻辑（含 nav 缺失时的行情回退）完全一致，不另行重算。
            rows.append({"date": d, "equity": eq, "cash": cash, "market": mv, "nav_twr": last_nav,
                         "net_in": float(sum(flow.values()))})
        daily = pd.DataFrame(rows).set_index("date")
        # 本金 = 累计净投入（买入 − 卖出），完全由买卖推导，不依赖 capital / 资金流水
        inv = daily.pop("net_in").cumsum()
        peak = float(inv.max()) if len(inv) else 0.0
        daily["invested"] = inv
        daily["pnl"] = daily["equity"] - inv
        # 收益 / 本金口径的指数（app.py::_money_index）：今天的值 = 持有收益率
        daily["nav"] = (1.0 + daily["pnl"] / peak) if peak > 0 else 1.0
        return daily, pos, cost, cash, units

    def flows(self, idx) -> pd.Series:
        """每日净投入变化：买入 +（金额含费）、卖出 −（净额扣费）。

        账户没有资金转入转出，本金就是「还押在基金里的钱」，所以直接由买卖推导。
        历史台账里遗留的「转入 / 转出」记录一律忽略。
        """
        out = pd.Series(0.0, index=idx)
        if not len(idx):
            return out
        for t in self.trades:
            side = t.get("side")
            if side not in ("买入", "卖出"):
                continue
            try:
                d = pd.Timestamp(t.get("date"))
            except Exception:  # noqa: BLE001
                continue
            i = min(int(idx.searchsorted(d)), len(idx) - 1)
            sh, px = float(t.get("shares", 0) or 0), float(t.get("nav", 0) or 0)
            fee = float(t.get("fee", 0) or 0)
            if sh <= 0 or px <= 0:
                continue
            out.iloc[i] += (sh * px + fee) if side == "买入" else -(sh * px - fee)
        return out

    def invested_now(self) -> float:
        """当前净投入（= 还押在基金里的本金）。"""
        v = 0.0
        for t in self.trades:
            side = t.get("side")
            if side not in ("买入", "卖出"):
                continue
            sh, px = float(t.get("shares") or 0), float(t.get("nav") or 0)
            fee = float(t.get("fee") or 0)
            if sh <= 0 or px <= 0:
                continue
            v += (sh * px + fee) if side == "买入" else -(sh * px - fee)
        return v

    # ------------------------------------------------------------ 今日（app.py::_held_day）
    def held_day(self, code, shares, px, px_prev, prev_day=None) -> tuple[float, float | None]:
        """老持仓的当日价差盈亏。**当天新买的这里返 0**，别拿它做「今日收益」。

        它算的是 (今价 − 昨收) × 份额，前提是「昨天就有这些份额」。今天才建仓的
        没有这一段，所以只能给 0 —— 于是页面会显示「今日收益 —、今日收益率 —」，
        看着像没算出来（2026-11-16 用户：「这个为啥展示不出来」）。
        当天买入的真实盈亏是「今市值 − 买入金额」，见 `_today_total` / `by_day`。
        """
        shares, px, px_prev = float(shares or 0), float(px or 0), float(px_prev or 0)
        if shares <= 0 or px <= 0:
            return 0.0, None
        f = self.first_trade.get(str(code))
        if f is not None and prev_day is not None and f > pd.Timestamp(prev_day):
            return 0.0, None
        return (px - px_prev) * shares, ((px / px_prev - 1) * 100 if px_prev > 0 else None)

    def _today_total(self) -> float:
        """整个账户今天的盈亏 = 市值变化 − 当日净流入（= 收益日历里那一格）。

        这个口径对「今天刚建仓」也成立：昨市值 0、流入 = 买入金额，
        今日盈亏 = 今市值 − 买入金额 = 建仓后的浮动盈亏，和券商 App 一致。
        """
        return float(sum(r[0] for r in self.by_day.get(self.last, {}).values()))

    # ------------------------------------------------------------ 调仓计划（app.py::_hg_plan）
    def _plan(self, slot_w: dict | None = None) -> dict:
        """slot_w：换一套位置目标权重算（「换策略」前的预览）；缺省用账户跟随的策略。"""
        sw = self.slot_w if slot_w is None else slot_w
        h, cash = self.holdings, float(self.cash or 0)
        # 这一轮估值用的是哪份行情：`px_now` 内部拿的是同一份（`spot` 有 2 秒节流），
        # 所有行的 `spot_at` 因此和页面上的价严格对应 —— 显示「行情 11/17 13:02」
        # 就必须真的是 13:02 那个价算出来的数，不能拿「现在几点」糊上去。
        sp = self.spot
        mv_by_slot, seen = {}, set()
        for s in HG.active(h):
            v = 0.0
            for code in HG.codes(h[s]):
                if code in seen:
                    continue
                sh = float(self.pos.get(code, 0) or 0)
                if sh <= 0 or code not in self.panel.columns:
                    continue
                col = self.panel[code].dropna()
                if len(col):
                    v += sh * self.px_now(code, col)[0]
                    seen.add(code)
            if v > 0:
                mv_by_slot[s] = v
        asset = float(sum(mv_by_slot.values())) + cash
        rows, orders, by_code = [], [], {}
        buy_total = sell_total = mv_total = 0.0
        counted: dict[str, str] = {}
        for s in HG.active(h):
            funds = HG.funds(h[s])
            if not funds:
                continue
            tgt_w = float(sw.get(s, 0) or 0)
            tgt = tgt_w * asset
            items = []
            for f, x in zip(funds, HG.share_of(h[s])):
                code = f["code"]
                col = self.panel[code].dropna() if code in self.panel.columns else pd.Series(dtype=float)
                px, px_prev = self.px_now(code, col)
                sh = float(self.pos.get(code, 0) or 0)
                cst = float(self.cost.get(code, 0) or 0)
                items.append({"f": f, "x": float(x), "code": code, "px": px, "px_prev": px_prev,
                              "nav_px": (float(col.iloc[-1]) if len(col) else 0.0),
                              "spot": bool(not self._is_otc(code) and (sp.get(code) or {}).get("price")),
                              "spot_at": ((sp.get(code) or {}).get("at") if not self._is_otc(code) else None),
                              "px_prev_day": (col.index[-2] if len(col) > 1 else None),
                              "shares": sh, "cost": cst, "mv": sh * px, "dup": counted.get(code),
                              "pl": ((px / cst - 1) if (cst > 0 and px > 0) else None)})
                counted.setdefault(code, s)
            slot_mv = sum(it["mv"] for it in items if not it["dup"])
            mv_total += slot_mv
            slot_w = (slot_mv / asset) if asset else 0.0
            # 位置里有「占比 0」的基金（2026-11-20 用户口径：0 = 不准备持有）→ 必须重排：
            # 它要清仓，同位置的其余基金接下这笔钱，不能因为「位置整体看着没偏」就不动。
            has_zero = any(it["x"] <= 0 for it in items)
            moved = has_zero or abs(tgt - slot_mv) >= max(1.0, asset * 0.005)
            for i, it in enumerate(items):
                f = it["f"]
                clear = it["x"] <= 0
                diff = (tgt * it["x"] - it["mv"]) if moved else 0.0
                side, qty, amt, note, liq = "", 0.0, 0.0, "", False
                if it["px"] <= 0:
                    note = "缺净值"
                elif it["dup"]:
                    note = f'已在「{HG.slot_label(h, it["dup"])}」计入'
                elif clear:
                    # 占比 0：目标市值就是 0，有份额就卖光，且不受最小下单金额拦（否则零股永远清不掉）
                    if it["shares"] > 0:
                        qty, amt = float(it["shares"]), float(it["shares"]) * it["px"]
                        side, sell_total, liq = "卖出", sell_total + amt, True
                    else:
                        note = "占比 0，不持有"
                elif not moved or abs(diff) < min_order(tgt * it["x"], asset):
                    note = ""
                else:
                    # 场外买入：diff 是实付金额，份额要扣掉申购费；卖出是赎回费，不在这里扣
                    qty, amt = HG.order_quantity(
                        f, abs(diff), it["px"],
                        float(FEES.get(it["code"]).get("buy_rate") or 0.0) if diff > 0 else 0.0)
                    if qty <= 0:
                        note = "不足一手"
                    elif diff > 0:
                        side, buy_total = "买入", buy_total + amt
                    else:
                        side, sell_total = "卖出", sell_total + amt
                        liq = bool(it["shares"] > 0 and qty >= it["shares"] * (1 - 1e-9))
                it.update({"slot": s, "side": side, "qty": qty, "amount": amt, "note": note, "liq": liq,
                           "otc": HG.is_otc(f), "w_now": (0.0 if it["dup"] else it["mv"] / asset) if asset else 0.0,
                           "w_tgt": tgt_w * it["x"], "dev": ((slot_w - tgt_w) if i == 0 else 0.0),
                           "slot_w": slot_w, "slot_tgt_w": tgt_w, "slot_first": i == 0, "slot_n": len(items)})
                rows.append(it)
        # 账户不留现金：买入只能由「卖出到账 + 现金」支付。
        # 原来不校验：卖出 0、现金 0 时照样给出「买入 ¥1,967」，钱没有出处 ——
        # 用户只能理解成「系统又要我加钱」，或者怀疑比例算错了。2026-11-17 用户：
        # 「昨天买的时候是按推荐比例买的，怎么又要买 1960」。
        # 缺口按「能用的钱」等比缩减，缩到不足一手 / 低于最低申购的直接不下单，行上写明原因。
        avail = sell_total + cash
        need = max(0.0, buy_total - avail)
        if need > 0.005:
            k = (avail / buy_total) if buy_total > 0 else 0.0
            for it in [x for x in rows if x["side"] == "买入"]:
                rate = float(FEES.get(it["code"]).get("buy_rate") or 0.0)
                qty, amt = HG.order_quantity(it["f"], it["amount"] * k, it["px"], rate)
                if qty <= 0 or amt <= 0:
                    it.update({"side": "", "qty": 0.0, "amount": 0.0,
                               "note": f"这轮没钱买（卖出 {sell_total:,.0f} + 现金 {cash:,.0f} 不够）"})
                else:
                    it.update({"qty": qty, "amount": amt,
                               "note": f"钱只够买这么多（总缺口 ¥{need:,.0f}，要补走「新钱怎么分」）"})
        # 下单行与买卖合计从 rows 重建（上面可能刚缩减过）
        orders, by_code, buy_total, sell_total = [], {}, 0.0, 0.0
        for it in rows:
            if not it["side"]:
                continue
            it["liq"] = bool(it["liq"]) if it["side"] == "卖出" else False
            orders.append({"date": f"{self.last:%Y-%m-%d}", "slot": it["slot"], "code": it["code"],
                           "side": it["side"], "shares": round(float(it["qty"]), 4),
                           "nav": round(it["px"], 4), "fee": 0.0, "amount": float(it["amount"]),
                           "liq": it["liq"]})
            by_code[it["code"]] = {"side": it["side"], "amount": float(it["amount"]), "qty": float(it["qty"])}
            if it["side"] == "买入":
                buy_total += float(it["amount"])
            else:
                sell_total += float(it["amount"])
        other_mv = {c: sh * self.px_now(c, self.nav(c))[0]
                    for c, sh in self.pos.items() if sh > 0 and c not in self.active_codes}
        other = [{"code": c, "mv": v, "in_cfg": c in self.cfg_codes} for c, v in other_mv.items() if v > 0]
        total = mv_total + sum(o["mv"] for o in other) + cash
        base = self.invested_now()
        return {"asset": asset, "cash": cash, "mv": mv_total, "mv_all": mv_total + sum(o["mv"] for o in other),
                "total": total, "other": other, "rows": rows, "orders": orders, "by_code": by_code,
                "has_acct": self.has_acct, "need": need,
                "buy": buy_total, "sell": sell_total, "today": self._today_total(),
                "pnl": (total - base) if base > 0 else 0.0,
                "pnl_pct": ((total / base - 1) if base > 0 else 0.0)}

    # ------------------------------------------------------------ 结论（app.py::_plan_status）
    def status(self) -> dict:
        p = self.plan
        if p["orders"]:
            liq = [o for o in p["orders"] if o.get("liq")]
            return {"kind": "orders", "n": len(p["orders"]), "buy": p["buy"], "sell": p["sell"],
                    "liq": len(liq), "liq_amt": sum(o["shares"] * o["nav"] for o in liq)}
        over = sorted([it for it in p["rows"] if it.get("slot_first") and abs(it.get("dev") or 0) >= 0.005],
                      key=lambda it: -abs(it["dev"]))
        if not over:
            return {"kind": "calm"}
        w = over[0]
        return {"kind": "stuck", "n": len(over), "max_dev": abs(w["dev"]), "slots": [it["slot"] for it in over],
                "gap": abs(w["dev"]) * p["asset"], "lot": w["px"] * int(w["f"].get("lot") or 100),
                "need": float(p.get("need") or 0.0),
                "note": w.get("note") or ""}

    # ------------------------------------------------------------ 给前端的结构
    def other_item(self, code: str, why: str) -> dict:
        nv = self.nav(code)
        px, px_prev = self.px_now(code, nv)
        sh, cst = float(self.pos.get(code, 0) or 0), float(self.cost.get(code, 0) or 0)
        meta = HG.fund_meta(self.holdings, code)[1] or {}
        sp = self.spot
        q = None if self._is_otc(code) else (sp.get(code) or {})
        return {"code": code, "f": meta, "slot": why, "x": 1.0, "slot_n": 1, "px": px, "px_prev": px_prev,
                "nav_px": (float(nv.iloc[-1]) if len(nv) else 0.0),
                "spot": bool(q and q.get("price")), "spot_at": (q or {}).get("at"),
                "px_prev_day": (nv.index[-2] if len(nv) > 1 else None), "shares": sh, "cost": cst, "mv": sh * px,
                "pl": ((px / cst - 1) if (cst > 0 and px > 0) else None),
                "otc": HG.is_otc(meta) if meta else (HG.default_unit(code) == "份额"),
                "w_now": (sh * px / self.plan["total"]) if self.plan["total"] else 0.0, "w_tgt": None,
                "side": "", "qty": 0.0, "amount": 0.0, "note": "", "why": why, "dev": 0.0, "slot_first": True}

    def items(self) -> list[dict]:
        out = list(self.plan["rows"])
        for o in self.plan["other"]:
            out.append(self.other_item(o["code"], "位置已关闭" if o.get("in_cfg") else "不在配置里"))
        return out

    def holding(self, it: dict) -> dict:
        """一只基金 → 前端行（数值不格式化，前端自己排版）。"""
        code = it["code"]
        held = it["shares"] > 0
        # 今日盈亏取收益日历里今天那一格（市值变化 − 当日净流入）。
        # 不用 held_day：那条公式要「昨天就有这些份额」，当天建仓的只能给 0，
        # 页面就成了「今日收益 —、今日收益率 —」，用户以为算不出来。
        row = self.by_day.get(self.last, {}).get(str(code))
        day, day_pct = (row[0], row[1]) if row else (None, None)
        # 今天净值还没出时，上面那两个数其实是「0（还没动）」—— 直接写「+0.00」就是在撒谎。
        # 把状态一起给前端，让那两格显示「待更新」（2026-11-18 用户：数据没出来之前不要显示 0）。
        day_state = (row[2] if row else "") if held else ""
        hold = it["mv"] - it["shares"] * it["cost"]
        return {"code": code, "name": str(it["f"].get("name") or FL.fund_name(code) or code),
                "slot": HG.slot_label(self.holdings, it["slot"]), "otc": bool(it["otc"]),
                "unit": "份" if it["otc"] else "股", "slot_n": it.get("slot_n", 1), "x": it.get("x", 1.0),
                "dup": bool(it.get("dup")), "held": held, "shares": it["shares"], "px": it["px"],
                # px 是估值用的价（场内=市价），nav_px 是基金净值 —— 两个都要给前端：
                # 「最新净值」那格显示 nav_px，「场内市价」显示 px，不能互相顶替
                "nav_px": it.get("nav_px"), "spot": bool(it.get("spot")),
                "cost": it["cost"], "mv": it["mv"], "day": day if held else None,
                "day_pct": day_pct if held else None, "day_state": day_state,
                "hold": hold if held else None,
                "hold_pct": (it["pl"] * 100 if (held and it["pl"] is not None) else None),
                # 场内那几格的数字是按实时市价算的，日期得跟着一起给：页面写「最新净值
                # 109.6706」是 11/16 的，「场内市价 110.11」是 11/17 13:02 的，两个价
                # 不同日却很近，不标日期就会被读成同一个时点。
                "quote_at": (_at_text(it.get("spot_at")) if it.get("spot") else ""),
                "w_now": it["w_now"], "w_tgt": it.get("w_tgt"), "why": it.get("why", ""),
                "side": it.get("side", ""), "amount": it.get("amount", 0.0), "qty": it.get("qty", 0.0),
                "liq": bool(it.get("liq")), "note": it.get("note", "")}

    def month_curve(self) -> dict:
        """资产首页那条收益走势：**累计持有收益**（不归零），末点 = 头卡 pnl / pnl_pct。

        2026-12-02 用户：「这个曲线现在看来不合适了，起点当成 0」。原来把窗口首日
        归一化成 0%，读数只是「这段时间涨了多少」；窗口首日恰好是建仓当天时（新账户
        不足一个月，i0 被压到 0），那天已经亏了 296 元，曲线却从 0.0000% 起，
        于是「近一月 +735 元」和头卡「持有收益 +439 元」永远差一个起点亏损。
        现在改为逐日累计口径：
        - ret   = 当日累计持有收益率(%) = pnl / 当日累计本金（invested）
        - money = 当日累计持有收益（元）
        末点与 `summary()` 的 pnl_pct / pnl 同值；起点不做任何归一化。
        """
        d = self.daily
        if len(d) < 2:
            return {"dates": [], "ret": [], "money": [], "full": False, "since": ""}
        # 今天一条真实数据都没出时，最后一行只是昨天的复制，别画成「今天走平」
        if len(d) > 2 and self.summary().get("today_state") == "待更新":
            d = d.iloc[:-1]
        pnl, inv = d["pnl"].astype(float), d["invested"].astype(float)
        i0 = int(pnl.index.searchsorted(pnl.index[-1] - pd.DateOffset(months=1), side="right")) - 1
        i0 = max(0, min(i0, len(pnl) - 2))
        seg_p, seg_i = pnl.iloc[i0:], inv.iloc[i0:]
        dates = [f"{x:%Y-%m-%d}" for x in seg_p.index]
        return {"dates": dates,
                # 本金为 0 的那天（窗口内才建仓）没有收益率可言，写 0 也不撒谎：pnl 同为 0
                "ret": [round(float(p) / float(i) * 100 if i > 0 else 0.0, 4)
                        for p, i in zip(seg_p, seg_i)],
                "money": [round(float(p), 2) for p in seg_p],
                # 窗口起点就是账户第一条净值 = 建仓以来（不足一个月），前端据此写标题
                "full": i0 == 0, "since": dates[0] if dates else ""}

    def summary(self) -> dict:
        p = self.plan
        prev = p["total"] - p["today"]
        # 今天还有几只持仓没出净值：这时 today 只是「已知那几只的涨跌之和」，
        # 不能让它平平地显示成 0（2026-11-18 用户：数据没出来之前显示待更新）。
        last_day = self.by_day.get(self.last) or {}
        pending = [c for c, v in last_day.items() if v[2] and float(self.pos.get(c, 0) or 0) > 0]
        held_n = sum(1 for c in self.pos if float(self.pos.get(c, 0) or 0) > 0)
        # 三态，别一刀切：全都没出 = 「待更新」；出了一部分 = 照常给数 + 小字说明几只没更新；
        # 都出了 = 正常（2026-11-18 用户：「要展示也行，但后面需要有小字，展示是部分基金未更新」）
        today_state = "" if not pending else ("待更新" if len(pending) >= held_n else "部分")
        return {"total": p["total"], "today": p["today"], "today_pct": (p["today"] / prev * 100) if prev > 0 else 0.0,
                "today_state": today_state, "today_pending": len(pending),
                "pnl": p["pnl"], "pnl_pct": p["pnl_pct"] * 100, "cash": p["cash"],
                "asof": f"{self.last:%Y-%m-%d}", "created": self.acct.get("created"),
                # asof 是净值日，quote_at 是场内实时价的取数时间 —— 两者不是一天，
                # 页面必须分开写（见 quote_at 的说明）
                "quote_at": self.quote_at(),
                "n_funds": len({r["code"] for r in p["rows"] if r["shares"] > 0}) + len(p["other"])}

    def slot_options(self) -> list[dict]:
        """记一笔可选的基金（app.py::_hg_slot_options）：参与调仓的在前，关掉的位置、已删的代码在后。"""
        out, off = [], []
        for s in HG.slots_of(self.holdings):
            on = bool(self.holdings.get(s, {}).get("on", True))
            for f in HG.funds(self.holdings.get(s, {})):
                (out if on else off).append({"slot": s, "code": f["code"], "name": f.get("name") or FL.fund_name(f["code"]) or f["code"],
                                             "slot_label": HG.slot_label(self.holdings, s) + ("（位置已关闭）" if not on else ""),
                                             "unit": "股" if str(f.get("unit") or HG.default_unit(f["code"])) == "股" else "份"})
        out += off
        have = {o["code"] for o in out}
        for c, sh in self.pos.items():
            if c not in have and float(sh or 0) > 0:
                out.append({"slot": "", "code": c, "name": FL.fund_name(c) or c, "slot_label": "已删除的位置",
                            "unit": "股" if HG.default_unit(c) == "股" else "份"})
        return out

    def held_on(self, code: str, day) -> float:
        held = 0.0
        for t in self.trades:
            if str(t.get("code") or "") != str(code) or str(t.get("date") or "") > str(day):
                continue
            if t.get("side") == "买入":
                held += float(t.get("shares") or 0)
            elif t.get("side") == "卖出":
                held -= float(t.get("shares") or 0)
        return held

    def trades_of(self, code: str | None = None) -> list[dict]:
        out = []
        for i, t in enumerate(self.trades):
            if code and str(t.get("code") or "") != code:
                continue
            sh, nv, fee = float(t.get("shares") or 0), float(t.get("nav") or 0), float(t.get("fee") or 0)
            side = t.get("side")
            amt = sh if side in MONEY_IN + MONEY_OUT else (sh * nv + fee if side == "买入" else sh * nv - fee)
            out.append({"i": i, "date": t.get("date"), "side": side, "code": t.get("code") or "",
                        "name": (FL.fund_name(str(t.get("code"))) or t.get("code") or "") if t.get("code") else "",
                        "shares": sh, "nav": nv, "fee": fee, "amount": amt})
        return sorted(out, key=lambda r: (str(r["date"]), r["i"]), reverse=True)


    # ------------------------------------------------------------ 新钱怎么分（app.py::_calc_dca）
    def dca(self, amount: float, prices: dict | None = None) -> dict:
        """一笔新钱怎么买：按目标比例分，给出能直接照着下单的清单和步骤（建仓也走这里）。

        2026-11-14 用户「操作的时候应该提示下，否则不知道怎么买」后改：
        - 场内按**最接近目标**取整（原来一律向下：511130 目标 2 万、一手 1.1 万 → 只给 1 手，
          30 年国债比策略少 9pp），场内价格优先用现价（``prices``），取不到才用净值；
        - 取整多出 / 少出的钱、场内佣金，全部由**最大那笔场外**兜底（``absorb``），整笔钱刚好花完；
          没有场外可兜底时退回向下取整，剩下的钱如实写进「剩下」；
        - 每行带 ``step``（①场内 ②场外 ③兜底）和 ``how``（怎么下这一笔），整体给 ``steps``。
        """
        prices = prices or {}
        slots, meta, dead = {}, {}, []
        for it in self.plan["rows"]:
            g = slots.setdefault(it["slot"], {"slot": it["slot"], "w": float(it["slot_tgt_w"]), "mv": 0.0, "items": []})
            g["mv"] += float(it["mv"])
            if it["px"] <= 0:
                dead.append(it["code"])
                continue
            g["items"].append({"code": it["code"], "x": float(it["x"])})
            meta[it["code"]] = it

        def fee_of(otc: bool, code: str, amt: float) -> float:
            if amt <= 0:
                return 0.0
            if not otc:
                return round(max(amt * FEES.COMMISSION_RATE, FEES.COMMISSION_MIN), 2)
            r = FEES.get(code).get("buy_rate") or 0.0
            return round(amt * r, 2)

        def rate_of(code: str) -> float:
            """场外申购费率：份额要按「金额扣掉费」算，不能拿实付金额直接除净值。"""
            return float(FEES.get(code).get("buy_rate") or 0.0)

        items = []
        for a in HG.plan_invest(list(slots.values()), float(amount)):
            m = meta.get(a["code"])
            if not m:
                continue
            otc = HG.is_otc(m["f"])
            q = float(prices.get(m["code"]) or 0) if not otc else 0.0
            items.append({"m": m, "otc": otc, "want": float(a["amount"]), "x": a["x"],
                          "px": q if q > 0 else float(m["px"]), "px_src": "现价" if q > 0 else "净值",
                          "lot": int(m["f"].get("lot") or 100), "qty": 0.0, "amt": 0.0})
        exch = [it for it in items if not it["otc"]]
        otcs = sorted([it for it in items if it["otc"]], key=lambda it: -it["want"])
        absorb = otcs[0] if otcs else None
        for it in exch:
            unit = it["px"] * it["lot"]
            lots = int(round(it["want"] / unit)) if absorb else int(it["want"] / unit)
            it["qty"], it["amt"] = float(lots * it["lot"]), lots * unit
        for it in otcs[1:]:
            it["qty"], it["amt"] = HG.order_quantity(it["m"]["f"], it["want"], it["px"],
                                                     rate_of(it["m"]["code"]))
        if absorb:
            floor_amt = float(absorb["m"]["f"].get("min_amount") or 1.0)

            def rest() -> float:
                return (float(amount) - sum(i["amt"] + fee_of(False, i["m"]["code"], i["amt"]) for i in exch)
                        - sum(i["amt"] for i in otcs[1:]))
            # 场内向上取整太多、兜底那笔不够了 → 从「多买最多」的那只场内开始一手一手退回
            while rest() < floor_amt and any(i["amt"] > 0 for i in exch):
                worst = max((i for i in exch if i["amt"] > 0), key=lambda i: i["amt"] - i["want"])
                worst["qty"] -= worst["lot"]
                worst["amt"] = worst["qty"] * worst["px"]
            absorb["amt"] = max(0.0, round(rest(), 2))
            # 兜底这笔的 amt 是「付出去多少钱」（含申购费），份额得扣掉费再除净值 ——
            # 和 `_trade_from_body` 的 shares = (amount - fee) / nav 同一口径，
            # 否则页面给的份数比 App 确认的多（161119 费率 0.08%，10 万建仓会多出 30 份）
            absorb["qty"] = ((absorb["amt"] - fee_of(True, absorb["m"]["code"], absorb["amt"]))
                             / absorb["px"] if absorb["px"] > 0 else 0.0)

        rows, buy, lost, fee_tot = [], 0.0, 0.0, 0.0
        gap = sum(i["amt"] - i["want"] for i in exch)          # 场内取整差（正 = 多买）
        for it in exch + otcs[1:] + ([absorb] if absorb else []):
            m, f, amt = it["m"], it["m"]["f"], it["amt"]
            fee = fee_of(it["otc"], m["code"], amt)
            name = str(f.get("name") or FL.fund_name(m["code"]) or m["code"])
            note, how, step = "", "", 0
            if amt <= 0:
                lost += 0.0 if absorb else it["want"]
                # 备注只写「为什么买不了」，一行说完；钱去哪了看兜底那笔的金额
                note = (f"一手 ¥{it['px'] * it['lot']:,.0f} · 这次不买"
                        if absorb and not it["otc"] else
                        (f'最低申购 ¥{float(f.get("min_amount") or 1):,.0f}' if it["otc"]
                         else f"一手 ¥{it['px'] * it['lot']:,.0f}"))
            elif not it["otc"]:
                step = 1
                how = "券商 App 买入，按市价挂单"
                if abs(amt - it["want"]) >= it["px"] * it["lot"] * 0.05:
                    note = f"目标 ¥{it['want']:,.0f} · {'多' if amt > it['want'] else '少'} ¥{abs(amt - it['want']):,.0f}"
            elif it is absorb:
                step = 3
                how = "最后一笔：把剩下的钱全部买入这只，15:00 前下单按当天净值成交"
                if abs(amt - it["want"]) >= 1:
                    note = f"含取整差 ¥{abs(gap):,.0f}"
            else:
                step = 2
                how = "基金 App 按金额买入，15:00 前下单按当天净值成交"
            if amt > 0:
                buy += amt + (fee if not it["otc"] else 0.0)
                fee_tot += fee
            # 下单要能照着抄：场内给「手」，场外给「金额」（2026-11-21 用户
            # 「买入需要加上多少手以及市价和费用，场内的按手，场外的按金额」）。
            # 场内的 amt 只是成交额，佣金要另付，所以实付 = amt + fee；
            # 场外的 amt 本身就是实付（含申购费，份额已按扣费后算）。
            rows.append({"code": m["code"], "name": name,
                         "slot": HG.slot_label(self.holdings, m["slot"]), "otc": it["otc"],
                         "unit": "份", "want": it["want"], "amount": amt, "qty": float(it["qty"]),
                         "px": it["px"], "px_src": it["px_src"], "fee": fee, "step": step, "how": how,
                         "lots": None if it["otc"] else int(round(it["qty"] / it["lot"])),
                         "lot": it["lot"], "lot_size": (it["px"] * it["lot"]) if not it["otc"] else 0.0,
                         "fee_kind": "申购费" if it["otc"] else "佣金",
                         "fee_rate": (rate_of(m["code"]) if it["otc"] else FEES.COMMISSION_RATE),
                         "pay": (amt + fee) if (amt > 0 and not it["otc"]) else amt,
                         "w_tgt": m["slot_tgt_w"], "x": it["x"], "slot_n": m["slot_n"], "note": note})
        rows.sort(key=lambda r: (r["step"] == 0, r["step"]))
        steps = []
        if any(r["step"] == 1 for r in rows):
            steps.append("先买场内：成交价会变，先买它们，看到实际花了多少再算最后一笔")
        if any(r["step"] == 2 for r in rows):
            steps.append("再买场外：按下面的金额直接下单")
        last = next((r for r in rows if r["step"] == 3), None)
        if last:
            steps.append(f"最后买「{last['name']}」：用剩下的全部钱买，取整差额和佣金都在这一笔里")
        steps.append("每买完一笔，回来点「记一笔」，金额和手续费照 App 的成交确认抄")
        return {"rows": rows, "buy": buy, "lost": lost, "fee": fee_tot, "steps": steps,
                "n": sum(1 for r in rows if r["qty"] > 0),
                "after": self.plan["total"] + float(amount), "dead": dead}

    # ------------------------------------------------------------ 体检（app.py::_acct_health_view）
    def health(self) -> dict:
        rows = [r for r in self.plan["rows"] if float(r["shares"] or 0) > 0]
        if not rows:
            return {"items": [], "bad": [], "days": 0}
        nm = lambda r: str(r["f"].get("name") or r["code"])
        slot_w: dict[str, float] = {}
        for r in rows:
            slot_w[r["slot"]] = slot_w.get(r["slot"], 0.0) + float(r["w_now"] or 0)
        worst = min((r for r in rows if r.get("pl") is not None), key=lambda r: r["pl"], default=None)
        dev = max((r for r in rows if r.get("slot_first")), key=lambda r: abs(float(r["dev"] or 0)), default=None)
        nav = self.daily["nav"].astype(float) if len(self.daily) else pd.Series(dtype=float)
        mdd = float((nav / nav.cummax() - 1).min()) if len(nav) > 1 else None
        items = []

        def add(label, now, line, over, why, bad):
            items.append({"label": label, "now": now, "line": line, "over": over if bad else "正常", "why": why, "bad": bool(bad)})

        # 集中度按「策略目标」判，不按固定的 25% / 50%。
        # 原来那条「最大仓位 25%」是把股票账户「别押单只个股」的常识搬过来了，但风险平价
        # 本来就靠债券吃大头（sim-c01062 信用债 61.3%，策略目标 62.2%，偏离只有 −0.8pp），
        # 用 25% 卡它等于天天红灯，还建议「再挂一只同类基金」——同一资产再拆一只，风险一分
        # 没降，只多付一份管理费。真正该判的是「实际离目标有多远」，也就是这一条。
        # 显示上把「谁 / 占多少 / 目标多少」写全，占比本身仍然一眼可见。
        if dev is not None:
            _d = float(dev["dev"])
            cur = float(slot_w.get(dev["slot"], 0.0))
            tgt = cur - _d
            n_in = sum(1 for r in rows if r["slot"] == dev["slot"])
            who = nm(dev) if n_in == 1 else f"{HG.slot_label(self.holdings, dev['slot'])}（{n_in} 只）"
            add("最大偏离", f"{cur * 100:.1f}%（{who}，目标 {tgt * 100:.1f}%，{_d * 100:+.1f}pp）", "±5pp", "该调了",
                "实际权重离策略目标已经到了这个程度，再放下去就是凭感觉持仓；调多少看「调仓」",
                abs(_d) >= 0.05)
        # 账户不存钱（cash 恒 0），没有「现金占比」这项体检
        add("最大回撤", f"{mdd * 100:.2f}%（账户 {len(self.daily)} 天）" if mdd is not None else "—", "12%", "超线",
            "从最高点回落的最大幅度，越深越考验能不能拿住", mdd is not None and mdd <= -0.12)
        if worst is not None:
            add("单只最大浮亏", f"{worst['pl'] * 100:.2f}%（{nm(worst)}）", "15%", "超线",
                "只说明这一只买贵了，不等于该卖；先看是整体下跌还是它自己的问题", float(worst["pl"]) <= -0.15)
        return {"items": items, "bad": [i for i in items if i["bad"]], "days": len(self.daily)}

    # ------------------------------------------------------------ 收益：每天的数 + 当日明细
    def period(self) -> dict:
        d = self.daily
        if len(d) < 1:
            return {"dates": [], "nav": [], "pnl": [], "day": [], "detail": {}, "funds": {}}
        fl = self.flows(d.index)
        day = d["equity"].astype(float).diff() - fl
        names, detail = {}, {}
        for dt, rows in self.by_day.items():
            out = []
            for c, (pnl, pct, state, act) in rows.items():
                if c not in names:
                    names[c] = FL.fund_name(c) or c
                out.append([c, round(float(pnl), 2), None if pct is None else round(float(pct), 4), state, act])
            if out:
                detail[f"{dt:%Y-%m-%d}"] = sorted(out, key=lambda r: -r[1])
        # 最后一天是市价口径（见 _replay），而 equity 的前一天还是净值 —— 直接相减会把
        # 折溢价的变化算成当天涨跌。用当日明细合计盖掉，跟用户点开格子看到的数一致。
        if len(day) > 1:
            rows = detail.get(f"{d.index[-1]:%Y-%m-%d}")
            if rows:
                day.iloc[-1] = sum(r[1] for r in rows)
        return {"dates": [f"{x:%Y-%m-%d}" for x in d.index],
                "nav": [round(float(v), 6) for v in d["nav"]],
                "pnl": [round(float(v), 2) for v in d["pnl"]],
                "day": [None if pd.isna(v) or i == 0 else round(float(v), 2) for i, v in enumerate(day)],
                "detail": detail, "funds": names}

    # ------------------------------------------------------------ 对比：同样的入金节奏买基准
    def bench_index(self, bench) -> pd.Series:
        if bench is None or len(bench.dropna()) < 2 or not len(self.daily):
            return pd.Series(dtype=float)
        b = bench.dropna().sort_index()
        idx = self.daily.index[self.daily.index >= b.index[0]]
        if len(idx) < 2:
            return pd.Series(dtype=float)
        bb = b.reindex(b.index.union(idx)).ffill().reindex(idx)
        fl = self.flows(idx)
        fl.iloc[0] += float(self.acct.get("capital") or 0)
        val = (fl / bb).cumsum() * bb
        inv = fl.cumsum()
        return 1.0 + (val - inv) / (float(inv.max()) or 1.0)


def close_trade_idx(trades: list[dict], tol: float = 1e-6) -> set[int]:
    """哪些卖出把这只基金的份额清成了 0（台账打「清仓」标；同 app.py::_close_trade_idx）。"""
    out, held, items = set(), {}, []
    for k, t in enumerate(trades or []):
        if t.get("side") not in ("买入", "卖出") or float(t.get("shares") or 0) <= 0:
            continue
        try:
            items.append((pd.Timestamp(t.get("date")), k, t))
        except Exception:  # noqa: BLE001
            continue
    for _d, k, t in sorted(items, key=lambda x: (x[0], x[1])):
        c, sh = str(t.get("code") or ""), float(t.get("shares") or 0)
        if t.get("side") == "买入":
            held[c] = held.get(c, 0.0) + sh
            continue
        after = held.get(c, 0.0) - sh
        if held.get(c, 0.0) > tol and after <= tol:
            out.add(k)
        held[c] = 0.0 if after <= tol else after
    return out


def asset_meta(asset: str) -> dict:
    return ETF_META.get(asset, {})
