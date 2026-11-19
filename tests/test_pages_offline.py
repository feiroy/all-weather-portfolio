"""页面请求路径不许联网（2026-11-19 用户「拉数据不是更新数据按钮里做的吗」）。

口径只有一句话：**页面上看到的数字，全部来自磁盘上已有的文件**。
- 现价 / 最新净值 → `data/quote_snapshot.json`（`QUOTE.save_snapshot` 是唯一写入口）
- 场外基金净值 → `data/fund_nav/*.csv`（`_refresh_fund_nav` 批量补）
- 场内净值 / 行情 → `data/nav_detail/`、`data/*.csv`（`fetch_all` / `update_nav_detail`）
- 账户、策略、回测曲线 → 本地 JSON / CSV

曾经有两处偷偷联网，都造成了「点开页面就卡」：
1. `Portfolio._spot_prices` → `QUOTE.spots_now` 后台补现价（已改成只读快照）
2. `holdings.nav_freshness` → `_kick_nav` 起线程 `ensure_fresh` 补场外净值（本次删除）

唯一保留的例外是**基金检索**：查的是任意代码，不可能全量预拉，所以给它一个
`?fresh=1` 的显式出口 —— 用户点「补到最新」才发请求。这个测试保证：
`FL.ensure_fresh` 只出现在这两个白名单函数里，且 `_fund_detail` 里必须受 `fresh` 控制。
"""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "api" / "server.py"
HOLDINGS = ROOT / "allweather" / "holdings.py"

# 允许联网的两个函数：更新按钮的批量补，和基金检索的显式单只补
ALLOW = {"_refresh_fund_nav", "_fund_detail"}


def _enclosing_functions(tree: ast.AST) -> dict[int, str]:
    """行号 → 最内层所属函数名，用来把一次调用归到函数上。"""
    out: dict[int, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in ast.walk(node):
                if isinstance(sub, (ast.Call, ast.Attribute)) and hasattr(sub, "lineno"):
                    out.setdefault(sub.lineno, node.name)
    return out


def _dot(node) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def test_ensure_fresh_only_in_whitelisted_functions():
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    owner = _enclosing_functions(tree)
    bad = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _dot(node.func).endswith("ensure_fresh"):
            fn = owner.get(node.lineno, "<module>")
            if fn not in ALLOW:
                bad.append(f"api/server.py:{node.lineno} 在 {fn}() 里调了 {_dot(node.func)}()")
    assert not bad, (
        "页面请求路径不许联网；补数据只归「更新数据」按钮（_refresh_fund_nav），"
        "或基金检索的显式 fresh=1（_fund_detail）：\n" + "\n".join(bad))


def test_fund_detail_gates_network_behind_explicit_flag():
    """`_fund_detail` 里的联网必须挂在 `if fresh` 上，不能无条件执行。"""
    src = SERVER.read_text(encoding="utf-8")
    assert "FL.ensure_fresh(code) if fresh else" in src, (
        "基金检索默认只读本地缓存；只有 `?fresh=1`（用户点「补到最新」）才允许联网")


def test_fund_detail_reads_fees_from_cache_only():
    """费率同理：`FEES.get()` 缓存缺失时会现抓一只（一次 HTTP），页面必须走 `cached()`。

    这条是补网时发现的第三个隐藏联网点：基金详情页的「基金档案」块看起来只是读 JSON，
    实际上一只没缓存的基金会在打开页面时同步抓一次费率（实测写回 `data/fund_fees.json`）。
    """
    src = SERVER.read_text(encoding="utf-8")
    assert "FEES.get(code) if fresh else FEES.cached(code)" in src, (
        "改基金详情页取费率的地方：默认必须 `FEES.cached(code)`，"
        "`FEES.get` 只允许跟在 `?fresh=1` 后面（见 docs/rules/data-flow.md）")


def test_holdings_never_spawns_network_threads():
    """`nav_freshness` 只报状态。再出现后台线程补净值就是回退。"""
    src = HOLDINGS.read_text(encoding="utf-8")
    assert "threading.Thread" not in src, (
        "allweather/holdings.py 在页面路径上，不许起线程联网补净值；"
        "补数据走 api/server.py 的 _refresh_fund_nav（更新按钮）")
