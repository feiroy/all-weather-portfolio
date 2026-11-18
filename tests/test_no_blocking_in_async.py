"""async 路由里不许直接调同步重活（2026-11-19 用户「点开基金卡很久」）。

症状：点开一只持仓基金要等 3 秒，同一页面 4 个请求**一起**变慢，而不只是行情那一个。
根因：`api/server.py` 的路由都是 `async def`，里面却直接调 `_portfolio()` /
`QUOTE.snapshot()` 这类同步网络与计算（最坏 3 秒）。协程里跑同步阻塞代码 = 整个事件循环
停住，同一时刻的其他请求全部排队。实测：冷行情请求 3.03 秒时，`/api/acct/main/period`
从 5 毫秒变成 2.98 秒。

修法是把这些调用交给 `starlette.concurrency.run_in_threadpool`。这个测试守住修法不被回退：
**异步函数体里（不含嵌套的同步小函数）出现这些名字的调用就挂**。
"""
import ast
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "api" / "server.py"

# 同步且慢：网络请求、回测引擎、算权重、读几十条净值序列。
# 只收「实测 >= 几十毫秒」的（P.summary() 实测 0.0ms，收进来只会制造假警报）。
# `QUOTE.stored` / `spots_now` / `premium_of` 2026-11-19 起只读磁盘快照（毫秒级），
# 已从名单移除；真正要拦的是 `save_snapshot` —— 它联网拉两家行情，只能在更新按钮里跑。
BLOCKING = {
    "_portfolio",
    "_switch_holdings",
    "strategy_weights",
    "live_target_weights",
    "QUOTE.save_snapshot",
    "selfcheck.run",
    "_report_rows",
}


def _dot(node) -> str:
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    return ".".join(reversed(parts))


def _calls_outside_nested_defs(fn: ast.AST):
    """函数体里直接执行的调用；遇到嵌套函数/类就停（它们可能被整体放进线程池）。"""
    out, stack = [], list(fn.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            out.append((node.lineno, _dot(node.func)))
        stack.extend(ast.iter_child_nodes(node))
    return out


def test_no_blocking_call_in_async_route():
    tree = ast.parse(SERVER.read_text(encoding="utf-8"))
    bad = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.AsyncFunctionDef):
            continue
        for line, name in _calls_outside_nested_defs(node):
            if name in BLOCKING:
                bad.append(f"api/server.py:{line} {node.name}() 里直接调了 {name}()")
    assert not bad, (
        "同步重活必须走 `await run_in_threadpool(...)`，否则一次慢请求会把整站拖住：\n"
        + "\n".join(bad))


def test_threadpool_is_really_used():
    """别用「把调用挪进嵌套函数」绕过上面的检查而忘了真正丢进线程池。"""
    src = SERVER.read_text(encoding="utf-8")
    assert "run_in_threadpool" in src, "server.py 里没有 run_in_threadpool"
    assert src.count("await run_in_threadpool") >= 4, "关键路由（acct_view / 行情 / 自检）应至少有四处"
