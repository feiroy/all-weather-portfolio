"""策略目标框架：数字只有一个来源（2026-11-19）。

背景：目标值一直只写在 `CLAUDE.md` 的表格里，没有代码读它。所以 V3c 的
CAGR 长期 8.40%、目标 8.5%，差 0.1pp 挂了很久没人发现 —— 文档写了规则、
没有检查项，等于没写。

真实的比对在 `allweather/selfcheck.backtest_checks()`（跑 `scripts/doctor.py`
时执行，读 docs/data.json）。这里补两件它管不到的事：

1. **文档和代码必须一致** —— 改了 `targets.py` 忘了改表格，这里挂；
2. **比对逻辑本身要对** —— 造假数据喂进 `evaluate()`，确认它真会变红。
"""
import re
from pathlib import Path

import pytest

from allweather import targets as TG

ROOT = Path(__file__).resolve().parent.parent


def _table_rows():
    """把 CLAUDE.md 里「策略目标框架」那张表解析成 {指标: [值, 值, 值]} 和列顺序。"""
    md = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    block = md.split("## 策略目标框架", 1)[1].split("## ", 1)[0]
    lines = [l for l in block.split("\n") if l.startswith("|")]
    header = [c.strip() for c in lines[0].strip("|").split("|")][1:]   # 去掉「指标」列
    rows = {}
    for line in lines[1:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        rows[cells[0].strip("* ")] = cells[1:]
    return header, rows


def _pct(cell):
    m = re.search(r"-?\d+(?:\.\d+)?", cell)
    assert m, f"表格里这格没有数字: {cell!r}"
    return float(m.group(0))


def test_table_columns_match_code():
    header, _ = _table_rows()
    assert header == [t.label for t in TG.STRATEGY_TARGETS], (
        f"表格列顺序 {header} 与 targets.py 的 label 不一致")


@pytest.mark.parametrize("row_key,attr", [
    ("CAGR 目标", "cagr"),
    ("MDD 上限", "mdd"),
    ("波动率上限", "vol"),
])
def test_table_values_match_code(row_key, attr):
    """改了 targets.py 没改 CLAUDE.md 表格（或反过来）→ 这里挂。"""
    header, rows = _table_rows()
    cells = rows[row_key]
    for label, cell in zip(header, cells):
        want = round(getattr(TG.BY_LABEL[label], attr) * 100, 2)
        got = _pct(cell)
        assert got == want, f"{label} {row_key}: 表格 {got}% ≠ targets.py {want}%"


def _entry(cagr=0.09, mdd=-0.05, vol=0.04, sharpe=1.5,
           worst=-0.03, neg_year=0.05, loss5=0.01):
    return {
        TG.TIER: {"cagr": cagr, "mdd": mdd, "vol": vol, "sharpe": sharpe},
        "rolling": {"annual_min": worst, "neg_year_pct": neg_year},
        "bootstrap": {"loss_prob": loss5},
    }


def test_all_pass():
    t = TG.BY_LABEL["V3c 多元"]
    rows = TG.evaluate(t, _entry())
    assert all(r["ok"] for r in rows), [r["text"] for r in rows if not r["ok"]]


@pytest.mark.parametrize("field", ["cagr", "mdd", "vol"])
def test_single_breach_is_caught(field):
    """每一项单独越界都必须被抓到，且点名到具体指标。"""
    t = TG.BY_LABEL["V3-B 保守增强"]
    bad = {"cagr": 0.01, "mdd": -0.30, "vol": 0.20}[field]
    rows = TG.evaluate(t, _entry(**{field: bad}))
    failed = [r["metric"] for r in rows if not r["ok"]]
    assert len(failed) == 1, f"只坏了 {field}，却红了 {failed}"
    assert failed[0].lower().startswith({"cagr": "cagr", "mdd": "mdd", "vol": "波"}[field])


def test_missing_data_counts_as_breach():
    """data.json 缺字段不能被当成「通过」—— 缺项本身就是问题。"""
    rows = TG.evaluate(TG.BY_LABEL["V3c 多元"], {})
    assert rows and not any(r["ok"] for r in rows)


def test_sharpe_only_where_required():
    """只有保守增强考核 Sharpe，另外两个策略不该凭空多一条约束。"""
    metrics = lambda label: {r["metric"] for r in TG.evaluate(TG.BY_LABEL[label], _entry())}
    assert "Sharpe" in metrics("V3-B 保守增强")
    assert "Sharpe" not in metrics("V3c 多元")
    assert "Sharpe" not in metrics("V3-B 风险平价")
