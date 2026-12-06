"""周报 / 月报里那张曲线图：区间累计收益率，渲染成 PNG 供邮件内嵌。

为什么不用 H5 那套 ECharts：邮件客户端不执行 JS，也不加载外链脚本，
内嵌图片是 QQ 邮箱和手机客户端都稳定的唯一形式（`wecom-cli mail send` 的 `inline_images`）。

几条和页面对齐的约定：

- 纵轴是**区间累计收益率（%）**，期初记 0，末值等于卡片上的「区间收益率」——图上的数和文字必须同源；
- 涨红跌绿（#C52828 / #16703B），和 `scripts/brief.py` 的卡片、H5 的 `--up`/`--down` 是同一对色值；
- 图上不放标题：卡片已经写了账户和区间，图里再写一遍是废话；只留轴、零线和末值标签。
"""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

# 与 brief.py / style.css 同一套 token，别在图上另起一套颜色
UP, DOWN = "#C52828", "#16703B"
INK, SUB, MUTED = "#111827", "#4B5563", "#6B7280"
GRID, EDGE, ZERO = "#F3F4F6", "#DDE1E6", "#9CA3AF"

# macOS 上是 PingFang SC；别的机器退到几个常见的黑体，都没有就当英文渲染（不影响数字）
FONTS = ["PingFang SC", "Heiti SC", "Hiragino Sans GB", "Noto Sans CJK SC",
         "Microsoft YaHei", "SimHei", "Arial Unicode MS"]


def curve_png(dates, pct, path, *, figsize=(5.2, 2.15), dpi=140) -> Path | None:
    """把区间曲线画成 PNG，返回文件路径；点数不足 2 个时返回 None（画不出线）。

    dates: 交易日期序列（与 pct 等长）；pct: 相对期初的累计收益率（百分数，期初 0）。

    dpi 140 ≈ 728px 宽：正文里虽然写了 `width="520"`，但内嵌图替换后属性未必留得住
    （换上 MIME 引用后就看客户端脸色），所以固有宽度也得压到卡片放得下的量级，
    别指望客户端一定会替你缩。
    """
    x = pd.to_datetime(pd.Series(list(dates)))
    y = [float(v) for v in pct]
    if len(x) < 2 or len(x) != len(y):
        return None

    color = UP if y[-1] >= 0 else DOWN
    with plt.rc_context({"font.sans-serif": FONTS, "font.family": "sans-serif",
                         "axes.unicode_minus": False}):
        fig, ax = plt.subplots(figsize=figsize, dpi=dpi)
        fig.patch.set_facecolor("white")
        ax.set_facecolor("white")

        ax.axhline(0, color=ZERO, lw=0.9, ls=(0, (4, 3)), zorder=1)
        ax.plot(x, y, color=color, lw=1.8, zorder=3, solid_capstyle="round")
        ax.fill_between(x, 0, y, color=color, alpha=0.10, zorder=2)

        # 末值点 + 标签：用户扫一眼就知道这段结束时是多少
        ax.scatter([x.iloc[-1]], [y[-1]], s=22, color=color, zorder=4)
        ax.annotate(f"{y[-1]:+.2f}%", xy=(x.iloc[-1], y[-1]),
                    xytext=(-2, 9 if y[-1] >= 0 else -15), textcoords="offset points",
                    ha="right", va="bottom", fontsize=9.5, color=color)

        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(EDGE)
        ax.tick_params(axis="both", colors=MUTED, labelsize=8.5, length=0, pad=4)
        ax.grid(axis="y", color=GRID, lw=0.9)
        ax.set_axisbelow(True)

        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _p: "0" if abs(v) < 1e-9 else f"{v:+.1f}%"))
        # 全平的区间（比如新建账户）上下各留 0.2%，否则零轴贴着边框
        lo, hi = min(min(y), 0), max(max(y), 0)
        pad = max((hi - lo) * 0.18, 0.20)
        ax.set_ylim(lo - pad, hi + pad)
        ax.set_xlim(x.iloc[0], x.iloc[-1])

        # 最多 5 个日期刻度，周报 5 个点也不会挤成一条黑边
        n = len(x)
        step = max(1, (n - 1) // 4)
        idx = sorted(set(list(range(0, n - 1, step)) + [n - 1]))
        ax.set_xticks([x.iloc[i] for i in idx])
        ax.set_xticklabels([f"{x.iloc[i]:%m/%d}" for i in idx])

        fig.tight_layout(pad=0.4)
        out = Path(path)
        out.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out, format="png", facecolor="white", bbox_inches="tight", pad_inches=0.06)
        plt.close(fig)
    return out
