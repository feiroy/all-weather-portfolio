# CLAUDE.md
This file provides guidance to Claude Code when working with code in this repository.

> ⚠️ **本文件由 `CLAUDE.template.md` 生成**（`allweather/update_docs.py::sync_readme_claude`，`py main.py` 每轮都会调用）。改 `CLAUDE.md` 必须同时改模板，否则下次全量回测会被模板覆盖；模板里 `{V3B_CAGR}` 这类占位符要保留，不要替换成写死的数字。

## 这个文件怎么用（2026-11-19 重构）

`CLAUDE.md` 只放**每轮都必须知道**的硬规则。细节规范拆到 `docs/rules/`，按需读。

**动对应代码前必须先读对应文档，读完再动手** —— 不是可选项，这些是从你的反馈里逐条定下来的：

| 你正在做 | 必须先读 |
|---|---|
| 动 H5 任何图：曲线、数据点、图例、买卖点、tooltip、区间标签、控件与刻度 | `docs/rules/h5-charts.md` |
| 显示日期 / 月份 / 年份 | `docs/rules/h5-charts.md` §日期表示方式 |
| 碰行情 / 现价 / 净值 / 估值口径 / 折溢价 / **页面取数逻辑**（页面不许联网取价） | `docs/rules/data-flow.md`（数据从哪来、唯一联网出口）+ `docs/rules/h5-charts.md` §场内溢价 + §场内估值口径 |
| 新增功能区、排版、KPI 行、详情页定位 | `docs/rules/h5-charts.md`（后半）+ `docs/rules/h5-ui.md` |
| 数值展示、会变长的列表、同一块界面只许一份实现、体检阈值 | `docs/rules/h5-ui.md` |
| 页面数字不对 / 自检报红 / 怀疑数据没更新 | `docs/rules/selfcheck.md` |
| 算实盘目标权重、生成调仓计划、改账户模型 | `docs/rules/live-trading.md` |
| 改策略逻辑、加资产/基金/桶、动 30Y 或回测起点口径 | `docs/rules/strategy.md` |
| 动 Streamlit 旧版 | `docs/rules/h5-ui.md` §Streamlit 版本（已冻结） |
| 加新功能 / 修反复出现的同类 bug（要同时加检查项） | `docs/rules/checks.md` |
| 写 memory 日志 / 更新 `MEMORY.md` | `docs/rules/memory.md` |

回复里要能看出你读了：提一句「按 h5-charts.md §日期表示方式 执行」。

### 维护规则

- 新规则先问一句：**每轮都必须知道吗？** 不是 → 写进 `docs/rules/` 对应文件，这里只加一行索引；单条超过 15 行也拆出去。
- 本文件超过 200 行 / 1 万字符就是回归，先压缩再改代码。
- 同一个问题**第二次**出现 → 别再加文档，写成断言（`docs/rules/checks.md`）。

## 策略优化闭环
所有策略改动遵循此流程，不跳步：
```
问题定义 → 假设 → 设计 → 验证 → 稳健性检验 → 决策 → 实施
   ↑                                                            │
   └────────────────────────────────────────────────────────────┘
```
1. **问题定义** — 可量化的缺陷（具体时间、幅度、原因）
2. **假设** — 因果陈述，可证伪，有经济学逻辑
3. **设计** — 参数选择 + 逻辑边界 + 交互效应；网格搜索，整数窗口
4. **验证** — 单变量对比，检查 CAGR/波动/MDD/Sharpe/Calmar/最差年份/事件期/宏观情景
5. **稳健性检验** — 参数敏感度(±50%) + D_excess + 80/20 检验 + 过拟合风险
6. **决策** — 二选一，通过→实施，否决→写 memory 记录原因
7. **实施** — 按 checklist 执行

## 前置原则
### 第 0 层：哲学基座
方法论的底层。所有 Sperandeo 原则之所以成立，是因为它们符合以下更根本的认知规律：
**实事求是。** 每个参数回答"为什么在中国数据上成立"。桥水原版是起点不是终点。30Y 收益率重建、nonferr 75d — 全是实事求是的结果。
**矛盾论。** 80/20 是主要矛盾的量化。桶结构是主要方面，内部加权是次要方面。牛市收益是主要矛盾，熊市回撤是主要矛盾。不同质的矛盾用不同方法解决。
**实践论。** 7 步闭环 = 认识→实践→再认识。memory 是实践记录，否决≠删除。具体分析见 `docs/framework/马克思主义.md`。
### Sperandeo 三层结构
按优先级排序，不可颠倒：
**第一层：保障资本。** D_excess 尾部风险诊断（每次验证必须跑，D<<0 直接否决）| 墨菲定律（每个信号有 fallback）| 止损纪律（不扛下跌趋势）
**第二层：一致性的获利能力。** 奥卡姆剃刀（从最简开始）| 80/20 检验（CAGR+0.3pp 或 MDD-1pp 以上才值得）| 休谟因果（必须有经济学逻辑）| 最小描述长度（参数响应面平的→砍掉）
**第三层：追求卓越的报酬。** 方案 C 教训（不可摊平亏损）；HS300 抄底 1.8x 已撤（2026-11：现行 PB/PE 规则下 21 年只进场 2 次、各加一个月，年化 +0.01~0.04pp，见 experiments/_hs300_nodip_ab.py）

## 实施 Checklist
| # | 步骤 | 内容 |
|---|------|------|
| 1 | 改代码 | `config.py`(常量) → `pipeline.py`(调用) → `strategy_b.py`/`backtest.py`(引擎) |
| 2 | 全量回测 | `py main.py`，确认无报错并记录指标 |
| 3 | **跑自检** | `bash scripts/check.sh`（单测 + `doctor.py`）。**每一步开发结束都要跑，红的一条都不许留**；新功能同轮加一条断言，见 `docs/rules/checks.md` |
| 4 | 更新文档 | `py main.py` 自动同步 `README.md`（编辑文字改 `README.template.md`）、`docs/index.html`、`docs/charts/` |
| 5 | 更新 Memory | 有新结论或推翻旧结论才写；判据和写法见 `docs/rules/memory.md` |
| 6 | 提交 | `git add -A && git commit -m "..." && git push` |

### 红了必须处理，不许「解释掉」（2026-11-17 用户「你过程中也有检查，并且会报error，但是你没管」）

用户观察到的就是事实：我连着十几轮跑测试都带着 `13 errors`，每次写一句「沙箱问题，与代码无关」就往下走。
实际上那 13 条是 `tests/conftest.py` 里 10 行就能修的临时目录问题 —— 修完 **362 passed / 0 error**，
而那一片红长期遮住的正是「这一轮到底有没有真的全过」。

规则：
- `pytest` 出现 error / failed、`doctor.py` 出现红项、脚本抛异常、pre-push hook 报错 —— **都算未完成**。
- 要么修掉，要么在回复里写清「是什么、为什么可以不管、谁负责」；**禁止用「环境问题」「不影响」一句话带过**。
- 判断「不影响」之前必须先看过堆栈、并试着修一次；修不掉才允许降级说明。

### 命令
```bash
bash scripts/check.sh                           # 开发结束必跑：单测 + 数据/口径自检，任一失败退出码 1
./myenv/bin/python scripts/doctor.py            # 只跑自检
./myenv/bin/python scripts/doctor.py --fix      # 先补净值再查
./myenv/bin/python scripts/doctor.py --json     # 给程序读；有红项时退出码 1
bash scripts/install-hooks.sh                   # 装提交前自检（新克隆的仓库跑一次）
AW_SKIP_CHECK=1 git commit -m "..."             # 明确要放行时用，并在 message 里写清原因
```

## 行为原则
| # | 原文 | 含义 |
|---|------|------|
| 1 | **Think Before Coding** | 先分析再动手，不沉默假设 |
| 2 | **Simplicity First** | 最短代码，不为未来造抽象 |
| 3 | **Surgical Changes** | 只改必须改的，不重构没坏的东西 |
| 4 | **Goal-Driven Execution** | 定义验收标准，循环直到通过 |
| 5 | **Don't route decisions through the model** | 确定性逻辑写代码，不消耗 token |
| 6 | **Hard token budgets** | 每任务设上限，到了就停 |
| 7 | **Surface conflicts, don't average** | 有分歧选一个，不取平均 |
| 8 | **Read before you write** | 先读相邻文件，理解既有模式 |
| 9 | **Tests are not optional, but they're not the goal** | 写有意义测试，假通过不如没有 |
| 10 | **Long-running operations need checkpoints** | 每步检查点，一步错不丢全部进度 |
| 11 | **Convention beats novelty** | 匹配既有模式，两个模式比一个坏模式更糟 |
| 12 | **Fail visibly, not silently** | 出问题大声说，沉默隐藏 bug |
| 13 | **用户问「这个是干啥的」= 要解释，不是要删** | 他看不懂某个板块时，第一反应必须是「说清它是啥」，不是「那就别显示了」。2026-11-17 我把「累计盈亏」按「没卖出就藏起来」处理，用户当场：「怎么累计收入都没了」。功能先留着，用一句话讲清用途；确实该合并再问一句 |

## Git 规则
- 单人项目，直接推 main。`git add -A && git commit -m "..." && git push`
- Commit message 禁止 Co-Authored-By 署名
- 大改动可开 feature 分支，最终合 main

## 模型选择
### 分工原则
| 改动类型 | 执行 | 审查 | 说明 |
|---------|:----:|:----:|------|
| **简单任务** | Flash 直接 | 不审查 | 改常量、更新文档、常规 commit |
| **常规改动** | Flash Agent | Flash Agent | 策略参数调整、回测逻辑小改 — 一个改一个审，交叉检查 |
| **重要改动** | Flash Agent | Opus Agent | 新机制实现、参数网格搜索、多变量对比 — Opus 给高层指导，Flash 执行，Opus 审结果 |
| **核心决策** | Opus Agent 直接 | — | 问题定义→假设→设计阶段、统计诊断、D_excess、过拟合检验 |
### 常规改动审查流程
1. Agent A（Flash）：执行改动
2. Agent B（Flash）：独立审查，检查逻辑正确性、边界条件、是否符合 CLAUDE.md 规则
3. 审查发现问题则回到步骤 1，通过则继续
### 重要改动审查流程
1. Opus Agent：分析问题、给出设计方案、参数范围建议
2. Flash Agent：按 Opus 方案实现代码
3. Opus Agent：审查实现、检查指标、验证稳健性
4. 通过后进入实施 Checklist

## 命令
```bash
py main.py                         # 全量回测（自动增量更新数据 + 报告）；CI 也跑它查 Sharpe/MDD 边界
# flags: --force-fetch  --no-excel  --no-markdown
python -m allweather.rebalance     # 实盘再平衡
# 自检命令见上面「实施 Checklist」——同一处维护，不在两处各写一遍
```

## 策略目标框架
所有改动必须满足各策略的目标约束，按通用红线 → 策略专属约束的优先级逐层检查。
| 指标 | V3-B 保守增强 | V3c 多元 | V3-B 风险平价 |
|------|:-------------:|:--------:|:-------------:|
| **定位** | 保守防御 | 中位中枢 | 进取高回报 |
| **CAGR 目标** | ≥ 7% | ≥ 8.4% | ≥ 8.5% |
| **MDD 上限** | ≤ -7% | ≤ -8.5% | ≤ -9% |
| **波动率上限** | ≤ 5% | ≤ 6% | ≤ 7% |
| **核心约束** | Sharpe ≥ 1.2 | 回撤优先 | CAGR 优先 |
| **通用红线** | | | |
| 换手率（年化） | ≤ 2x | ≤ 2x | ≤ 2x |
| 最差单年 | ≥ -8% | ≥ -8% | ≥ -10% |
| 正收益年比例 | ≥ 70% | ≥ 70% | ≥ 70% |
| Bootstrap 5年亏损概率 | < 5% | < 5% | < 8% |
| D_excess | ≥ -0.5 | ≥ -0.5 | ≥ -0.5 |
> Sharpe 为修正版 `(CAGR - 1.7%) / vol`（代码中 `sharpe` 字段，无风险利率见 `RISK_FREE_ANNUAL`）。MDD 为全样本最大回撤。CAGR 为几何年化收益率。
> **目标值只写在 `allweather/targets.py`**，本表由 `tests/test_strategy_targets.py` 与代码对齐。`selfcheck` 每次比对 `docs/data.json`，掉出就红 —— 改目标改代码，别只改这张表。

## 策略速查
| 策略 | 一句话 |
|------|--------|
| V3-B 保守增强(20d) | 逆波动率20d + nonferr75d趋势 — Sharpe 1.75 |
| V3c 多元 | 6资产逆波动率20d + nonferr/gold/sp500趋势75d — MDD -7.09% |
| V3-B 风险平价(20d) | 4桶HRP + 四重趋势 + target_vol=9% — CAGR 8.63% |
增长↑(hs300,sp500) | 收益垫(credit) | 增长↓10Y(bond_10y) | 增长↓30Y(bond_30y) | 通胀↑(gold,nonferr)

## 架构参考

```
main.py → pipeline.run_full_pipeline()
allweather/
  config.py         所有常量
  types.py          PerfMetrics/Step3Metrics 等共享类型
  experiment_log.py 实验日志（experiments.jsonl）
  data.py           加载 + 合成 30Y 国债
  fetch.py          akshare 数据拉取
  backtest.py       统一回测引擎
  strategy_b.py     backtest_b 向后兼容包装
  risk.py           逆波动率 / 分层风险平价 / 趋势过滤
  stats.py          指标 / Bootstrap / D_excess
  indicators.py     技术指标（均线 / MACD / RSI / BOLL / 九转，纯函数，只吃 close）
  fund_watch.py     基金检索的「检索池」：查过的全部记下（data/fund_watch.json），只在「更新数据」/ 每小时自动更新时一并拉；页面不联网
  reports.py        控制台输出
  charts.py         8 张 matplotlib 图表
  excel_export.py   Excel 报告
  markdown_report.py Markdown 报告
  update_docs.py    README/CLAUDE.md/docs 同步
  rebalance.py      实盘再平衡（被 streamlit_app 与 api/server.py 共同调用）
  pipeline.py       6 步编排
streamlit_app/     Web 再平衡面板旧版（app.py 主程序 + run.py 启动器）—— 已冻结，只读不改
web/               H5 前端（Vue 3 + Vite + Vant）—— 当前唯一维护的界面
api/               FastAPI/Starlette 后端，H5 的接口层
joinquant/         聚宽平台量化测试代码（独立于核心流水线）
portfolio_comparison/  多策略对比工具
```

**依赖分层**：0 `config/risk/experiment_log` → 1 `types/data/fetch/stats/charts/reports/excel_export/markdown_report/update_docs` → 2 `backtest/rebalance` → 3 `strategy_b` → 4 编排 `pipeline`；入口 `main.py`（延迟导入）。

## 外部参考
- [项目.md](项目.md) — 完整分析文档（架构深层解析、设计决策）
- Memory — `.workbuddy/memory/`（每日工作日志 + `MEMORY.md` 项目约定）
- 细分规范 — `docs/rules/`（h5-charts / h5-ui / selfcheck / live-trading / strategy）
