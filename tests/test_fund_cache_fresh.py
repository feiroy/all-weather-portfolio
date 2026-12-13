"""基金净值必须绕过前端内存缓存：`get(url, { fresh: true })`。

2026-12-13 的真凶（排查了两小时，期间误判成「浏览器跑着旧 JS」）：
`web/src/api.js` 的 `get()` 是 **stale-while-revalidate** —— 命中缓存时立刻返回上次的结果，
后台那次 `refresh()` 的返回值被丢掉。`Funds.vue` 打开 / 轮询 / `watch(dataVer)` 重读时
都没传 `fresh`，于是：

    「更新数据」跑完 → dataVer++ → 页面重读 → get() 命中缓存 → 返回**更新前**的快照
    → 页面上永远停在旧日期，而服务端日志里明明有请求（后台那次）

用户看到的是「点了更新还是旧数」，但请求真的发了 —— 这也是为什么盯着网络/日志查不出来。

规则：`/api/market/fund/{code}` 这种「会被更新数据 / 打开即补改掉」的接口，
在 Funds 页一律走 `fundOf(code)`（内部带 `fresh: true`），不许裸调 `get()`。

（Home 页早就传了 `load(true)` 的 fresh，所以它一直是对的 —— 对比两边就能看出差别。）
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "web" / "src"

# get(`/api/market/fund/...` 后跟的选项部分（到该次调用的右括号为止，够用）
CALL = re.compile(r"get\(\s*(`/api/market/fund/[^`]*`)([^)]*)\)")


def test_fund_calls_bypass_cache():
    bad = []
    for f in list(SRC.rglob("*.vue")) + list(SRC.rglob("*.js")):
        if f.name == "api.js":          # 缓存实现本身
            continue
        for i, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
            for m in CALL.finditer(line):
                if "/fee" in m.group(1):    # 费率接口带了 amount/side，URL 天然不同，另说
                    continue
                opts = m.group(2)
                if "fresh" not in opts:
                    bad.append(f"{f.relative_to(ROOT)}:{i}  {line.strip()[:90]}")
    assert not bad, (
        "基金净值不许走 stale-while-revalidate 缓存 —— 重读会拿到更新前的快照，"
        "页面看着像「点了更新没反应」。改成 get(url, { fresh: true })（Funds 页用 fundOf）：\n"
        + "\n".join(bad))


def test_fund_of_helper_exists():
    """Funds.vue 里所有净值读取都走同一个 `fundOf`，别再手写一遍 get。"""
    src = (SRC / "views" / "Funds.vue").read_text(encoding="utf-8")
    assert "const fundOf = c => get(`/api/market/fund/${c}`, { fresh: true })" in src, (
        "fundOf 是基金取值唯一入口；改了它就去改 tests/test_fund_cache_fresh.py 的说明")
