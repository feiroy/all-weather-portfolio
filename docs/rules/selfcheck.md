# 自检与数据版本

> 拆出自 `CLAUDE.md`（2026-11-19）。**页面数字不对、自检报红、怀疑数据没更新时，先读本文件。**

## 出问题先跑自检（2026-11-16 用户「怎么bug这么多」之后加的）

「页面上的数不对」这件事反复出现，根因集中在四类，**都能量化检查**，所以别再靠猜：

| 检查 | 抓的是什么 |
|---|---|
| 五组数据最新到哪天 | 少扫一组 = 文件更新了但页面不动 |
| 每只基金净值停在哪天 | 停住会被 ffill 成直线，市值和今日收益全错 |
| 场内市价到没到、折溢价多大 | 拿不到就退回净值，用户看到的数和券商不一致 |
| plan.total vs 曲线末端 / 头卡今日 vs 收益日历 / 市值 vs 份额×价 | 三处口径不自洽 |
| 这份实例是不是市价口径 | 启动瞬间构造的实例是净值口径 |
| 策略权重是拿谁的基金算的 | 换了基金却还用默认标的算，权重对不上（见下节） |

入口两个，**同一份逻辑**（`allweather/selfcheck.py`）：`scripts/doctor.py`（红/黄/绿）和 `GET /api/selftest`（JSON）。
账户整个算不出来时（自定义策略抛错），净值/行情那几条照样跑 —— 线索不能丢。

## 「数据变没变」只有一个入口

`allweather/dataversion.py::data_ver()`。行情 CSV、场内净值 `nav_detail`、场外净值 `fund_lookup.NAV_DIR`、
估值 `data/valuation/**`、策略库 `strategies.json` **五组全算**，缓存 1 秒（`fresh=True` 立即生效）。

**禁止在任何地方另写一份扫描文件判断新旧** —— 2026-11-16 就是因为场外净值不在版本号里，
净值补上了、`_P` 不失效，出现「研究页曲线正常、详情页一条直线」这种自相矛盾的现象。

## 自检钩子为什么走 .githooks

**自检已经挂到 `git commit` 上**（`scripts/git-hooks/pre-commit` → `scripts/check.sh`）：红就取消提交。
装在仓库自己的 `.githooks/`，用**仓库级** `core.hooksPath` 生效；公司的 `~/.git-hooks` 里的
pre-push / commit-msg / post-* 由 `.githooks/_chain` 原样转发，不减功能。

为什么不是 `.git/hooks`：本机 `core.hooksPath` 早被公司设成 `~/.git-hooks`，那个 pre-commit 只是个
「转发到 `.git/hooks/pre-commit`」的空壳；实测在本机沙箱里它并不会真把 `.git/hooks` 的钩子拉起来
（写探针验证：提交照过、日志没写）。所以走 `.githooks`。
