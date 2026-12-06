<template>
  <div class="page no-tab">
    <van-nav-bar class="subbar" title="基金详情" left-arrow @click-left="back" safe-area-inset-top />
    <div class="wrap">
      <van-skeleton v-if="!d" title :row="10" style="padding:16px" />
      <template v-else>
        <div class="card head">
          <!-- 名称从顶栏挪进卡片：顶栏只剩页面名，编号/类型才挂得上「标题旁边」，
               顶栏宽度有限、长基金名会被挤掉，放正文里也不会省掉任何信息 -->
          <div class="hrow">
            <h1 class="fname">{{ h.name }}</h1>
            <span class="code num">{{ h.code }}</span>
            <span class="kind">{{ h.otc ? '场外' : '场内' }}</span>
          </div>
          <div class="meta">
            <span v-if="h.slot" class="chipx">{{ h.slot }}</span>
            <!-- 目标与实际并排才看得出偏了多少，也避免「占账户」单独占一个胶囊、
               在手机上折行后只剩它一个孤零零挂在第二行 -->
            <span v-if="h.w_tgt != null" class="chipx">目标 {{ h.w_tgt.toFixed(1) }}%<template v-if="!h.otc"> · 实际 {{ h.w_now }}%</template></span>
            <!-- side/amount 是再平衡算出来的「这一轮该买卖多少」，没执行前台账里是查不到的，
                 所以写「建议」而不是「本轮」——后者会被读成已经成交 -->
            <span v-if="h.side" class="tag" :class="h.side === '买入' ? 'buy' : 'sell'">{{ h.liq ? '建议清仓' : '建议' + h.side }} ¥{{ money(h.amount, 0) }}</span>
            <span v-else-if="h.note" class="chipx">{{ h.note }}</span>
          </div>
          <!-- 场内市值按市价算，折溢价就用全站统一的徽标挂在数字边上 ——
               不另起一行写「净值口径 ¥21,912 / −125.78 / 差的就是折溢价」，
               那两个价格在下面栅格里并排摆着，多写一行只会把大数字挤散 -->
          <div class="mv num">¥{{ money(h.mv) }}<PremiumTag v-if="q && !h.otc" :q="q" class="mvpq" /></div>
          <div class="g">
            <!-- 今天净值还没出时 day/day_pct 是 0（不是「涨跌为零」），照原样写「+0.00」
                 就是在撒谎 —— 直接显示「待更新」（2026-11-18 用户要求） -->
            <!-- 「今日」只有数据日就是今天时才有数：净值 21:00 后才公布，白天看到的必然是
                 上一交易日的。绝不用昨天的数字冒充今天（2026-11-19 用户明确要求） -->
            <div><span>今日收益</span><b class="num" :class="dayPending ? 'pend' : tone(showDay)">{{ dayPending ? '待更新' : signed(showDay) }}</b></div>
            <div><span>今日收益率</span><b class="num" :class="dayPending ? 'pend' : tone(showDayPct)">{{ dayPending ? '待更新' : pct(showDayPct) }}</b></div>
            <div><span>持有收益</span><b class="num" :class="tone(h.hold)">{{ signed(h.hold) }}</b></div>
            <div><span>持有收益率</span><b class="num" :class="tone(h.hold_pct)">{{ pct(h.hold_pct) }}</b></div>
            <div><span>{{ h.otc ? '份额' : '股数' }}</span><b class="num">{{ qty(h.shares, h.unit) }}</b></div>
            <div><span>成本价</span><b class="num">{{ money(h.cost, 4) }}</b></div>
            <!-- 净值日 / 行情时间必须钉在数字底下：场外当天净值 21:00 后才公布，
                 场内市价却是实时的，两个价不同日。只给数字不给日期，用户会觉得乱
                 （2026-11-17：「30 年国债 ETF 收益率是今天的，为啥数据展示还是 16 号」） -->
            <div><span>最新净值</span><b class="num">{{ money(h.nav_px, 4) }}</b><i class="qd num" v-if="navDay">{{ navDay }}</i></div>
            <div v-if="h.otc"><span>占账户</span><b class="num">{{ h.w_now }}%</b></div>
            <div v-else><span>场内市价</span><b class="num">{{ h.spot ? money(h.px, 3) : '—' }}</b><i class="qd num" v-if="h.quote_at">{{ h.quote_at }}</i></div>
          </div>
        </div>

        <!-- 与 Python 版持仓详情同源：子页签切「净值走势 / 累计盈亏」，两张图都是完整 iframe 组件，
             不是 ECharts 简版折线：三层柱面板、有界视窗拖动缩放、逐笔成交 tooltip 都在图内 -->
        <div class="card chart-card">
          <div class="mode-seg" role="group" aria-label="看这只基金的">
            <button v-for="m in modes" :key="m" type="button" :class="{ on: sub === m }"
                    :aria-pressed="sub === m" @click="sub = m">{{ m }}</button>
          </div>
          <div class="frame-box" :style="{ height: frameH + 'px' }">
            <iframe ref="frame" :src="chartSrc" class="chart-frame" frameborder="0" scrolling="no"
                    :title="`${h ? h.name : ''} ${sub}`" @load="onFrameLoad" />
            <div v-if="frameLoading" class="frame-mask">正在加载走势…</div>
          </div>
          <div class="chart-note">
            <b v-if="d?.nav_stale" class="stale-warn">净值只到 {{ (d.nav_last || '').replace(/-/g, '/') }} —— 交易日 21:00 后陆续公布当日净值（QDII 晚一天），到点回首页点「更新数据」。</b>
            {{ note }}
          </div>
        </div>

        <!-- 每日明细：把收益日历里这只基金的每一格摊开。用户要「对照验证计算」，
             所以价格（净值 + 市价）、份额、收益、收益率、费用一字排开 —— 手算
             `份额 ×（今日价 − 昨日价）− 费用` 能直接对上，不用再去点收益日历。
             场内按市价、场外按净值（后端 px_kind 已标明），周/月/年按区间汇总。
             **和上面那张图无关，三个页签下都显示** —— 场内基金默认停在「市价走势」，
             只挂在「净值走势」下的话，30 年国债这类根本看不到（2026-11-17 用户：
             「每日盈亏所有基金都有吗，我怎么看的30年国债没有呢」）。 -->
        <div class="card day-card" v-if="daily.length">
          <div class="ch">
            <div class="st">{{ dpTitle }}</div>
            <div class="nav" v-if="dp === 'day'">
              <van-icon name="arrow-left" @click="calStep(-1)" :class="{ dis: !canCalStep(-1) }" title="上一个月" />
              <b class="num pick" @click="mpShow = true">{{ calY }}年{{ calM }}月<van-icon name="arrow-down" /></b>
              <van-icon name="arrow" @click="calStep(1)" :class="{ dis: !canCalStep(1) }" title="下一个月" />
            </div>
            <!-- 周/月/年：一屏 = 一整年（周 1..53 / 月 1..12），箭头翻年；和日视图翻月同一个手势。
                 年视图本来就是「一年一格」，各年按正序一次铺完，不需要箭头。
                 箭头禁用时必须给一句 toast（日视图那边用户「月份点不动」就是静默无反应）。 -->
            <div class="nav" v-else-if="dp !== 'year'">
              <van-icon name="arrow-left" @click="pStep(-1)" :class="{ dis: !canPStep(-1) }" :title="dp === 'week' ? '上一个月' : '上一年'" />
              <b class="num">{{ dp === 'week' ? pMonText : pY + '年' }}</b>
              <van-icon name="arrow" @click="pStep(1)" :class="{ dis: !canPStep(1) }" :title="dp === 'week' ? '下一个月' : '下一年'" />
            </div>
            <span class="seg2" role="group" aria-label="时间粒度">
              <button v-for="p in PERIODS" :key="p.k" :class="{ on: dp === p.k }"
                      :aria-pressed="dp === p.k" @click="setPeriod(p.k)">{{ p.t }}</button>
            </span>
          </div>
          <!-- 日：一个月一屏的日历，可左右翻月。逐日台账是只增不减的，平铺列表跑一年就是
               250 行；日历永远只有 5~6 行格子，翻月的成本是一下点击。点某天在下面看那天的
               明细（净值/市价/份额/收益/费用）。
               格子本身用 `ReturnCal`（全站唯一一份日历实现，和市场 · 基金详情、收益明细同一套）。 -->
          <template v-if="dp === 'day'">
            <ReturnCal mode="日" :cells="calView" :fmt="calFmt" :sel="selDate" clickable
                       @select="c => (selDate = c.key)" />
            <div class="cal-note" v-if="!selRow">点日历里有颜色的那天，看当天的收益和净值</div>

            <!-- 点月份直接选：翻页箭头一格格挪，月份多了就烦；这里把有记录的月份连当月合计一起列出来 -->
            <van-popup v-model:show="mpShow" position="bottom" round class="mp-pop">
              <div class="mp">
                <div class="mp-h">选择月份<span class="mp-n">{{ monthList.length }} 个月有记录</span></div>
                <div class="mp-list">
                  <button v-for="m in monthList" :key="m.k" :class="{ on: m.k === curMonthKey }"
                          @click="gotoMonth(m.k)">
                    <span>{{ m.label }}<i>{{ m.n }} 期</i></span>
                    <b class="num" :class="tone(m.pnl)">{{ signed(m.pnl) }}</b>
                  </button>
                </div>
              </div>
            </van-popup>
          </template>
          <!-- 周 / 月 / 年：同一套格子，只是格子里装的是「期间 + 收益 + 收益率」。
               点开就是同一张明细条。 -->
          <template v-else>
            <ReturnCal :mode="PERIOD_CN[dp]" :cells="calView" :fmt="calFmt" :sub-fmt="calSub"
                       :sel="selDate" clickable @select="c => (selDate = c.key)" />
          </template>
          <!-- 选中期明细：**一行**放完。不写日期和星期 —— 上面选中的格子本身就是那一天，
               再写一遍「2026/11/18 周三」既占掉 88px（390 下这行只有 318px）又没什么信息。
               日视图和周/月/年共用这一份，不再各写一遍（改一处漏一处就是这么来的）。 -->
          <div class="sel-day" v-if="selRow">
            <span v-if="selRow.act" class="mark" :class="actCls(selRow.act)">{{ selRow.act }}</span>
            <!-- 收益和收益率不能并排放两个裸数字（CLAUDE.md「H5 数值排版」）：留「收益」标签 + 数值。
                 收益率不再重复写在条里 —— 上面选中的格子里就是它，两处都写既重复又占 40px。 -->
            <span class="sd-pnl">
              <i class="k">收益</i>
              <b class="num" :class="tone(selRow.pnl)">{{ selRow.state || signed(selRow.pnl) }}</b>
            </span>
            <span class="kv kvs"><i>{{ selPx.k }}</i><b class="num">{{ selPx.v }}</b></span>
            <span class="kv"><i>份额</i><b class="num">{{ qty(selRow.shares, h.unit) }}</b></span>
            <!-- 费用只在买卖当天有值，其余日子整列都是「—」，占宽度不给信息 -->
            <span class="kv" v-if="selRow.fee"><i>费用</i><b class="num">{{ money(selRow.fee) }}</b></span>
          </div>
          <div class="foot">
            <span class="fee-sum">累计费用 <b class="num">{{ money(feeTotal) }}</b><template v-if="feeKindText">（{{ feeKindText }}）</template></span>
            <!-- 格子右上角的圆点是什么意思，得有一句解释：没有买卖的那屏不显示，不白占地方 -->
            <span class="cal-key" v-if="hasAct"><i class="kdot buy"></i>买入<i class="kdot sell"></i>卖出</span>
          </div>
        </div>

        <div class="sec-t"><span>它的成交 · {{ d.trades.length }} 笔</span></div>
        <van-cell-group inset>
          <van-cell v-for="t in d.trades" :key="t.i">
            <template #title>
              <span class="tag" :class="t.side === '买入' ? 'buy' : 'sell'">{{ t.side }}</span>
              <span class="td num">{{ t.date.replace(/-/g, '/') }}</span>
            </template>
            <template #label><span class="num">{{ money(t.shares, h.otc ? 2 : 0) }} {{ h.unit }} × {{ money(t.nav, 4) }}</span></template>
            <template #value><b class="num" :class="t.side === '买入' ? 'up' : 'down'">¥{{ money(t.amount) }}</b></template>
          </van-cell>
          <van-empty v-if="!d.trades.length" image-size="60" description="还没有成交" />
        </van-cell-group>
        <div class="act">
          <van-button round block type="primary" icon="plus"
                      :to="{ path: `/a/${aid}/record`, query: { code } }">记一笔这只基金</van-button>
        </div>
      </template>
    </div>
  </div>
</template>
<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showFailToast, showToast } from 'vant'
import { get, peek } from '../api'
import { money, signed, pct, tone, qty } from '../fmt'
import PremiumTag from '../components/PremiumTag.vue'
import ReturnCal from '../components/ReturnCal.vue'
import { weekSlotsOfMonth, monthSlots, yearSlots, isoWeekMonth } from '../utils/periodGrid'
import { isToday } from '../utils/asof'

const route = useRoute(), router = useRouter()
const aid = route.params.aid, code = route.params.code
const url = `/api/acct/${aid}/holding/${code}`
const d = ref(peek(url) || null)
get(url).then(x => { d.value = x }).catch(e => showFailToast(e.message))
const h = computed(() => d.value?.holding)
const back = () => (window.history.state?.back ? router.back() : router.replace(`/a/${aid}`))

// 市值 / 收益 / 收益率都是后端算好的：场内按市价、场外按净值（Portfolio.px_now），
// 前端不再自己算一遍 —— 两处各算一份，迟早会对不上。
// 这里只用 q 拿折溢价徽标（那是「现价 vs 净值」的关系，后端不返回）。
const q = ref(null)
get(`/api/market/premium?codes=${code}`)
  .then(r => { q.value = (r.rows || [])[0] || null })
  .catch(() => { /* 拿不到行情就不显示徽标，数字不受影响 */ })
// 今日盈亏由后端从收益日历里取（市值变化 − 当日净流入），当天建仓的也有数，
// 前端不再需要「今天刚买入 → 显示 —」那套特殊处理
// 每日明细：收益日历里这只基金每一期的原始数据，按日期正序（和图同方向）。
// 价格给两个：净值（场外按它算收益）和市价（场内按它算）—— 用户核对时要拿市价×份额。
// 周/月/年由后端按 `period` 聚合：收益、费用求和，收益率用期初投入的钱重算。
const PERIODS = [{ k: 'day', t: '日' }, { k: 'week', t: '周' }, { k: 'month', t: '月' }, { k: 'year', t: '年' }]
const dp = ref('day')
// 标题跟着粒度走：「每日收益」切到月要变「每月收益」，否则一眼看不出表里是什么周期
const dpTitle = computed(() => ({ day: '每日收益', week: '每周收益', month: '每月收益', year: '每年收益' }[dp.value]))
const daily = ref([])
const feeTotal = ref(0)
const feeKind = ref({})

// ---- 日视图：一个月一屏的日历 ----
// 逐日台账只增不减，平铺列表跑一年 250 行；日历永远只有 5~6 行格子。
// 格子的收益率直接用后端给的 pct（市值变化 − 净流入 算出来的），**不是**净值比值——
// 账户口径要扣掉买入卖出，用净值相除会把建仓当天的成本算成收益。
// 格子本身由 `ReturnCal.vue` 画（全站唯一一份日历实现），这里只负责喂数据。
const PERIOD_CN = { day: '日', week: '周', month: '月', year: '年' }
const pad2 = n => String(n).padStart(2, '0')
const dayMap = computed(() => Object.fromEntries(daily.value.map(r => [r.date, r])))
/** 有数据的月份（升序），翻月的边界靠它判断：没持仓的月份不给翻，免得翻到一片空白 */
const calMonths = computed(() => [...new Set(daily.value.map(r => String(r.date).slice(0, 7)))].sort())
const lastCal = computed(() => calMonths.value[calMonths.value.length - 1] || '')
const calY = ref(+String(lastCal.value).slice(0, 4) || new Date().getFullYear())
const calM = ref(+String(lastCal.value).slice(5, 7) || new Date().getMonth() + 1)
const selDate = ref('')
const calCells = computed(() => {
  const y = calY.value, m = calM.value
  const n = new Date(y, m, 0).getDate()
  const lead = (new Date(y, m - 1, 1).getDay() + 6) % 7    // 周一开头
  const cells = Array(lead).fill(null)
  const by = dayMap.value
  for (let k = 1; k <= n; k++) {
    const date = `${y}-${pad2(m)}-${pad2(k)}`
    const r = by[date]
    cells.push({ d: k, date, r, p: r && !r.state ? r.pct : null })
  }
  return cells
})
// ---- 周 / 月 / 年：按日历上真实的期间正序铺（和收益明细 Period.vue 同一套）----
// 2026-12-06 用户：「周，月和日一样是确定的年份的，需要每个周，月都展示出来，没有的不填就行了」
// →「为啥不能做的类似这个页面的，又开始不遵守规范了，又开始另外造页面了」。
// 所以槽位不在这里算：`utils/periodGrid.js` 一份，收益明细、市场基金详情用的是同一份；
// 这里只管把后端的行按 label 填进槽位，没数据的期留空（格子显示「—」）。
const pYears = computed(() => [...new Set(daily.value.map(r => +String(r.label).slice(0, 4)))]
  .filter(y => y > 2000).sort((a, b) => a - b))
const pY = ref(0)
watch(pYears, ys => {
  if (!ys.includes(pY.value)) pY.value = ys.length ? ys[ys.length - 1] : 0
}, { immediate: true })
const pIdx = computed(() => pYears.value.indexOf(pY.value))
// 周视图和日视图一样：**一屏一个月**（4~5 个周格），箭头翻月。
// 2026-12-06 用户：「一个月能有12周吗，你咋给改成12周了」—— 「一屏 12 格」是我理解错了，
// 周的上级就是月：一个月 4~5 周，屏头也是「2026年12月」，和日视图同一个手势。
const pMon = ref('')                                    // 周视图当前月 'YYYY-MM'
const weekMonths = computed(() => {
  const s = new Set()
  for (const r of daily.value) {
    const m = /^(\d{4})年第(\d+)周$/.exec(r.label || '')
    if (m) s.add(isoWeekMonth(+m[1], +m[2]))            // 跨月那周按周四归月，和槽位同一口径
  }
  return [...s].sort()
})
watch(weekMonths, ms => {
  if (!ms.includes(pMon.value)) pMon.value = ms.length ? ms[ms.length - 1] : ''
}, { immediate: true })
const pMonIdx = computed(() => weekMonths.value.indexOf(pMon.value))
const pMonText = computed(() => (pMon.value
  ? `${+pMon.value.slice(0, 4)}年${+pMon.value.slice(5, 7)}月` : ''))
const canPStep = k => (dp.value === 'week'
  ? (pMonIdx.value + k >= 0 && pMonIdx.value + k < weekMonths.value.length)
  : (pIdx.value + k >= 0 && pIdx.value + k < pYears.value.length))
function pStep(k) {
  if (!canPStep(k)) {
    const msg = dp.value === 'week'
      ? `${pMonText.value} 是${k < 0 ? '最早' : '最新'}有数据的月份了`
      : `${pY.value}年 是${k < 0 ? '最早' : '最新'}有数据的年份了`
    showToast({ message: msg, position: 'bottom' })
    return
  }
  if (dp.value === 'week') pMon.value = weekMonths.value[pMonIdx.value + k]
  else pY.value = pYears.value[pIdx.value + k]
  // 翻完之后选中项要跟着走：日视图翻月也是这么处理的（`pickDefaultDay`）。
  // 不跟就会翻到一片空白的一屏、下面还挂着上一屏的收益明细，读起来像串行。
  const v = periodSeq.value.filter(c => c.row)
  selDate.value = v.length ? v[v.length - 1].row.date : ''
}
const periodSeq = computed(() => {
  if (!daily.value.length || dp.value === 'day') return []
  const by = new Map(daily.value.map(r => [r.label, r]))   // 后端每行的 label 就是期间（2026年第47周 / 2026年10月 / 2026年）
  const slots = dp.value === 'year' ? yearSlots(pYears.value)
    : dp.value === 'month' ? monthSlots(pY.value)
    : pMon.value ? weekSlotsOfMonth(+pMon.value.slice(0, 4), +pMon.value.slice(5, 7)) : []
  return slots.map(s => ({ ...s, row: by.get(s.label) || null }))
})
// 喂给 ReturnCal 的格子：日视图一格一天（含「待更新」），周/月/年一格一期
const calView = computed(() => (dp.value === 'day'
  ? calCells.value.map(c => (c ? {
      key: c.date, d: c.d, v: c.p, p: c.p,
      state: (c.r && c.r.state) || '', act: (c.r && c.r.act) || '',
    } : null))
  : periodSeq.value.map(c => (c.row
      ? { key: c.row.date, label: c.name, v: c.row.pnl, p: c.row.pct, state: c.row.state || '', act: c.row.act || '' }
      : { key: c.label, label: c.name, v: null, p: null, state: '', act: '' }))))
// 没有数据的期写「—」（收益明细就是这么做的），日视图的空日子保持空白
const calFmt = c => c.state || (dp.value === 'day'
  ? (c.v == null ? '' : pct(c.p))
  : (c.v == null ? '—' : signed(c.v)))
// 周/月/年同时给收益率（第二行小字）：期间收益额和收益率要能一起看
const calSub = c => ((c.state || c.p == null) ? '' : pct(c.p))
// 买卖记号：实心 = 买入，空心 = 卖出/清仓；同一天有买有卖（act = 买入/卖出）按买入算实心。
// 日历格子里的圆点由 ReturnCal 按同一个规则画，明细条胶囊也用它，免得三处各判一次。
const actCls = a => (String(a || '').includes('买') ? 'buy' : 'sell')
// 当前这一屏有没有成交：没有就不显示「● 买入 ○ 卖出」这行图例
const hasAct = computed(() => calView.value.some(c => c && c.act))
const selRow = computed(() => (selDate.value ? dayMap.value[selDate.value] : null))
// 明细条只给**当天真正用来计价的那个价**：场内是市价、场外是净值（后端 px_kind 已标明，
// 场内没行情时也会退回净值）。两个价并排摆着既占宽度（390 下这行只有 316px），
// 也容易拿错价去对账 —— 场外的 px 其实就是净值四舍五入到 3 位（1.8178 → 1.818）。
const selPx = computed(() => {
  const r = selRow.value
  if (!r) return { k: '净值', v: '—' }
  const isPx = r.px_kind === '市价'
  const v = isPx ? r.px : r.nav
  return { k: isPx ? '市价' : '净值', v: v == null ? '—' : v.toFixed(isPx ? 3 : 4) }
})
function shiftMonth(k) {
  const t = new Date(calY.value, calM.value - 1 + k, 1)
  return `${t.getFullYear()}-${pad2(t.getMonth() + 1)}`
}
const canCalStep = k => calMonths.value.includes(shiftMonth(k))
// 箭头禁用时点了什么都不发生，用户会以为坏了（2026-11-18：「月份点不动」）。
// 这个账户 11/16 才建仓，前后确实只有 11 月一个月，但这件事得说出来。
const firstCal = computed(() => calMonths.value[0] || '')
function calStep(k) {
  if (!canCalStep(k)) {
    const m = String(k < 0 ? firstCal.value : lastCal.value).replace('-', '年') + '月'
    showToast({ message: k < 0 ? `${m} 是这个账户最早的月份了` : `${m} 已经是最后一个月了`, position: 'bottom' })
    return
  }
  const t = new Date(calY.value, calM.value - 1 + k, 1)
  calY.value = t.getFullYear()
  calM.value = t.getMonth() + 1
  pickDefaultDay()          // 翻到哪个月就选那个月最后一条记录，下面的明细跟着走
}
// 点月份弹出来的选择面板：有记录的月份 + 当月收益合计（直接求和，线性可加）
const mpShow = ref(false)
const curMonthKey = computed(() => `${calY.value}-${pad2(calM.value)}`)
const monthList = computed(() => {
  const by = {}
  for (const r of daily.value) {
    const k = String(r.date).slice(0, 7)
    const g = by[k] || (by[k] = { k, n: 0, pnl: 0 })
    g.n++
    g.pnl += Number(r.pnl || 0)
  }
  return Object.values(by)
    .sort((a, b) => (a.k < b.k ? 1 : -1))          // 近的月份在上
    .map(g => ({ ...g, label: `${g.k.slice(0, 4)}年${Number(g.k.slice(5, 7))}月`,
                 pnl: Math.round(g.pnl * 100) / 100 }))
})
function gotoMonth(k) {
  calY.value = +k.slice(0, 4)
  calM.value = +k.slice(5, 7)
  pickDefaultDay()
  mpShow.value = false
}
/** 切到这个月时默认选中当月最后一条有数据的记录（通常就是今天），下面直接给明细 */
function pickDefaultDay() {
  const pre = `${calY.value}-${pad2(calM.value)}`
  const inMonth = daily.value.filter(r => String(r.date).startsWith(pre))
  selDate.value = inMonth.length ? inMonth[inMonth.length - 1].date : ''
}

const feeKindText = computed(() =>
  Object.entries(feeKind.value).map(([k, v]) => `${k} ${money(v)}`).join(' · '))

function loadDaily() {
  get(`/api/acct/${aid}/holding/${encodeURIComponent(code)}/daily?period=${dp.value}`)
    .then(r => {
      daily.value = r.rows || []
      feeTotal.value = r.fee_total || 0
      feeKind.value = r.fee_kind || {}
      const last = daily.value[daily.value.length - 1]
      if (dp.value === 'day') {
        // 日历停在最后一条数据所在的月份
        if (last) {
          calY.value = +String(last.date).slice(0, 4)
          calM.value = +String(last.date).slice(5, 7)
        }
        pickDefaultDay()
      } else {
        // 周/月/年：选中最新一期（正序铺开，它在最右边那一屏的末尾）
        selDate.value = last ? last.date : ''
      }
    })
    .catch(() => { /* 明细拿不到不影响其它内容 */ })
}
loadDaily()
function setPeriod(k) {
  if (dp.value === k) return
  dp.value = k
  loadDaily()
}

const showDay = computed(() => h.value?.day)
const showDayPct = computed(() => h.value?.day_pct)
// 「今日收益」能不能出数：数据日必须是今天，且这只基金当天净值不是「待更新」。
// 2026-11-19 用户：没有跑出真正收益之前，要显示「还没有」，不能拿昨天的顶上。
const dayPending = computed(() => !isToday(d.value?.asof) || !!h.value?.day_state)
// 净值日（11/16）—— 「最新净值」那格底下的日期。行情时间是后端给的 quote_at，
// 就是这份估值算价时用的那一份行情的时间，不是「现在几点」。
const navDay = computed(() => {
  const s = d.value?.nav_last || ''
  return s ? s.replace(/-/g, '/').slice(5) : ''
})

// 场内 ETF 多一个「市价走势」并默认打开（能变现的是市价，用户对着 App 看的就是这条）；
// 场外申购赎回都按净值成交，没有第二个价，has_price 为假时这个页签直接不出现。
// 「累计盈亏」一直在：没卖出过时数值和「持有收益」相同，但它画的是**这条曲线怎么走过来的**，
// 不是重复一个数。2026-11-17 我按「没卖出就藏起来」处理过一版，用户当场问「怎么累计收入
// 都没了」—— 用户问「这个是干啥的」是要解释，不是要删。
const modes = computed(() => (d.value?.has_price
  ? ['市价走势', '净值走势', '累计盈亏'] : ['净值走势', '累计盈亏']))
const sub = ref('净值走势')
watch(() => d.value?.has_price, v => { sub.value = v ? '市价走势' : '净值走势' }, { immediate: true })
const viewOf = m => (m === '累计盈亏' ? 'pnl' : m === '市价走势' ? 'price' : 'trade')
const chartSrc = computed(() =>
  `/api/acct/${aid}/holding/${encodeURIComponent(code)}/chart?view=${viewOf(sub.value)}`)

const frame = ref(null), frameLoading = ref(true), frameH = ref(700)
const onFrameLoad = () => {
  const el = frame.value
  if (!el || el.getAttribute('src') !== chartSrc.value) return   // 快速切换时忽略旧 iframe 的 load
  frameLoading.value = false
}
// iframe 内 ResizeObserver 上报 #wrap 的真实内容底部：直接采用，可增可减。
// 旧逻辑用 Math.max 只扩不缩，从「净值走势」切到内容更少的「累计盈亏」时会留下多余空白。
const onMsg = e => {
  if (!frame.value || e.source !== frame.value.contentWindow) return
  const v = Number(e.data?.__awFrameHeight)
  if (v >= 200) frameH.value = Math.ceil(v) + 8   // 过滤 DOM 未铺开时的瞬时过小值
}
onMounted(() => window.addEventListener('message', onMsg))
onBeforeUnmount(() => window.removeEventListener('message', onMsg))
watch(sub, () => {
  frameH.value = sub.value === '累计盈亏' ? 620 : 700
  frameLoading.value = true
})
// 每张图一句「这是什么」，不写操作提示（拖动/缩放图内自带）。原来累计盈亏那句
// 有 100 多字，用户 2026-11-17 说「加这么多备注依然很难理解」，压到一句。
const note = computed(() => {
  const trend = d.value?.trend
  const suffix = !trend || sub.value === '累计盈亏' ? ''
    : !trend.signal
    ? ` ${trend.label} 仅作走势参考，不参与当前策略的调仓信号；按此前 ${trend.window} 个观测计算，不含当天。`
    : sub.value === '市价走势'
    ? ` ${trend.label} 为对应市价均线；调仓信号以「净值走势」里的同窗口均线为准。`
    : ` ${trend.label} 是策略信号线，按此前 ${trend.window} 个净值观测计算，不含当天。`
  return (sub.value === '累计盈亏'
    ? '这只基金一共赚了多少：手上浮盈 + 已经卖掉落袋的（都扣了手续费）。没卖过时和「持有收益」是同一个数，卖出后曲线不会掉下来。'
    : sub.value === '市价走势'
    ? '场内收盘价，和券商 App 是同一条线；和「净值走势」的差就是折溢价，上面卡片的市值和收益率都按这条算。'
    : '单位净值，场外申赎成交用的就是这个数。悬停在买卖点上能看份额和成交净值。') + suffix
})
</script>
<style scoped>
/* 顶栏标题与其它二级页（SubBar）同字号同字重 */
.subbar :deep(.van-nav-bar__title){ font-size:17px; font-weight:650; color:var(--ink); }
/* 主标题 + 编号/类型徽标同排：名称可换行，徽标不缩，窄屏徽标整体落到第二行 */
.hrow{ display:flex; align-items:baseline; gap:7px; flex-wrap:wrap; }
.fname{ font-size:17px; font-weight:650; line-height:1.35; margin:0; letter-spacing:-.2px; color:var(--ink); min-width:0; }
.code{ flex:none; font-size:11.5px; font-weight:600; line-height:18px; padding:0 7px; border-radius:6px;
  color:var(--brand); background:var(--brand-soft); letter-spacing:.3px; }
.kind{ flex:none; font-size:11.5px; font-weight:500; line-height:18px; padding:0 7px; border-radius:6px;
  color:#475569; background:#F1F3F6; }
/* 次要事实排一行：分类 / 目标 / 本轮动作。一律用等距小胶囊，不再靠「·」串起来 */
.meta{ display:flex; align-items:center; gap:6px; flex-wrap:wrap; margin-top:9px; }
.chipx{ font-size:11.5px; line-height:18px; padding:0 7px; border-radius:6px; color:var(--sub); background:#F6F7F9; white-space:nowrap; }
.head .mv{ font-size:28px; font-weight:700; margin:12px 0 12px; letter-spacing:-.5px; }
/* 指标栅格：4 等分列 + 每格居中（与首页资产卡同一套，见 CLAUDE.md「KPI 行对齐」） */
.g{ display:grid; grid-template-columns:repeat(4,1fr); column-gap:10px; row-gap:12px;
  border-top:1px solid var(--line); padding-top:12px; }
.g > div{ min-width:0; text-align:center; }
@media (max-width:420px){ .g span{ font-size:11px; } .g b{ font-size:13.5px; } }
.g span{ display:block; font-size:12px; color:var(--muted); }
.g b{ display:block; font-size:14px; font-weight:600; margin-top:3px; }
/* 「待更新」是状态不是数字：不上涨跌色，压成次要灰，避免被当成 +0.00 的收益 */
.g b.pend{ color:var(--muted); font-weight:500; }
/* 净值日 / 行情时间：格子底下一行更小的灰字，把「两个价不同日」写清楚 */
.g .qd{ display:block; margin-top:1px; font-size:10.5px; font-style:normal; line-height:1.3;
  color:var(--muted); opacity:.9; letter-spacing:-.2px; white-space:nowrap; }
/* 折溢价徽标跟在市值大数字后面：28px 字配 11px 胶囊，靠 vertical-align 对上基线 */
.mvpq{ margin-left:8px; vertical-align:7px; }
/* 当天买入这类一句话说明：小而轻，别把卡片写成说明书 */
/* 电脑端卡片 936 宽，若照手机顺序竖排，右半边整片留白 → 标题块和市值左右分列，
   指标栅格仍横跨整行；手机不参与（900 以下沿用上面的纵向顺序） */
@media (min-width:900px){
  .head{ display:grid; grid-template-columns:1fr auto; column-gap:32px; align-items:start; }
  .hrow{ grid-column:1; grid-row:1; }
  .meta{ grid-column:1; grid-row:2; }
  .head .mv{ grid-column:2; grid-row:1 / span 2; align-self:center; margin:0; font-size:32px; text-align:right; }
  .g{ grid-column:1 / -1; grid-row:3; margin-top:16px; }
}
.chart-card{ padding-bottom:6px; }
/* 收益明细整块：日视图是月历、周/月/年是格子，两者共用同一张「选中期明细条」。
   日期严格写 2026/11/16，不简写。 */
.day-card{ padding-bottom:8px; }
/* 这一行现在有「标题 + 月份翻页 + 日/月/年」三段：标题不许被压缩换行，翻页和分段靠 auto 外距推到右边 */
.day-card .ch{ display:flex; align-items:center; gap:8px; margin-bottom:10px; }
.day-card .ch .st{ flex:none; white-space:nowrap; font-size:14px; font-weight:600; color:var(--ink); }
/* 日视图日历：与「市场 · 基金详情」的收益日历同一套视觉（周一起头的 7 列网格）。
   这一行有三段：标题 / 月份翻页 / 日周月年。翻页靠 margin-left:auto 顶到右边，
   但两个 auto 会平分剩余空间（月份跑到标题旁边、按钮单飞），所以「有 nav 时的 seg2」
   必须写在后面并改成固定间距。 */
.day-card .ch .nav{ display:flex; align-items:center; gap:2px; margin-left:auto; font-size:12.5px; }
.day-card .ch .seg2{ margin-left:auto; }
.day-card .ch .nav + .seg2{ margin-left:8px; }
.day-card .ch .nav b{ font-weight:600; color:var(--ink); white-space:nowrap; text-align:center;
  min-width:0; overflow:hidden; text-overflow:ellipsis; }
.day-card .ch .nav :deep(.van-icon){ cursor:pointer; padding:4px; color:var(--muted); font-size:13px; }
/* 不能翻的方向：淡色 + not-allowed，点下去用 toast 说明为什么（静默无反应会被当成坏了） */
.day-card .ch .nav :deep(.dis){ opacity:.35; cursor:not-allowed; }
/* 月份本身可点：直接弹月份列表，不用一格格挪 */
.day-card .ch .nav .pick{ display:inline-flex; align-items:center; gap:2px; cursor:pointer; padding:2px 4px; border-radius:6px; }
.day-card .ch .nav .pick:active{ background:#F1F3F6; }
.day-card .ch .nav .pick :deep(.van-icon){ font-size:11px; padding:0; }
/* 选中期明细：**一行**放完（买卖 · 收益 · 净值 · 市价 · 份额 · 费用）。
   两行版本（上面日期+收益、下面四个等分格）把卡片撑高一截，而这几个只是核对字段：
   横着读一遍比上下跳着看快，手机上也能同屏看见日历和明细。日期/星期不写 ——
   选中的格子就是那一天，写出来白占 88px。
   390 下这一行只有 318px，六段必须挤：字号跟着视口走（10~12px），间距收到 6px。 */
.sel-day{ display:flex; align-items:baseline; gap:0 6px; min-width:0; overflow-x:auto;
  margin-top:10px; padding:9px 10px; border-radius:10px; background:#F7F8FA;
  font-size:clamp(10px, 2.7vw, 12px); scrollbar-width:none; }
.sel-day::-webkit-scrollbar{ display:none; }
.sel-day .mark{ padding:0 4px; border-radius:4px; font-size:9.5px; font-weight:500; white-space:nowrap;
  color:var(--brand); background:var(--brand-soft); }
.sel-day .mark.sell{ color:var(--down); background:#E7F6EC; }
/* 收益 + 括号里的收益率：同一组，中间不留额外间距，别读成两个独立数字 */
.sd-pnl{ white-space:nowrap; }
.sd-pnl .k{ margin-right:4px; font-size:9.5px; font-style:normal; color:var(--muted); }
.sd-pnl b{ font-weight:600; }
.sd-pnl b + b{ font-weight:500; }
/* 核对字段：小号灰标签 + 紧挨着的数值，横排一行 */
.kv{ display:inline-flex; align-items:baseline; gap:3px; white-space:nowrap; }
/* 核对字段整组靠右：左边「买卖 · 收益」是结论，右边这几个是对账用的状态，中间留白比挤在左边好读 */
.kv.kvs{ margin-left:auto; }
.kv i{ font-style:normal; font-size:9.5px; color:var(--muted); }
.kv b{ font-weight:600; color:var(--ink); font-variant-numeric:tabular-nums; }
.cal-note{ margin-top:10px; font-size:11.5px; color:var(--muted); }
/* 月份选择面板：一行一个月，右边给当月收益合计 */
.mp{ padding:2px 0 10px; }
.mp-h{ display:flex; align-items:baseline; gap:8px; padding:13px 16px 8px;
  font-size:13px; font-weight:600; color:var(--ink); }
.mp-h .mp-n{ font-size:11.5px; font-weight:400; color:var(--muted); }
.mp-list{ max-height:56vh; overflow-y:auto; }
.mp-list button{ display:flex; align-items:center; width:100%; padding:11px 16px; border:0;
  background:none; font:inherit; font-size:13px; color:var(--ink); text-align:left; cursor:pointer; }
.mp-list button.on{ background:var(--brand-soft); color:var(--brand); font-weight:600; }
.mp-list button span{ flex:1; min-width:0; }
.mp-list button i{ margin-left:6px; font-style:normal; font-size:11px; color:var(--muted); }
.mp-list button.on i{ color:var(--brand); opacity:.85; }
.mp-list button b{ font-weight:600; font-variant-numeric:tabular-nums; }
.day-card .foot{ display:flex; align-items:center; justify-content:space-between; gap:10px;
  margin:10px 0 2px; font-size:11.5px; color:var(--muted); }
.day-card .fee-sum b{ color:var(--ink); font-weight:600; }
/* 图例：● 买入 ○ 卖出（和格子右上角的记号同一套视觉） */
.cal-key{ display:inline-flex; align-items:center; font-size:10.5px; color:var(--muted); white-space:nowrap; }
.cal-key .kdot{ width:6px; height:6px; margin:0 3px 0 7px; border-radius:50%; background:var(--brand); }
.cal-key .kdot:first-child{ margin-left:0; }
.cal-key .kdot.sell{ background:transparent; box-shadow:inset 0 0 0 1.5px var(--brand); }
@media (max-width: 700px){
  /* 标题 + 月份 + 日周月年 一行放不下 390：按钮和月份各收一圈内边距，别让「月」被挤到下一行 */
  .day-card .ch .seg2 button{ padding:4px 9px; font-size:12px; }
  .day-card .ch .nav b{ font-size:11.5px; }
  .day-card .ch .nav :deep(.van-icon){ padding:2px; }
  /* 明细条一行在 390 下要挤下六段：字号由 clamp 跟着视口走，这里只再收一圈内边距 */
  .sel-day{ gap:0 5px; padding:8px 9px; }
  .sel-day .kv i, .sel-day .sd-pnl .k{ font-size:9px; }
  .sel-day .mark{ font-size:9px; padding:0 3px; }
}
/* 视觉定义在 style.css 的 .mode-seg（与 .seg2 同一套），这里只管外边距 */
.mode-seg{ margin:2px 0 4px; }
.frame-box{ position:relative; width:100%; margin:6px 0 0; transition:height .15s ease; }
.chart-frame{ display:block; width:100%; height:100%; border:0; background:#fff; }
.frame-mask{ position:absolute; inset:0; display:flex; align-items:center; justify-content:center;
  background:#fff; color:var(--muted); font-size:13px; }
.chart-note{ margin:8px 0 4px; font-size:11.5px; line-height:1.65; color:var(--muted); }
/* 净值断档是「数据没到」，不是走平 —— 这句要能被看见，别混进说明小字里 */
.stale-warn{ display:block; font-weight:650; color:#B45309; }
.td{ margin-left:8px; font-size:14px; }
.act{ margin:18px 16px 0; }
</style>
