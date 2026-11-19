# 加功能时怎么加检查项

> 拆出自 `CLAUDE.md`（2026-11-19）。**新增功能、修一个反复出现的 bug 时读本文件。**

## 一句话原则

规则只有变成断言才 100% 生效。写不成断言的退一步用文件指针，两样都没有的，等于没写 —— 别假装它有保障。

「同一块界面只许有一份实现」写了三天还在犯，直到 `tests/test_web_design_unity.py` 把它变成断言才停。这就是本文件存在的理由。

## 第一步：先说症状，不说规则

不要写「颜色要统一」，要写「页面上文字的红是 `#E23B3B`，图表里的红是 `#C52828`，同一屏两个红」。

症状里必须有三样：**在哪看、看到什么、和什么对不上**。写不出症状的规则，多半写不成检查。

## 第二步：选层

| 症状 | 放哪 | 什么时候跑 | 例子 |
|---|---|---|---|
| 算错了、边界错 | `tests/test_*.py` | `pytest tests` | 手续费、权重归一 |
| 同一块东西被写了第二遍 / 跨文件不一致 | `tests/test_web_design_unity.py` 风格 | 同上 | 日历、echarts、颜色 token |
| 页面上的数和账户/数据对不上 | `allweather/selfcheck.py` | `doctor.py`、`/api/selftest` | 总资产 vs 曲线末端 |
| 数据文件停了 | `selfcheck.data_checks` | 同上 | 净值断档 |
| 纯粹审美 / 交互判断 | 写不成断言 | —— | tooltip 竖排、为什么不画箭头 |

前三层是自动的，第四层只能靠文件内指针 + skill，并接受偶尔会忘。

## 第三步：照模板写

### A. 业务断言（最常见）

```python
def test_fee_rounds_down():
    got = calc_fee(1967.4)
    assert got == 1.96, "买入费按四舍五入到分；改口径先改这条测试"
```

失败信息要写「什么坏了 + 怎么修」，不要只写 `assert got == expected`。

### B. 结构断言（防「又写一遍」）

```python
BAD_MARKERS = ['class="wk"', "repeat(7,1fr)"]          # 只属于那一个组件的标记

@pytest.mark.parametrize("bad", BAD_MARKERS)
def test_views_do_not_reimplement_x(bad):
    hits = [p.name for p in _views() if bad in _read(p)]
    assert not hits, (
        f"{hits} 里又手写了一遍 X（命中 {bad!r}）。"
        "只能有 components/Xxx.vue 一份：把数据按 {…} 传进去。"
    )
```

要点：
- 标记要**只在违规时出现**。`class="grid3"` 会被首页资产卡误伤，所以 `test_web_design_unity.py` 明确不收它。
- 同时要有一条「该用组件的地方确实引了组件」的正向断言，否则改成别的写法就绕过去了。

### C. 运行态断言（selfcheck）

```python
def x_checks(P) -> list[dict]:
    """一句话说清这条在防什么症状，带用户原话更好。"""
    if 正常:
        return [_c("x.id", OK, "结论一行，带数字", "细节")]
    return [_c("x.id", BAD, "哪里不对", "具体差多少",
               "怎么修：点哪、跑什么命令")]
```

然后挂进 `run()` 的 `checks +=`。三条硬要求：
- `id` 全局唯一，用 `域.对象` 形式（`data.valuation`、`stg.custom`）
- `level` 只用 `OK / WARN / BAD`，别自造
- `title` 要能独立读懂：`总资产 100,054.31 vs 曲线末端 100,054.31（差 0.00）`

## 第四步：验证它真能抓到

写完不算完，**必须故意造一次违规**，看它变红，再删掉临时文件。

`test_web_design_unity.py` 当初就是建了临时 `views/__TmpCal.vue` 验证的。没验证过的检查 = 不知道自己有没有写错，等于没写。

## 写不成断言的情况

按这个顺序退：

1. 在**代码文件内**加一行指针（`<!-- 改这个文件前先读 docs/rules/xxx.md -->`）—— 模型改文件前会读到
2. 收进 `.workbuddy/skills/h5-rules` 的交付前自检清单
3. 在 `CLAUDE.md` 索引表里加一行「你正在做 → 必须先读」
4. 明确承认这条没有保障，别在文档里写「必须」「禁止」却没有任何拦截

## 不要写的检查

| 反例 | 为什么 |
|---|---|
| 匹配源码注释里的内容 | 本项目注释里全是「2026-11-18 用户要求」，日期正则必误伤（试过，2 处全是说明文字） |
| 断言具体像素 / 字号 | 改一次设计就红，维护成本高于收益 |
| 需要理解意图的（tooltip 为什么竖排） | 断言写不出来，写了也是假的 |
| 只测「文件存在」 | 存在不等于对，覆盖不了任何真实症状 |

## 两个已落地的例子（2026-11-19）

**「两套红」→ `tests/test_design_tokens.py`**
症状：`style.css --up:#E23B3B`，`chartTheme.js up:#C52828`，基金详情页上半的字和下半的曲线不是一个红。
做法：断言 CSS token 与 `CHART.up/down` 同值 → 除这两个文件外禁止出现这四个色值字面量 → `var(--x)` 必须存在。
三种违规各造了一次，都变红（改回旧值 / Home.vue 写回 `#16A34A` / 文档表格改回 8.5%）。

**「目标值没人比对」→ `allweather/targets.py` + `tests/test_strategy_targets.py`**
症状：V3c CAGR 长期 8.40%、目标 8.5%，差 0.1pp 挂了很久没人知道，因为表格里的数字没有代码读。
做法：目标值搬进 `targets.py` 作唯一来源；`selfcheck.backtest_checks()` 每次拿 `docs/data.json` 比对并进 doctor；
测试再校验「CLAUDE.md 表格 = 代码」和「比对逻辑真能判红」。
**调目标的正确顺序**：改 `targets.py` → 同步 `CLAUDE.md` 表格 → 跑 `check.sh`。只改表格会红。

**「网页偷偷联网」→ `tests/test_pages_offline.py`**
症状：用户点「更新数据」按钮更新完后，打开基金详情页仍在发网络请求（`_kick_nav` 起线程补场外净值、
`fund_detail` 同步 `ensure_fresh` 拉任意基金），结果是「点了更新才该联网，为什么页面里还联」。
做法：AST 扫 `api/server.py`，`ensure_fresh` 只许出现在 `_refresh_fund_nav`（更新按钮）和
`_fund_detail`（用户点「补到最新」的 `?fresh=1`）里；再断言 `holdings.py` 里没有 `threading.Thread`。
口径写在 `docs/rules/data-flow.md`：**页面只读，联网只在两个出口**。

## 收尾

- `bash scripts/check.sh` 全绿（不是 `python scripts/check.sh`）
- 检查项写完后跑一次 `doctor.py`，确认新条目在输出里、图标正确
- 如果这条检查是用户提过的第 2 次同类问题，把用户原话记进 docstring
