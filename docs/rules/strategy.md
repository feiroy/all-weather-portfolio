# 策略参考

> 拆出自 `CLAUDE.md`（2026-11-19）。**改策略逻辑、加资产/基金/桶、动 30Y 或回测起点口径前，先读本文件。**

| 策略 | 引擎 | 核心逻辑 | 资产 | 特点 |
|------|------|----------|------|------|
| V3-B 保守增强(20d) | `strategy_b.py::backtest_b` | 逆波动率 20d (max 0.25) + nonferr 75d | 7 (含 bond_10y) | Sharpe 最高 |
| V3-B 风险平价(20d) | `strategy_b.py::backtest_b` | 4 桶等权 HRP + nonferr 75d + gold 75d + sp500 75d + hs300 30d | 6 (无 bond_10y) | CAGR 最高 |
| V3c 多元 | `backtest.py::backtest_iv` | 逆波动率 20d + nonferr 75d + gold 75d + sp500 75d | 6 (无 bond_10y) | 最均衡 |

× 3-4 现金档：100% RP / 85% RP / 70% RP / 动态（仅 V3-B 系列）。

### 资产与桶

| 桶 | 资产 | V3-B Con | V3-B RP | V3c |
|----|------|:--------:|:-------:|:---:|
| 增长↑ | hs300, us_sp500 | ✓ | ✓ | ✓ |
| 收益垫 | credit | ✓ | ✓ | ✓ |
| 增长↓10Y | bond_10y | ✓ | — | — |
| 增长↓30Y | bond_30y | ✓ | ✓ | ✓ |
| 通胀↑ | gold, nonferr | ✓ | ✓ | ✓ |

V3-B RP 和 V3c 去掉了 bond_10y（CAGR +1.43pp，Sharpe 仅 -0.02）。

### 关键常量

| 常量 | 值 | 说明 |
|------|-----|------|
| `BACKTEST_START/END` | 2005-04-08 / 今天 | 只是上下界。面板从 **2006-12-19** 起（能化 PTA 代理起点）；三策略实际从 **2013-12-19** 起（红利低波代理起点），约 12.9 年。**这是加红利低波的代价：2008 与 2013 钱荒被排除在样本外**，只看 2006 年起的长历史请用「仅能化、不加红利低波」口径（5.95% / 7.02% / 7.02%）|
| `RISK_FREE_ANNUAL` | 0.017 | 无风险利率（10Y 国债 2026.07 实际值） |
| `GOLD_DIP_THRESHOLD` | 0.15 | 黄金抄底触发 |
| `GOLD_DIP_BOOST` | 2.5 | 黄金抄底倍数 |
| `HS300_DIP_THRESHOLD` | 0.25 | HS300 抄底触发（策略已不用，仅回测实验） |
| `HS300_DIP_BOOST` | 1.8 | HS300 抄底倍数（策略已不用，仅回测实验） |
| `HS300_PB_ENTRY` / `HS300_PE_EXIT` | 30 / 70 | AND 入场PB / 出场PE 分位 |
| `RISK_PARITY_TARGET_VOL` | 0.09 | 风险平价目标波动率 |
| `BOOTSTRAP_N_SIM` | 1000 | 蒙特卡洛次数 |
| `REBAL_MODE` | month_end | 调仓日：月末最后交易日（远离期货换月窗口，三策略受益） |

> 代码中的权威定义在 `config.py`。

### 数据口径：30 年国债（2026-11-08 审计后重写）
- 511130 上市（2024-03）前，`bond_30y` = 中债 30 年国债收益率重建的恒定期限总回报（`data.bond_total_return_from_yield`），对齐交易所日历后与 ETF 缝合，扣 `SAFETY_DEDUCT["bond_30y"] = 0.52%/年`（重建 vs 511130 重合期校准）。
- **禁止退回「10Y 日收益 × 3」或任何「收益率序列 × 久期倍数」的做法**：日收益里含票息，乘倍数会把票息一起放大（旧法 2015–2020 年化 11.36% vs 重建 6.45%，高估 4.9pp/年；修正后三策略年化 -0.53~-0.78pp）。
- `data/cgb_yields.csv` 必须覆盖 2014 起：`ak.bond_china_yield()` 不传日期只给 2020 一年（旧文件就是这样，利差法 2021 后静默退化成 ×3）。`fetch_cgb_yields` 按年分段拉，覆盖不到 2015-01 时 `synthesize_bond_30y` 直接报错，不静默回退。
- 银行间收益率在调休周六也有数据，重建序列必须对齐到 10Y ETF 的交易日历，否则面板会多出非交易所交易日（实测 2901 → 2947 行）。

### 数据口径：回测起点（2026-11-08 修复 c7e0bc6 截断 bug）
- **起点只切净值、不截数据（2026-11-14 用户：「2019 起最大回撤 3.6%，2020 起是 9%」）**：`/api/market/backtest` 与 `custom_compare` 一律用**全历史**跑权重，再在所选起点切净值、重设为 1，调仓次数只数起点之后的。**禁止 `panel_returns(panel.loc[start:])` 后再跑策略**：30/75 日均线和 20 日权重窗口会从零攒，起点后两三个月过滤不生效 —— 2020-01 起正好撞上 3 月疫情，标普 / 有色 / 能化满仓扛跌，风险平价回撤 -3.39% → -9.07%、年化 9.41% → 8.67%。自定义策略的基金历史不够预热时（如 2019-07 才有数据、要 75 日均线），把起点推到预热完成那天（`start_reason='warmup'`，`warmup_days = max(权重窗口, 生效的均线窗口, 波动窗口) + 1`），页面写明原因；固定权重不需要预热，「不再平衡」必须从起点那天才开始持有。回归 `tests/test_backtest_warmup.py`。
- `load_panel()` 的共同起点**只看核心资产**；`config.LATE_START_ASSETS`（短融）起点之前保持 NaN，由用到它的策略自己从它的起点开始（`pipeline.strategy_window`）。2026-10-30 c7e0bc6 给风险平价加短融后，面板取所有资产最晚起点，把保守增强 / V3c 也截到 2015（丢 9 年、提交说明却写「Con/V3c 不动」，V3c 9.89%→9.04%）。
- 面板转收益一律用 `data.panel_returns()`，**禁止 `panel.pct_change().dropna()`**：dropna 会按短融起点整行删除，等于又把所有策略截回 2015。新增历史短的资产也必须进 `LATE_START_ASSETS`，否则会截断全部策略。
- **风险平价不含短融**（2026-11-08 撤掉）：短融平均占 18.5%、几乎全从信用债挤出，2015→ A/B 年化 -0.42pp、MDD 只浅 0.65pp、夏普 +0.03，过不了 80/20；还让风险平价只能从 2015 起、三个策略区间不一致。要更稳用 85% / 70% 现金档，不要再把类现金资产塞进收益垫。
- 黄金 2004-11~2006-07 用 SPDR 持仓「总价值/总库存」推算美元金价，拼接点必须是伦敦金第一个真实日（`gold_cny.dropna().index.min()`）。上游用 `gold_cny.index.min()`（索引并进了汇率，落在 2005-01），中间一年半 ffill 成常数，接上伦敦金当天单日 +85.2%（V3c 年化被多算 0.28pp）。
- 写 `docs/data.json` / `index.html` 内嵌数据前用 `_json_safe` 把 NaN 转 null：风险平价没有 2008 等压力事件数据，原样写 `NaN` 会让浏览器 `JSON.parse` 整页失败。

### 策略工厂：页面调参验证，不改代码（2026-11-08）
- 「策略回测 → 我的策略 → 新增策略」支持 **加权方式（固定 / 逆波动率 / 风险平价）+ 加权窗口 + 单只上限 + 现金比例 + 逐基金趋势过滤窗口 + 逐基金分桶 + 波动上限 + 调仓频率**，保存后在页面上与内置三策略同图对比，不需要改 config。
- **硬约束：页面参数只做「名字翻译」，禁止复制回测逻辑**。所有计算走 `custom_backtest.build_engine_kwargs()` → `backtest()`，透传通道走 `run_engine()`（按 pipeline 同一规则调度 `backtest_b` / `backtest_iv`）。
- 两个必须踩过的坑：① 不能直调 `backtest()` 做透传 —— 它默认 `weighting_method='inverse_vol'`，`backtest_b` 默认 `hierarchical_rp`，直调会让「风险平价」静默变成逆波动率（8.63% → 8.00%）；② 收益要先在**全历史**上 `pct_change` 再切片，起点取「所有选中资产都有日收益」的第一天（同 `pipeline.strategy_window`），否则比内置策略晚一天。
- 验收（`tests/test_custom_strategy.py`）：把内置三策略的 `strategy_backtest_kwargs` 原样透传，自定义策略的 CAGR / MDD / 调仓次数必须与 `run_strategy_backtest` **逐位一致**；趋势过滤开关必须真的改变结果；固定权重模式行为不变；分桶随持仓变化、缺避风港必须报错。
- 新增**资产**仍需改数据层（`data/*.csv` + `config.ETF_META/ASSETS` 注册），但策略实验（换池子、调权重方式/窗口/频率/现金）全部在页面上完成。

### 自定义策略分桶一致性（硬约束 · 2026-11-09 用户「我新加一个基金，或者换了一个基金，删了一个基金，他咋知道还是按4个桶分配呢」）
`rp_buckets` 是「桶名 → 资产 key」的静态表，但用户在页面上随时增删改持仓；直接沿用复刻内置策略时的 4 桶快照，会让新基金静默拿 0 权重、删掉一只基金后桶数悄悄变化、卡片还写「分层风险平价(4桶)」——展示与实算不一致。

| 项 | 要求 |
|---|---|
| 唯一事实源 | `custom_backtest.bucket_plan(columns, rp_buckets)`：按**当前持仓**过滤桶内 key、删掉变空的桶；只要还有资产没被任何桶覆盖，整表退化成「每资产一桶」并返回 `fallback=True`。引擎（`build_engine_kwargs`）与页面展示（`bucket_info`）必须调**同一个函数**，禁止各算一套 |
| 编辑器 | 每只基金一行一个桶下拉（选项来自 `/api/market/strategy-funds` 的 `buckets` / `asset_bucket`）；保存时**从当前 funds 现生成** `rp_buckets`，不许沿用旧快照；有基金没选桶直接拦住保存 |
| 接口 | `custom_compare()` 必须回传 `bucket_info`（mode / count / buckets / requested）；卡片按 `mode` 显示真实桶结构，`fallback` 时显示**红色警告**「已退化为 N 桶（每资产一桶）」，并把加权方式改写成「风险平价(每资产一桶)」 |
| 趋势避风港（可配置） | 跌破均线的权重转给 `safe_asset`（`backtest()` 参数，默认 `credit`，内置三策略逐位不变）。自定义策略在编辑器「避风港」下拉里选持仓中任意一只（用户把城投债换成 `161119` 中债 LOF，2026-11-09 起支持）。组合里找不到它时趋势过滤会静默失效：编辑器保存前拦、后端 `custom_compare` 再显式 `ValueError`，两层都不能省。**报错必须点名实际持仓代码**并区分「不在当前持仓里」「权重为 0 被过滤」——用户替换债基后只数不变、页面看着仍像内置 8 只，只说「缺避风港」根本定位不到。前端 `isSafeAsset` 按 key + code 双认（6 位代码加入的城投债也要算），`safe_asset` 必须随策略保存 / 复刻 / 接口透传 |
| 代码别名 | 6 位代码 `511220` 与内部 key `credit` 取到的是同一条净值，但引擎按**列名**找避风港 / 配分桶 / 配逐资产趋势窗口。`custom_backtest.canonical_key()` 必须在进引擎前把「面板内资产的代码」统一归一化，`funds` / `trend_map` / `rp_buckets` **三处一起转**；前端 `isSafeAsset` 按 key 与 code 双重判断。否则同一只基金只因写法不同就被误报「缺避风港」且风控失效（2026-11-09 用户截图） |
| 卡片分段 | 「加权 / 趋势」这类一行多段的文字用 `.tseg`（`inline-block` + `white-space:nowrap`）逐段渲染，分隔符并进前一段；禁止把 `波动≤9%` 从中间折成两行（2026-11-09 截图验收发现） |

- 验收：`tests/test_custom_strategy.py` 的 `test_bucket_plan_follows_current_holdings` / `test_custom_compare_reports_effective_buckets` / `test_trend_filter_requires_safe_asset` / `test_safe_asset_accepts_code_alias`（代码写法与内部 key 写法 CAGR/MDD/曲线**逐位一致**）/ `test_safe_asset_configurable`（换避风港必须改变结果，指定持仓外的必须报错）；真实浏览器 7 场景（内置分桶行 → 复刻 8 行都有桶 → 未选桶被拦 → 新增基金后 4 桶·增长↓2 → 老快照红色退化警告 → 缺避风港 400 报错 → 代码别名不再误报），另验编辑器保存路径与每个 `.tseg` 单行渲染，页面 0 报错。

### 自定义策略上实盘（2026-11-11 用户「我自己加的策略可以保存为模板，然后按照我自己的策略进行买卖」）
要求里两个明确选择：**要支持第 10 只新基金**（不只内置 9 个资产）、策略**存服务端 `data/strategies.json`**（跟 git 多端同步，服务端读得到才算得出实盘权重）。

| 项 | 要求 |
|---|---|
| 策略库 | `allweather/strategies.py` 只做「存 + 校验 + 归一化 key」，不复制任何回测逻辑；`upsert/delete` 走「临时文件 + `os.replace`」。`canonicalize()` 必须过 `custom_backtest.canonical_key`（`511220 → credit`），否则实盘按 key 找不到位置、权重被摊到别的位置上 |
| 位置动态化 | 位置不再写死 9 个：`HG.slots_of(holdings)` = 配置里存在的内置位置（固定顺序）+ 自定义位置（按插入顺序）；`HG.slot_label()` 内置查 `SLOT_LABEL`，自定义读配置 `label`、兜底挂的第一只基金名。`all_codes/fund_meta/active/default_codes/slot_options` 全部改用 `slots_of`，禁止再直接 `for s in SLOTS` |
| 绑定时建位置 | `POST /api/acct/{aid}/strategy` 收到 `custom:*` 先 `HG.ensure_slots()`：只补不改（用户在同一位置换过的基金、改过的占比一律保留）。返回值 `added` 告诉前端新建了哪些位置 |
| 换策略预览 | `switch-preview` 必须**按换过去之后的位置体系**算（先 `ensure_slots` 再 `Portfolio`）：否则新基金那部分权重被摊到别的位置上，笔数 / 卖出金额 / 清仓名单全跟真下出来的不一样（2026-11-11 实测 14 笔 vs 真实 15 笔） |
| 实盘权重 | `custom_backtest.live_custom_weights()` = 内置策略 `live_target_weights` 的同一手法：非固定权重一律 `rebal_dates=[最后一天]`（「假如今天调仓」）；`freq='N'`（不再平衡）用 `_drifted()` 取漂到今天的权重，否则账本每月把它拉回目标；`cash_ratio` 按比例摊回满仓（实盘账户不留现金），诊断里 `cash_dropped` 标记。**先算权重再建 Portfolio** —— 算权重时会把新基金净值拉进本地缓存，Portfolio 才定得出价 |
| 缓存 | `_data_ver()` 要把 `data/strategies.json` 的 mtime 算进去；`_SW` 按 `(策略key, 数据版本)` 缓存，`upsert/delete` 后 `_SW`+`_P` 全清 |
| 前端入口 | 回测页「我的策略」每行加「用它实盘」→ `/?use=custom:<id>&acct=<aid>`，账户页读到 query 直接走同一个预览确认（用过就 `router.replace` 清参）；「换策略」选择器 = 内置三策略 + 自定义（`custom:<id>`），策略被删显示「自定义（已删除）」；预览弹窗除笔数金额外要显示 `added`、`cash_dropped`、`buckets_fallback`、`safe_missing`、`diag.asof` |
| 迁移 | 老的浏览器 localStorage（`aw-strategies`）只作一次性迁移来源：本地有、服务端没有的自动上传，成功的从本地删、失败的留着下次再试 |

- 验收：`tests/test_strategy_live.py`（位置顺序 / 自定义位置 label / `ensure_slots` 只补不改且幂等 / **新基金权重落在自己位置上而不是外溢** / 策略库校验与落盘 / key 归一化 / 原子写）；接口实测 `GET|POST|DELETE /api/strategies` 与 `switch-preview`（`added=['159915']`、`unplaced=[]`、15 笔订单）。
- **锁的硬约束（2026-11-12 服务卡死一小时的事故）**：`_LOCK` 里**禁止**调用 `_live()` / `strategy_weights()` / `Portfolio()`。这三个会互相调用，`threading.Lock` 同线程重入 = 永久阻塞，事件循环跟着死，所有接口 25 秒超时无响应（现场：`sample` 看到主线程停在 `lock_PyThread_acquire_lock`）。现在 `_LOCK` 是 `RLock`，且 `_portfolio()` 把「算权重 + 建 Portfolio」放在锁外，锁里只做 dict 读写。守护测试 `tests/test_server_deadlock.py`（业务逻辑全对、278 条全绿也拦不住这类错，必须单独测加锁结构）。实测 `/api/accounts` 首次 1.87s、第二次 0.008s，进程只占 115MB —— **不是内存问题**。
- **Streamlit 版仍按 `HG.SLOTS` 循环**（已冻结），自定义位置在那边看不到、也不能编辑 —— 自定义策略只走 H5。
- **位置开关跟着策略走（2026-11-14 用户：「风险平价里没有 10 年国债，如果没有，默认不要勾选」）**：`HG.apply_strategy_slots(holdings, assets, held)` 是唯一入口——策略资产池里的内置位置打开，不在池里的关闭，**有持仓的不关**（关了就看不到也卖不掉），自定义位置不动。新建账户（非复制）用它定默认开关；换策略的预览和真换共用 `server._switch_holdings()`（`ensure_slots` + `apply_strategy_slots`），预览弹窗显示「会打开 / 会关闭」。风险平价、V3c 不用 `bond_10y`，只有保守增强用。回归 `tests/test_slot_defaults.py`。
- **策略基金代码复用已挂这只基金的位置（2026-11-14 用户：「点击用它实盘后，选基配置里都乱了」）**：`HG.slot_for_key(holdings, key)` = 同名位置，否则**内置位置里挂着这个代码**的那个。`ensure_slots` 命中就不另建；`slot_weights` 把以代码为 key 的权重直接给那个位置；`unplaced_assets` 不再报它；`_switch_holdings` 先把策略资产映射成位置再 `apply_strategy_slots`。否则用户先在收益垫挂 161119、再绑用 161119 的自定义策略，会多出一个「161119」位置，收益垫被关掉，同一只基金出现两次。位置显示名一律走 `HG.slot_label`（不要 `SLOT_LABEL.get`，自定义位置会显示成代码）。回归 `tests/test_slot_defaults.py`。
- **建仓 / 新钱下单指引（2026-11-14 用户「操作的时候应该提示下，否则不知道怎么买」）**：`Portfolio.dca(amount, prices)` 场内按**最接近目标的整手**取（禁止回到一律向下取整：10 万建仓时 511130 只给 1 手、30 年国债少 9pp、9 千多块钱没处去），份数按现价（接口层 `QUOTE.snapshot` 传入，取不到退回净值、绝不拦单）；取整差额与场内佣金全部由**最大那笔场外**兜底，整笔钱刚好花完；兜底不够时从多买最多的场内一手一手退回；没有场外可兜底才退回向下取整并如实显示「剩下」。每行带 `step`（①场内 ②场外 ③兜底）、`how`（去哪个 App、买多少、参考价、佣金）、`note`（取整说明），整体带 `steps`。调仓页对总资产为 0 的账户显示「还没建仓 · 去建仓」，不显示「这一轮不用动 / 不用动 N 只」。回归 `tests/test_dca_build.py`。月度调仓（`_plan`）的场内取整尚未改。
- **场外份额要扣申购费（2026-11-16 用户「把手续费折算在买入的钱里，保证总投入不超过 10w 是吗」）**：场外的 `amount` 是**实付金额（含申购费）**，份额必须按 `(金额 − 申购费) / 净值` 算 —— 和 `_trade_from_body` 的 `shares = (amount - fee) / nav` 同一口径。原来一律 `金额 / 净值`，161119 费率 0.08% 时 10 万建仓多给约 30 份，跟 App 的确认份额对不上。实现：`HG.order_quantity(h, amount, nav, fee_rate=0.0)` 加可选费率（**默认 0，老调用点行为不变**），`dca` 的场外笔 / 兜底笔、`_plan` 的场外买入三处传 `FEES.get(code).get("buy_rate")`。**总支出口径不变**：兜底 `rest()` 减的本来就是实付金额，所以总投入还是正好等于输入的钱，不会超。场内不看费率（佣金是额外加的，另算）。
- **策略名长度（2026-11-14 用户「多打一个字打不进去」）**：上限只有一个数 `strategies.NAME_MAX = 30`，编辑器 `maxlength`、`strategies.norm` 截断、`custom_compare` 的曲线名三处共用（原来各写 16）。`custom_compare` 返回 `label`，回测页按 `label` 取曲线，不要再假设曲线名 == 策略名；和内置三策略同名直接拒绝保存。回归 `tests/test_strategy_name.py`（含编辑器 maxlength 与后端一致的断言）。
- **均线漏设提醒（2026-11-14 用户要求）**：编辑器 `trendMiss` —— 同类基金（按名字分：宽基股票 / 商品 / 红利低波，债券与避风港不查）至少还有一只、且**别的都设了**窗口，只有它是 0 → 该行输入框标红，下方两行写「没设均线，跌破也不会转避风港 / 同类的 X、Y 都设了」。**不按分桶判同类**：红利低波和沪深300 / 标普同在「增长↑」，但内置策略本来就不过滤红利低波，按桶比会误报。只提醒不拦保存。验收：用户那版漏设（006131、000217 为 0）两只标红、填上即消失；补齐版与内置复刻 0 误报；390 手机无残字。
- **交易记录带策略快照（2026-11-16 事故：账户卡上显示新策略，持仓却是旧策略买的）**：账户文件只有一个 `strategy` 字段（当前值），换过策略就**查不出**之前那几笔是按哪套权重下的单，只能拿份额跟两套策略的建仓建议反推（161119 买 33,784 份，B-RP 建议 33,815、自定义策略建议 36,188 —— 差 0.1% vs 6.6%），用户和开发者各说各话查了一晚上。现在 `_trade_from_body` 每笔都存 `strategy` 快照，优先级 **前端显式传的 > 原来那笔的（编辑时保留，别把历史冲掉）> 账户当前策略**；`/api/acct/{aid}/trades` 额外返回 `strategy_name`（老记录没有快照返回空串，前端不显示、不报错）。交易页顶部显示「跟随「X」· 其中 N 笔是换策略前记的」，每笔在 `strategy ≠ 当前` 时追加「当时跟「X」」。回归 `tests/test_trade_strategy.py`。
- **空账户换策略直切（2026-11-16 同一次事故）**：`Accounts.vue::doStrategy` —— `a.n_trades === 0`（一次交易都没记过）时**不发 `switch-preview`、不弹确认框**，直接 `POST /strategy` + toast。原因：空仓的预览全是 0（「要下 0 笔 / 卖 ¥0 / 买 ¥0」），看着像「就是确认一下」，一滑过去策略其实没换，后面照旧策略下了一整轮单。**必须用 `=== 0` 判断**，字段缺失（接口异常）要退回确认框那条安全路径，绝不能把「不知道有没有交易」当成空账户跳过预览。有持仓的账户仍然要确认那 N 笔。
