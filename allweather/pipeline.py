"""主流程编排 - 从数据到报告的 6 步流水线。

每步独立，可单独调用；run_full_pipeline 是默认编排。
"""
import time
import pandas as pd
from .data import load_panel, panel_returns

from .backtest import backtest_iv
from .data import load_hs300_pb, load_hs300_pe
from .risk import _precompute_percentile
from .stats import (
    perf_metrics, yearly_returns, event_returns,
    regime_returns, rolling_stats,
    block_bootstrap, d_significance,
    weight_stability, risk_contribution_time_varying,
)
from .config import (
    STRESS_EVENTS, OUTPUT_DIR,
    BUCKETS, BUCKET_GROUPS, CASH_TIERS,
    SP500_TREND_WINDOW, HS300_TREND_WINDOW, STRATEGY_PARAMS,
    V3C_ASSETS, V3B_RP_BUCKETS, V3B_RP_ASSETS,
    V3B_CON_ASSETS,
    RISK_PARITY_TARGET_VOL,
    RISK_PARITY_COV_WINDOW,
    REBAL_FREQ,
)
from . import reports
DOCS_DIR = OUTPUT_DIR.parent / "docs"
from .update_docs import save_docs_json, patch_index_html
from .strategy_b import backtest_b
from .types import Step3Metrics


def step_1_load_data():
    """Step 1: 加载历史数据（7 活跃资产 + ene 备选）。"""
    print("\n" + "─" * 60)
    print("Step 1/6: 加载历史数据")
    print("─" * 60)
    t0 = time.time()
    panel = load_panel()
    rets = panel_returns(panel)   # 不能 dropna()：会按短融起点把所有策略截到 2015
    print(f"  ok 数据期间: {panel.index.min().date()} ~ {panel.index.max().date()}")
    print(f"  ok 资产数: {panel.shape[1]}, 交易日数: {len(panel)}")
    print(f"  ok 用时: {time.time()-t0:.2f}s")
    return panel, rets


def strategy_backtest_kwargs(strategy: str, rebal_freq: str = "monthly") -> dict:
    """流水线和展示页共用的基础策略参数；不改变原有回测定义。"""
    if rebal_freq not in {"monthly", "biweekly", "weekly"}:
        raise ValueError(f"未知调仓频率: {rebal_freq}")
    common = dict(
        cash_ratio=0.0, nonferr_trend_window=75, wti_trend_window=75,
        # 沪深300 抄底已撤（2026-11，experiments/_hs300_nodip_ab.py：年化只差 0.01~0.04pp）
        hs300_value_dip=False, gold_dip_threshold=None, rebal_freq=rebal_freq,
    )
    if strategy == "V3-B 风险平价":
        params = dict(
            rp_buckets=V3B_RP_BUCKETS, rp_window=STRATEGY_PARAMS["rp"]["window"],
            gold_trend_filter=True, gold_trend_window=75,
            equity_trend_assets=["us_sp500", "hs300"],
            equity_trend_windows={"us_sp500": SP500_TREND_WINDOW, "hs300": HS300_TREND_WINDOW},
            target_vol=RISK_PARITY_TARGET_VOL, vol_target_window=RISK_PARITY_COV_WINDOW,
        )
    elif strategy == "V3-B 保守增强":
        params = dict(
            rp_window=STRATEGY_PARAMS["con"]["window"],
            max_w=STRATEGY_PARAMS["con"]["max_w"], weighting_method="inverse_vol",
            gold_dip_cap=0.20,
        )
    elif strategy == "V3c 多元":
        params = dict(
            assets=V3C_ASSETS, iv_window=STRATEGY_PARAMS["v3c"]["window"],
            max_w=STRATEGY_PARAMS["v3c"]["max_w"], min_w=STRATEGY_PARAMS["v3c"]["min_w"],
            gold_trend_filter=True, gold_trend_window=75, gold_dip_cap=0.20,
            equity_trend_assets=["us_sp500"], equity_trend_window=75,
        )
    else:
        raise ValueError(f"未知策略: {strategy}")
    return dict(common, **params)


STRATEGY_ASSETS = {"V3-B 风险平价": V3B_RP_ASSETS, "V3-B 保守增强": V3B_CON_ASSETS, "V3c 多元": V3C_ASSETS}


def strategy_window(rets: pd.DataFrame, strategy: str) -> pd.DataFrame:
    """策略自己的回测区间：从它用到的资产全部有收益的那天开始，只保留它用到的列。

    面板里短融（2015 起）之前是 NaN —— 只有风险平价用短融，所以只有它从 2015 开始；
    保守增强 / V3c 不用短融，照样从面板共同起点（2006-07）开始。
    """
    cols = [c for c in STRATEGY_ASSETS[strategy] if c in rets.columns]
    ok = rets[cols].notna().all(axis=1)
    if not ok.any():
        raise ValueError(f"{strategy}: 资产 {cols} 没有共同有数据的区间")
    return rets.loc[ok.idxmax():, cols]


def run_strategy_backtest(rets, strategy: str, rebal_freq: str = "monthly", **runtime):
    """只运行指定策略；runtime 用于流水线跟踪或复用 PB/PE，不负责写文件。"""
    kwargs = strategy_backtest_kwargs(strategy, rebal_freq)
    kwargs.update(runtime)
    r = strategy_window(rets, strategy)
    if strategy == "V3c 多元":
        return backtest_iv(r, **kwargs)
    return backtest_b(r, **kwargs)


# 实盘（网页 / 命令行）用的策略 key → 回测里的策略名
LIVE_STRATEGY = {"B-Con": "V3-B 保守增强", "B-RP": "V3-B 风险平价", "V3c": "V3c 多元"}
_NO_FILTERS = dict(nonferr_trend_window=0, wti_trend_window=0, gold_trend_filter=False,
                   equity_trend_assets=None, equity_trend_windows=None)
DEFAULT_HOLDING_INDICATOR_WINDOW = 30


def holding_trend_window(account: dict, code: str) -> int:
    """当前账户里，这只基金用于趋势过滤的 SMA 窗口；没有过滤返回 0。

    内置策略从 `strategy_backtest_kwargs` 反读，自定义策略从它保存的 `trend_map`
    反读，避免图表另写一份「沪深300=30、其他=75」的映射而和调仓信号漂移。
    自定义策略既允许用资产 key（hs300），也允许直接用基金代码（006131）作键。
    """
    from . import holdings as HG
    from . import strategies as ST
    from .config import ETF_META

    code = str(code or "")
    holdings = (account or {}).get("holdings") or {}
    slot, _ = HG.fund_meta(holdings, code)
    if slot is None:
        slot = next((a for a, m in ETF_META.items() if str(m.get("code")) == code), None)
    strategy = str((account or {}).get("strategy") or "B-Con")
    if strategy.startswith("custom:"):
        rec = ST.get(strategy.split(":", 1)[1]) or {}
        tm = {str(k): int(v or 0) for k, v in (rec.get("trend_map") or {}).items()}
        keys = [str(f.get("key") or "") for f in (rec.get("funds") or [])
                if str(f.get("code") or "") == code]
        for key in [code, *keys, slot]:
            if key and int(tm.get(str(key), 0) or 0) > 0:
                return int(tm[str(key)])
        return 0
    if strategy not in LIVE_STRATEGY or not slot:
        return 0
    kw = strategy_backtest_kwargs(LIVE_STRATEGY[strategy])
    windows = {
        "nonferr": int(kw.get("nonferr_trend_window") or 0),
        "ene": int(kw.get("wti_trend_window") or 0),
        # 旧账户把能源位置保存为 wti（501018），引擎里的新资产 key 是 ene。
        "wti": int(kw.get("wti_trend_window") or 0),
        "gold": int(kw.get("gold_trend_window") or 0) if kw.get("gold_trend_filter") else 0,
    }
    for asset in kw.get("equity_trend_assets") or []:
        tm = kw.get("equity_trend_windows") or {}
        windows[asset] = int(tm.get(asset, kw.get("equity_trend_window") or 0) or 0)
    return max(0, int(windows.get(slot, 0)))


def holding_indicator(account: dict, code: str) -> dict:
    """持仓详情的均线：所有选基基金都画；无策略过滤时用 SMA30 仅作走势参考。"""
    signal_window = holding_trend_window(account, code)
    window = signal_window or DEFAULT_HOLDING_INDICATOR_WINDOW
    return {"window": window, "label": f"SMA{window}", "signal": bool(signal_window)}


def live_target_weights(key: str, panel: pd.DataFrame | None = None,
                        holdings: dict | None = None,
                        info: dict | None = None) -> tuple[pd.Series, pd.Series]:
    """实盘目标权重 = 回测引擎「假如在面板最后一天调仓」算出来的那一行。

    原来实盘另有一套 compute_target_weights + apply_signal_overrides，规则和回测各写一份，
    已经对不上：风险平价漏了沪深300 30 日趋势过滤（2026-11-04 跌破，回测 0%、实盘 13.1%），
    三个策略都漏了原油 75 日趋势过滤，权重窗口也错开一天。现在只有回测引擎这一份规则。

    Args:
        holdings: 我的选基配置。给了就**按我实际持有的基金序列算**（006131 替 hs300、
            161119 替 credit…），而不是一律用项目默认的 8 只 ETF —— 换了联接基金以后
            波动率和均线都变了，权重本来就该跟着变（2026-11-16 用户要求「场内场外混合验证」）。
        info: 传一个 dict 进来，会被填上 ``{"used": [...], "skipped": [...]}``，
            说明哪几个位置换了、哪几个没换成、为什么。

    返回 (目标权重, 趋势过滤前的原始权重)，都已归一到 1（风险平价波动率超标时引擎会留现金，
    实盘不留现金，按比例摊回去）。原始权重只用来标注「哪个被过滤了、谁接收了」。
    """
    if panel is None:
        panel = load_panel(end=pd.Timestamp.today().strftime("%Y-%m-%d"))
    rets = panel_returns(panel)
    if holdings:
        from .holdings import substitute_returns
        rets, sub = substitute_returns(rets, holdings)
        if info is not None:
            info.update(sub)
    last = [rets.index[-1]]

    def _one(**extra):
        r = run_strategy_backtest(rets, LIVE_STRATEGY[key], track_weights=True, rebal_dates=last, **extra)
        w = r.weight_df.iloc[-1].astype(float)
        return w / w.sum() if float(w.sum()) > 0 else w

    return _one(), _one(**_NO_FILTERS)


def step_2_run_backtests(rets):
    """Step 2: 3 策略 × 3 现金档 = 9 回测（+2 动态现金 = 11）。"""
    print("\n" + "─" * 60)
    print("Step 2/6: 跑组合回测")
    print("─" * 60)
    t0 = time.time()
    # 预加载 PB/PE，避免每个回测内部重复加载
    hs300_pb_data = load_hs300_pb()
    hs300_pe_data = load_hs300_pe()
    hs300_pb_pct = _precompute_percentile(hs300_pb_data)
    hs300_pe_pct = _precompute_percentile(hs300_pe_data)
    nv_results = {}
    weight_history = {}
    signal_logs = {}
    n_rebal_total = 0

    from .backtest import adjust_nav_for_cash

    # 只保留运行时跟踪信息；基础策略定义与展示页共享。
    _common = dict(
        track_weights=True, track_signals=True,
        hs300_pb_data=hs300_pb_data, hs300_pe_data=hs300_pe_data,
        hs300_pb_pct=hs300_pb_pct, hs300_pe_pct=hs300_pe_pct,
    )

    def _store(name, nv_base, nv_dyn, n, wh, sl):
        nonlocal n_rebal_total
        nv_results[(name, "100% RP")] = nv_base
        if nv_dyn is not None:
            nv_results[(name, "动态")] = nv_dyn
        weight_history[name] = wh
        signal_logs[name] = sl
        n_rebal_total += n
        for tier_label, c in CASH_TIERS[1:]:
            nv_results[(name, tier_label)] = adjust_nav_for_cash(nv_base, c)

    # --- V3-B RP ---
    nv_base, nv_dyn, n, wh, sl = run_strategy_backtest(
        rets, "V3-B 风险平价", REBAL_FREQ, signal_label="V3-B 风险平价",
        track_dynamic_nav=True, **_common)
    _store("V3-B 风险平价(20d)", nv_base, nv_dyn, n, wh, sl)

    # --- V3-B Con ---
    nv_base, nv_dyn, n, wh, sl = run_strategy_backtest(
        rets, "V3-B 保守增强", REBAL_FREQ, signal_label="V3-B 保守增强",
        track_dynamic_nav=True, **_common)
    _store("V3-B 保守增强(20d)", nv_base, nv_dyn, n, wh, sl)

    # --- V3c 多元 ---
    nv_base, _, n, wh, sl = run_strategy_backtest(
        rets, "V3c 多元", REBAL_FREQ, signal_label="V3c 多元",
        track_dynamic_nav=False, **_common)
    _store("V3c 多元", nv_base, None, n, wh, sl)

    total = len(nv_results)
    print(f"  ok 完成 {total} 个回测")
    print(f"  ok 总调仓次数: {n_rebal_total}")
    print(f"  ok 用时: {time.time()-t0:.2f}s")
    return nv_results, weight_history, signal_logs


def step_3_compute_metrics(nv_results, rets, weight_history=None, signal_logs=None) -> Step3Metrics:
    """Step 3: 计算所有衍生指标。"""
    print("\n" + "─" * 60)
    print("Step 3/6: 计算衍生指标")
    print("─" * 60)
    t0 = time.time()
    rets_by_nv = {key: nv.pct_change().dropna() for key, nv in nv_results.items()}
    perf = {key: perf_metrics(nv, rets=rets_by_nv[key]) for key, nv in nv_results.items()}

    yearly = {}
    rc = {}
    regime = {}
    events = {}
    rolling = {}
    ws = {}
    rc_tv = {}

    # Pre-compute regime labels once (reused by all 3 strategies)
    regime_labels = None
    if "hs300" in rets.columns and "bond_10y" in rets.columns:
        qhs = rets["hs300"].resample("QE").apply(lambda x: (1 + x).prod() - 1)
        qbond = rets["bond_10y"].resample("QE").apply(lambda x: (1 + x).prod() - 1)
        regime_labels = pd.Series(index=qhs.index, dtype=object)
        for d in qhs.index:
            s = "股牛" if qhs[d] > 0 else "股熊"
            b = "债牛" if qbond[d] > 0 else "债熊"
            regime_labels[d] = f"{s}+{b}"

    for (p, tier), nv_s in nv_results.items():
        if "V3" in p and tier == "100% RP":
            yearly[p] = yearly_returns(nv_s, rets=rets_by_nv[(p, tier)])
            regime[p] = regime_returns(nv_s, regime_labels=regime_labels)
            events[p] = event_returns(nv_s, STRESS_EVENTS)
            rolling[p] = rolling_stats(nv_s, rets=rets_by_nv[(p, tier)])

    # 权重稳定性（使用 weight_history 中的动态权重）
    if weight_history:
        for p, wh in weight_history.items():
            ws[p] = weight_stability(wh)
            rc_tv[p] = risk_contribution_time_varying(wh, rets, BUCKETS)

    print(f"  ok 用时: {time.time()-t0:.2f}s")
    d_sig = {}
    for (p, tier), nv_s in nv_results.items():
        if tier == "100% RP":
            d_sig[p] = d_significance(nv_s, rets=rets_by_nv[(p, tier)])
    return {
        "perf": perf, "yearly": yearly, "risk_contrib": rc,
        "regime": regime, "events": events, "rolling": rolling,
        "d_sig": d_sig,
        "weight_stability": ws,
        "risk_contrib_tv": rc_tv,
    }


def step_4_bootstrap(rets, nv_results=None, weight_history=None):
    """Step 4: Block Bootstrap 蒙特卡洛模拟。

    用回测引擎输出的最后调仓权重作代理（复用 weight_history），
    不使用截尾窗口重算权重，避免重复计算。
    """
    print("\n" + "─" * 60)
    print("Step 4/6: Block Bootstrap 蒙特卡洛（1000 次 × 5 年）")
    print("─" * 60)
    t0 = time.time()

    boot = {}
    from .risk import hierarchical_rp_weights, inverse_vol_weights
    rp_buckets_boot_rp = {k: list(v) for k, v in V3B_RP_BUCKETS.items()}

    for (portfolio, tier), _nv in (nv_results or {}).items():
        if "V3" in portfolio and tier == "100% RP":
            if weight_history is not None and portfolio in weight_history:
                proxy_w = weight_history[portfolio].iloc[-1]
            else:
                boot_rets = rets
                if "保守增强" in portfolio:
                    proxy_w = inverse_vol_weights(
                        boot_rets[V3B_CON_ASSETS].tail(20), window=20, max_w=0.25, min_w=0.02)
                else:
                    proxy_w = hierarchical_rp_weights(
                        boot_rets[V3B_RP_ASSETS].tail(20), rp_buckets_boot_rp, 20,
                        0.20, 0.02, bucket_method="equal")
            rets_for_p = rets[list(proxy_w.index)].dropna()   # 短融 2015 前是 NaN，自举只用全资产都有数据的日子
            boot[portfolio] = block_bootstrap(proxy_w, rets_for_p)

    # 沪深300满仓基准
    hs300_w = pd.Series([1.0], index=["hs300"])
    boot["沪深300"] = block_bootstrap(hs300_w, rets[["hs300"]])

    print(f"  ok 用时: {time.time()-t0:.2f}s")
    return boot


def step_5_print_reports(metrics, boot, weight_history=None, signal_logs=None):
    """Step 5: 打印控制台报告。"""
    print("\n" + "─" * 60)
    print("Step 5/6: 输出报告")
    print("─" * 60)
    print()
    reports.print_perf_table(metrics["perf"])
    print()
    reports.print_d_significance(metrics.get("d_sig", {}))
    print()
    reports.print_yearly_table(metrics["yearly"])
    print()
    reports.print_risk_contribution(metrics["risk_contrib"])
    print()
    reports.print_risk_contribution(metrics.get("risk_contrib_tv", {}))
    print()
    reports.print_weight_stability_table(metrics.get("weight_stability", {}))
    print()
    if signal_logs:
        reports.print_signal_summary(signal_logs)
        print()
    reports.print_regime_table(metrics["regime"])
    print()
    reports.print_event_table(metrics["events"])
    print()
    reports.print_rolling_table(metrics["rolling"])
    print()
    reports.print_bootstrap_table(boot)
    print()
    reports.print_summary_recommendation(perf_results=metrics.get("perf"))


def step_6_save_outputs(nv_results, metrics, boot=None,
                         excel: bool = True, markdown: bool = True,
                         weight_history: dict = None,
                         signal_logs: dict = None,
                         benchmark_nv: pd.Series = None,
                         panel: pd.DataFrame = None):
    """Step 6: 保存净值曲线 / 汇总 JSON / 权重 CSV / Excel / Markdown。

    excel 和 markdown 都需要 boot（蒙特卡洛结果）。如果只想跑基础三件套，
    传 boot=None 并把两个开关关掉即可。
    """
    print("\n" + "─" * 60)
    print("Step 6/6: 保存结果文件")
    print("─" * 60)
    t0 = time.time()
    p1 = reports.save_nv_curves(nv_results)
    p2 = reports.save_summary_json(metrics["perf"])
    print(f"  ok {p1.name}")
    print(f"  ok {p2.name}")

    if signal_logs:
        all_logs = []
        for label, sl in signal_logs.items():
            sl_copy = sl.copy()
            sl_copy['label'] = label
            all_logs.append(sl_copy)
        combined = pd.concat(all_logs, ignore_index=True)
        sl_path = OUTPUT_DIR / "signal_log.csv"
        combined.to_csv(sl_path, index=False, encoding="utf-8-sig")
        print(f"  ok {sl_path.name}（信号触发日志，{len(combined)} 条）")

    if (excel or markdown) and boot is None:
        print("  [WARN] boot 结果缺失，跳过 Excel/Markdown 综合报告")
        excel = markdown = False

    # 从 weight_history 取最新一期权重填入持仓明细
    latest_weights = {}
    if weight_history:
        for strat_name, wh_df in weight_history.items():
            if wh_df is not None and len(wh_df) > 0:
                latest_weights[strat_name] = wh_df.iloc[-1]

    common_args = dict(
        nv_results=nv_results,
        perf_results=metrics["perf"],
        yearly_results=metrics["yearly"],
        rc_results=metrics.get("risk_contrib_tv", metrics["risk_contrib"]),
        regime_results=metrics["regime"],
        event_results=metrics["events"],
        rolling_results=metrics["rolling"],
        boot_results=boot,
        weights_dict=latest_weights,
        ws_results=metrics.get("weight_stability"),
        rc_tv_results=metrics.get("risk_contrib_tv"),
        signal_logs=signal_logs,
        d_sig_results=metrics.get("d_sig", {}),
    )

    if excel:
        try:
            from .excel_export import save_excel_report
            p4 = save_excel_report(**common_args)
            print(f"  ok {p4.name}（Excel 多 sheet 综合报告）")
        except ImportError as e:
            print(f"  [WARN] 跳过 Excel：{e}（请 pip install openpyxl）")
    if markdown:
        from .markdown_report import save_markdown_report
        p5 = save_markdown_report(**common_args)
        print(f"  ok {p5.name}（Markdown 综合报告）")

    # --- 权重历史 & 图表 ---
    if weight_history:
        from .charts import (
            plot_nav_and_dd, plot_all_tiers_nv,
            plot_rolling_returns, plot_monthly_returns_comparison,
            plot_yearly_returns, plot_weight_stack,
            plot_bootstrap_distribution,
            plot_yearly_bar,
        )
        for p, wh in weight_history.items():
            wh_path = OUTPUT_DIR / f"weight_history_{p.replace(' ', '_').replace('(', '').replace(')', '')}.csv"
            wh.to_csv(wh_path, encoding="utf-8-sig")
            print(f"  ok {wh_path.name}（{p} 权重历史）")

        plot_nav_and_dd(nv_results)                              # 无基准
        plot_nav_and_dd(nv_results, benchmark_nv=benchmark_nv)   # 带沪深300
        plot_all_tiers_nv(nv_results)
        plot_rolling_returns(metrics)
        plot_monthly_returns_comparison(nv_results)
        plot_yearly_returns(metrics, nv_results=nv_results)
        plot_weight_stack(weight_history)
        plot_bootstrap_distribution(boot, perf_results=metrics["perf"])
        plot_yearly_bar(metrics, nv_results=nv_results)
        print(f"  ok charts/（8 张图表）")

    # --- 同步 docs/data.json + 图表到 docs/charts/ ---
    save_docs_json(
        perf_results=metrics["perf"],
        yearly_results=metrics["yearly"],
        event_results=metrics["events"],
        regime_results=metrics["regime"],
        rolling_results=metrics["rolling"],
        boot_results=boot,
        weight_history=weight_history or {},
    )
    patch_index_html()

    import shutil
    chart_src = OUTPUT_DIR / "charts"
    chart_dst = DOCS_DIR / "charts"
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    chart_dst.mkdir(parents=True, exist_ok=True)
    # 先清后复制：charts.py 不再生成的旧图（如 +WTI 对比图）不残留
    for old in chart_dst.glob("*.png"):
        old.unlink()
    for f in chart_src.glob("*.png"):
        shutil.copy2(f, chart_dst / f.name)
    print(f"  ok docs/data.json + docs/charts/（GitHub Pages 同步）")

    # --- 同步 README.md / CLAUDE.md 占位符 ---
    from .update_docs import sync_readme_claude
    sync_readme_claude()

    print(f"  ok 输出目录: {p1.parent}")
    print(f"  ok 用时: {time.time()-t0:.2f}s")


def run_full_pipeline(excel: bool = True, markdown: bool = True,
                       note: str = ""):
    """跑完整流程：6 步串联。

    excel/markdown 控制是否在 step6 写综合报告（默认全开）。
    note 将写入实验日志（experiments.jsonl）。
    """
    overall = time.time()
    print("\n" + "=" * 60)
    print("  桥水全天候策略 · 中国版回测")
    print("=" * 60)

    panel, rets = step_1_load_data()
    nv_results, weight_history, signal_logs = step_2_run_backtests(rets)
    metrics = step_3_compute_metrics(nv_results, rets,
                                     weight_history=weight_history,
                                     signal_logs=signal_logs)
    boot = step_4_bootstrap(rets, nv_results=nv_results, weight_history=weight_history)
    step_5_print_reports(metrics, boot,
                         weight_history=weight_history,
                         signal_logs=signal_logs)
    hs300_nv = panel["hs300"] / panel["hs300"].iloc[0]
    step_6_save_outputs(nv_results, metrics, boot=boot,
                         excel=excel, markdown=markdown,
                         weight_history=weight_history,
                         signal_logs=signal_logs,
                         benchmark_nv=hs300_nv,
                         panel=panel)

    # 追加实验日志
    from .experiment_log import save_run
    log_path = save_run(metrics["perf"], metrics, conclusion=note)
    print(f"  ok {log_path.name}（实验日志）")

    print("\n" + "=" * 60)
    print(f"  完成！总耗时 {time.time()-overall:.1f}s")
    print("=" * 60)
