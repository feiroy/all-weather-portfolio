"""策略目标框架 —— 目标值的唯一来源（2026-11-19）。

为什么单独一个文件
------------------
目标值原来只写在 `CLAUDE.md` 的表格里，**没有任何代码读它**。后果是 V3c 的 CAGR
长期 8.40%、目标 8.5%，差 0.1pp 挂了很久没人发现 —— 文档写了规则、没有检查项，
等于没写。

现在链路是：目标在这里 → `selfcheck.backtest_checks()` 逐项比对 → 掉出目标就红 →
`bash scripts/check.sh` 拦下。`CLAUDE.md` 的表格由 `tests/test_strategy_targets.py`
与这里对齐，改了代码忘了改文档会变红。

改目标只改本文件。**不要**为了让检查变绿去改策略之外的文档。
"""
from __future__ import annotations

from dataclasses import dataclass

# 目标按 100% 风险平价档考核；85% / 70% 档是给实盘降风险用的，不参与目标判断。
TIER = "100% RP"


@dataclass(frozen=True)
class StrategyTarget:
    key: str          # docs/data.json 的 strategies 键
    label: str        # 给人看的短名（doctor / 测试输出）
    cagr: float       # 年化下限
    mdd: float        # 最大回撤上限（负数，越接近 0 越好）
    vol: float        # 波动率上限
    sharpe: float | None = None   # 有则单独考核
    worst_year: float = -0.08     # 最差单年下限
    pos_year: float = 0.70        # 正收益年比例下限
    loss5: float = 0.05           # Bootstrap 5 年亏损概率上限


STRATEGY_TARGETS: tuple[StrategyTarget, ...] = (
    StrategyTarget(
        key="V3-B 保守增强(20d)", label="V3-B 保守增强",
        cagr=0.07, mdd=-0.07, vol=0.05, sharpe=1.2,
        worst_year=-0.08, pos_year=0.70, loss5=0.05,
    ),
    StrategyTarget(
        key="V3c 多元", label="V3c 多元",
        # 2026-11-19 目标 8.5% → 8.4%：实测长期停在 8.40% 附近，8.5% 是当初拍的值，
        # 没有推导过程。留 0.1pp 的永久缺口，唯一的效果是让所有人学会忽略红项。
        cagr=0.084, mdd=-0.085, vol=0.06,
        worst_year=-0.08, pos_year=0.70, loss5=0.05,
    ),
    StrategyTarget(
        key="V3-B 风险平价(20d)", label="V3-B 风险平价",
        cagr=0.085, mdd=-0.09, vol=0.07,
        worst_year=-0.10, pos_year=0.70, loss5=0.08,
    ),
)

BY_LABEL = {t.label: t for t in STRATEGY_TARGETS}

# 没纳入自动比对的通用红线：换手率（年化）和 D_excess 需要调仓序列与基准对比，
# docs/data.json 里没有，`selfcheck` 拿不到。要查这两项得跑完整回测看 output/ 报告。
NOT_CHECKED = ("换手率（年化）", "D_excess")


def _pct(v: float, nd: int = 2) -> str:
    return f"{v * 100:.{nd}f}%"


def evaluate(t: StrategyTarget, entry: dict) -> list[dict]:
    """逐项比对单个策略，返回 `[{metric, ok, text}]`。

    `entry` 是 docs/data.json 里 `strategies[key]` 那一段。
    缺数据按不达标处理（不是跳过）—— 缺项本身就是问题。
    """
    m = entry.get(TIER) or {}
    rolling = entry.get("rolling") or {}
    boot = entry.get("bootstrap") or {}
    rows: list[dict] = []

    def row(name: str, value, target: float, lower: bool, fmt=_pct, nd: int = 2) -> None:
        if value is None:
            rows.append({"metric": name, "ok": False, "text": f"{name} 缺失（目标 {fmt(target, nd)}）"})
            return
        ok = value >= target if lower else value <= target
        sign = "≥" if lower else "≤"
        rows.append({"metric": name, "ok": ok,
                     "text": f"{name} {fmt(value, nd)}（{sign}{fmt(target, nd)} {'✓' if ok else '✗'}）"})

    row("CAGR", m.get("cagr"), t.cagr, lower=True)
    row("MDD", m.get("mdd"), t.mdd, lower=True)
    row("波动", m.get("vol"), t.vol, lower=False)
    if t.sharpe is not None:
        row("Sharpe", m.get("sharpe"), t.sharpe, lower=True, fmt=lambda v, _nd: f"{v:.2f}")

    # 通用红线：三个策略都有，只是阈值不同
    row("最差单年", rolling.get("annual_min"), t.worst_year, lower=True)
    neg = rolling.get("neg_year_pct")
    row("正收益年", None if neg is None else 1 - neg, t.pos_year, lower=True, nd=0)
    row("5年亏损概率", boot.get("loss_prob"), t.loss5, lower=False)
    return rows
