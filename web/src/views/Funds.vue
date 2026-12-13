<template>
  <div class="page no-tab">
    <SubBar title="基金检索" :fallback="`/a/${aid}/market`" />
    <div class="wrap">
      <!-- 视图切换：单只 / 对比，切换后下面整块替换、共用同一套卡片 -->
      <div class="mode-seg" role="group" aria-label="视图">
        <button v-for="m in modes" :key="m" type="button" :class="{ on: mode === m }" :aria-pressed="mode === m" @click="mode = m">{{ m }}</button>
      </div>

      <!-- ==================== 单只走势 ====================
           页面骨架（2026-11-08 重排，原则：一屏一个重点、能不写的字都不写）：
             ① 头卡：名称 + 大号净值 + 当日涨跌 + 一排短标签（类型/规模/风险/费率）
             ② 净值走势：区间控件 + 三层联动图 + 一行区间指标
             ③ 阶段涨幅  ④ 收益日历  ⑤ 基金档案（长文本全部收在这里）
           卡片只留标题，不写灰色副标题；口径靠控件本身和数值标签说清楚。 -->
      <template v-if="mode === '单只走势'">
        <van-search v-model="q" placeholder="搜索基金名称或 6 位代码" shape="round" class="sb" />
        <van-cell-group inset v-if="q.trim() && rows.length">
          <van-cell v-for="r in rows" :key="r.code" :title="r.name" :label="r.code" clickable @click="select(r)">
            <template #value><span class="src">{{ r.src }}</span></template>
          </van-cell>
        </van-cell-group>
        <p v-else-if="q.trim()" class="empty-tip">没找到。试试换个关键词，或直接输入 6 位代码</p>

        <template v-if="!q.trim()">
          <div class="recent" v-if="recent.length > 1">
            <span v-for="r in recent" :key="r.code" class="chip" :class="{ on: r.code === code }" :title="r.name" @click="select(r)">{{ shortName(r.name) }}</span>
            <a class="clr" @click="clearRecent">清空</a>
          </div>

          <van-loading v-if="!d && !err" style="margin:30px 0" vertical>读本地净值…</van-loading>
          <p v-else-if="err" class="empty-tip">
            {{ err }}
            <button type="button" class="fix" :disabled="busy" @click="pullFresh">
              {{ busy ? '正在拉…' : '补到最新' }}
            </button>
          </p>
          <template v-else>
            <!-- ① 头卡：净值是唯一的大字 -->
            <div class="card hero">
              <div class="hn">
                <b class="fname" :title="d.name">{{ d.name }}</b>
                <span class="code num">{{ code }}</span>
                <span v-if="d.otc != null" class="kind">{{ d.otc ? '场外' : '场内' }}</span>
              </div>
              <div class="navline">
                <b class="navv num">{{ last?.toFixed(4) }}</b>
                <span class="chg num" :class="tone(dayPct)">{{ pctS(dayPct) }}</span>
                <span class="asof num">{{ lastDate.replace(/-/g, '/') }} 单位净值</span>
              </div>
              <div class="tags" v-if="tags.length">
                <span v-for="t in tags" :key="t">{{ t }}</span>
              </div>
              <!-- 净值落后才提示：页面只读本地缓存，**不联网、也不替用户在后台拉**（2026-11-19 口径）。
                   打开过就已进检索池，下一次「更新数据」（手动或交易日每小时自动）会补上；
                   等不及就点「补到最新」只补这一只。 -->
              <p v-if="d.stale" class="warn">
                净值只到 <b class="num">{{ (d.nav_last || '').replace(/-/g, '/') }}</b>，已加入检索池，下次更新数据时会补上。
                <button type="button" class="fix" :disabled="busy" @click="pullFresh">
                  {{ busy ? '正在拉…' : '补到最新' }}
                </button>
              </p>
              <p v-else-if="d.ok === false && d.msg" class="warn">{{ d.msg }}</p>
            </div>

            <!-- ② 净值走势：页面的主体 -->
            <div class="card">
              <div class="st">净值走势</div>
              <RangeBar :range="range" :period="period" :periods="periods"
                        @update:range="setRange" @update:period="p => period = p" />
              <p v-if="visCount < 2" class="sparse">当前区间按{{ period }}只有 {{ visCount }} 期数据，看走势请切到日线或月线</p>
              <!-- panels[0] = 单位净值 + MA20/MA60；第二层 = MACD(12,26,9) 两线一柱；
                   九转还没挂（标记位已在 MultiLine 里支持 markPoint） -->
              <MultiLine :panels="fundPanels" :height="470" group="funds-single"
                         :window="win" :reset-key="resetKey" />
              <div class="kpi4">
                <div><span>{{ range }}涨跌</span><b class="num" :class="tone(stat.ret)">{{ pctS(stat.ret) }}</b></div>
                <div><span>最大回撤</span><b class="num" :class="tone(stat.mdd)">{{ stat.mdd == null ? '—' : stat.mdd.toFixed(2) + '%' }}</b></div>
                <div><span>年化</span><b class="num" :class="tone(stat.cagr)">{{ pctS(stat.cagr) }}</b></div>
                <div><span>波动率</span><b class="num">{{ stat.vol == null ? '—' : stat.vol.toFixed(2) + '%' }}</b></div>
              </div>
            </div>

            <!-- ③ 阶段涨幅：一个区间一行，涨幅与最大回撤并排。
                 不做「格里塞两行小字」——那样第二行是什么只能靠猜，字号还得压小去迁就格子宽度。
                 现在两者同字号同字重、都按涨跌着色，靠表头区分含义（2026-11-11 用户：「字体大小都不一样，
                 一个深一个浅，不明确」）。 -->
            <div class="card">
              <div class="st">阶段涨幅</div>
              <table class="stage-list">
                <thead><tr><th>区间</th><th>涨幅</th><th>最大回撤</th></tr></thead>
                <tbody>
                  <tr v-for="s in stageRows" :key="s.k">
                    <td>{{ s.k }}</td>
                    <td class="num" :class="tone(s.ret)">{{ pctS(s.ret) }}</td>
                    <td class="num" :class="tone(s.dd)">{{ pctS(s.dd) }}</td>
                  </tr>
                </tbody>
              </table>
            </div>

            <!-- ④ 收益日历：标题和控件同一行 -->
            <div class="card cal">
              <div class="ch">
                <div class="st">收益日历</div>
                <div class="nav" v-if="calMode !== '年'">
                  <van-icon name="arrow-left" @click="calStep(-1)" :class="{ dis: !canCalStep(-1) }" />
                  <b class="num">{{ calMode === '日' ? `${calY}年${calM}月` : `${calY}年` }}</b>
                  <van-icon name="arrow" @click="calStep(1)" :class="{ dis: !canCalStep(1) }" />
                </div>
                <span class="seg2"><button v-for="m in ['日','月','年']" :key="m" :class="{ on: calMode === m }" @click="calMode = m">{{ m }}</button></span>
              </div>
              <!-- 格子用 ReturnCal（全站唯一一份日历实现），这里只喂数据，不接点击 -->
              <ReturnCal :mode="calMode" :cells="calView" :fmt="calFmt" />
            </div>

            <!-- ⑤ 基金档案：长文本（经理/公司/完整费率）全部收在最后，键值两列对齐 -->
            <div class="card" v-if="profileRows.length">
              <div class="st">基金档案</div>
              <dl class="kv">
                <template v-for="r in profileRows" :key="r[0]">
                  <dt>{{ r[0] }}</dt><dd :class="{ wide: r[2] }">{{ r[1] }}</dd>
                </template>
              </dl>
            </div>
          </template>
        </template>
      </template>

      <!-- ==================== 多只对比：同一套版式语言（选基金 → 一张联动图 → 阶段涨幅表） ==================== -->
      <template v-else>
        <div class="card cmp">
          <van-search v-model="cq" placeholder="搜索并添加基金，最多 4 只" shape="round" class="sb cmp-sb" />
          <van-cell-group inset v-if="opts.length">
            <van-cell v-for="r in opts" :key="r.code" :title="r.name" :label="r.code" clickable @click="pick(r)">
              <template #value><van-icon name="plus" /></template>
            </van-cell>
          </van-cell-group>
          <div class="picked" v-if="picked.length">
            <!-- 只有 × 能删：整枚 chip 都绑 click 时，点名字也会被删掉 -->
            <span v-for="p in picked" :key="p.code" class="chip on" :title="p.name">
              <span class="cn">{{ shortName(p.name) }}</span>
              <button type="button" class="x" :aria-label="`移除 ${p.name}`" @click="drop(p.code)">×</button>
            </span>
          </div>
          <p class="cmp-empty" v-if="picked.length === 0">
            搜索基金名称或 6 位代码，点结果加入（最多 4 只）。
            <button type="button" class="cmp-add" @click="pick({ code, name: d?.name || code })">
              加入当前这只
            </button>
          </p>
          <p class="cmp-empty" v-if="picked.length === 1">再选 1 只就能同图对比</p>
          <p class="cmp-empty" v-if="missing.length">
            {{ missing.length }} 只本地还没有净值（{{ missing.join('、') }}），对比里会缺这几条。
            <button type="button" class="cmp-add" :disabled="busyCmp" @click="fillMissing">
              {{ busyCmp ? '正在拉…' : '一并补齐' }}
            </button>
          </p>
        </div>

        <template v-if="picked.length >= 2">
          <div class="card">
            <div class="st">走势对比</div>
            <RangeBar :range="cmpRange" :period="cmpPeriod" :periods="periods"
                      @update:range="setCmpRange" @update:period="p => cmpPeriod = p" />
            <MultiLine :panels="cmpPanels" :height="360" :window="cmpWin" :reset-key="cmpReset" group="funds-cmp" />
          </div>
          <div class="card">
            <!-- 涨幅和回撤分两张表，各自一套表头。塞进同一张表就得让「回撤」去占首列或者让格子装两行小字，
                 两种都被用户当场否掉（2026-11-11：「上面是名字，下面写回撤，这就不对」「字体大小都不一样」）。
                 两张表成本只是多一行表头，换来每张表内部字号、字重、配色完全一致 -->
            <div class="st">阶段涨幅</div>
            <div class="stage-tbl-wrap">
              <table class="stage-tbl">
                <thead><tr><th>基金</th><th v-for="k in cmpStageKeys" :key="k">{{ k }}</th></tr></thead>
                <tbody><tr v-for="row in cmpStageRows" :key="row.code">
                  <td><span class="nm" :title="row.name">{{ shortName(row.name) }}</span></td>
                  <td v-for="k in cmpStageKeys" :key="k" class="num" :class="tone(row.vals[k])">{{ pctS(row.vals[k]) }}</td>
                </tr></tbody>
              </table>
            </div>
            <div class="st s2">阶段回撤</div>
            <div class="stage-tbl-wrap">
              <table class="stage-tbl">
                <thead><tr><th>基金</th><th v-for="k in cmpStageKeys" :key="k">{{ k }}</th></tr></thead>
                <tbody><tr v-for="row in cmpStageRows" :key="row.code">
                  <td><span class="nm" :title="row.name">{{ shortName(row.name) }}</span></td>
                  <td v-for="k in cmpStageKeys" :key="k" class="num down">{{ pctS(row.dds[k]) }}</td>
                </tr></tbody>
              </table>
            </div>
            <p class="stage-cap">回撤 = 该区间内从段内高点的最深跌幅，与同一列的涨幅是同一段、同一锚点</p>
          </div>
        </template>
      </template>
    </div>
  </div>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showFailToast } from 'vant'
import { get, dataVer } from '../api'
import { tone } from '../fmt'
import SubBar from '../components/SubBar.vue'
import RangeBar from '../components/RangeBar.vue'
import MultiLine from '../components/MultiLine.vue'
import ReturnCal from '../components/ReturnCal.vue'
import { aggregate, sliceRange, rangeStartIndex, rangeReturn, rangeMaxDrawdown, RANGE_KEYS } from '../utils/series'
import { cumulativeReturn, drawdown, stats, calendarCells } from '../utils/fundSeries'
import { CHART, SERIES_COLORS } from '../utils/chartTheme'

const route = useRoute(), router = useRouter()
const aid = route.params.aid
const modes = ['单只走势', '多只对比'], mode = ref('单只走势')
const code = ref(route.query.code || '510300')
const d = ref(null), err = ref(''), busy = ref(false)
const q = ref(''), rows = ref([])
const recent = ref(JSON.parse(localStorage.getItem('aw-recent-funds') || '[]'))
// 只去掉括号备注，不做字符硬截；窄容器由 CSS ellipsis 处理，title 保留完整名称
const shortName = n => (n || '').replace(/[（(][^）)]*[）)]/g, '').trim() || n
const pctS = v => v == null ? '—' : (v > 0 ? '+' : '') + v.toFixed(2) + '%'

// **基金净值一律绕过内存缓存**（`fresh: true`）。
// `get()` 是 stale-while-revalidate：命中缓存时先返回上次的结果、后台再刷 —— 但后台那次
// 的返回值是被丢掉的，页面就永远停在打开那一刻。2026-12-13 排查 008163 / 000001
// 「点了更新数据还是旧数」的真凶就是它：请求确实发了（服务端日志能看到），页面没变。
const fundOf = c => get(`/api/market/fund/${c}`, { fresh: true })

// 默认只读本地净值缓存：**打开页面不联网**（2026-11-19 口径）。落差的处理只有两种 ——
// 「更新数据」（手动 / 交易日每小时自动；打开过的都在检索池里，会一起补），
// 或者在这里点「补到最新」（只补这一只）。不许在这里起轮询 / 后台补拉。
// silent：更新数据跑完后的重读 —— 不清空 d，页面不闪骨架屏，也不打乱「最近查看」顺序。
async function loadFund(c, silent = false) {
  if (!silent) d.value = null
  err.value = ''
  try {
    const x = await fundOf(c)
    d.value = x
    if (silent) return
    const rc = recent.value.filter(r => r.code !== c)
    recent.value = [{ code: c, name: x.name }, ...rc].slice(0, 12)
    localStorage.setItem('aw-recent-funds', JSON.stringify(recent.value))
  } catch (e) { err.value = e.message }
}
// 更新数据（手动按钮 / 每小时自动）跑完后 `dataVer` 会 +1：当前页必须跟着重读，
// 否则页面上永远是打开那一刻的缓存 —— 2026-12-13 用户「点了更新数据还是不会拉」，
// 其实数据早拉到了，只是这一页只有首页在 watch dataVer（Home.vue:161）。
// 单只和「多只对比」都要重读：对比那几只只在选中时拉过一次，不跟着刷新同样是旧数。
watch(dataVer, () => {
  if (code.value) loadFund(code.value, true)
  picked.value.forEach(async p => {
    try {
      navs.value = { ...navs.value, [p.code]: await fundOf(p.code) }
    } catch { /* 拉不到就保留旧的：页面本来就会把这只标成「缺」 */ }
  })
})
// 显式联网：用户自己点了才拉，拉完就地换数据，不闪空白骨架屏
async function pullFresh() {
  busy.value = true
  try {
    const x = await get(`/api/market/fund/${code.value}?fresh=1`, { fresh: true })
    d.value = x; err.value = ''
  } catch (e) { err.value = e.message } finally { busy.value = false }
}
loadFund(code.value)
function select(r) {
  q.value = ''; rows.value = []
  code.value = r.code
  router.replace({ query: { ...route.query, code: r.code } })
  loadFund(r.code)
}
function clearRecent() { recent.value = recent.value.filter(r => r.code === code.value); localStorage.setItem('aw-recent-funds', JSON.stringify(recent.value)) }
let t = null
watch(q, v => {
  clearTimeout(t)
  if (!v.trim()) { rows.value = []; return }
  t = setTimeout(async () => {
    const r = (await get(`/api/market/fund-search?q=${encodeURIComponent(v.trim())}`)).rows
    rows.value = r.length || !/^\d{6}$/.test(v.trim()) ? r : [{ code: v.trim(), name: `代码 ${v.trim()}`, src: '直接查' }]
  }, 300)
})

// 区间 / 周期：图表用**全历史**数据，区间只决定初始视窗（与基金详情 iframe 图表同逻辑）
const range = ref('近1月')
const periods = ['日线', '月线', '年线'], period = ref('日线')
const pchar = computed(() => period.value === '日线' ? '日' : period.value === '月线' ? '月' : '年')
// 点同一个区间也要复位视窗（range 没变不会触发 watch，所以要 bump）
const bump = ref(0)
const setRange = r => { range.value = r; bump.value++ }
const resetKey = computed(() => `${range.value}|${period.value}|${bump.value}`)
const seg = computed(() => d.value ? sliceRange(d.value.dates, d.value.values, range.value) : { dates: [], values: [] })
const agg = (dates, values) => aggregate(dates, values, pchar.value)
const EMPTY = { dates: [], values: [], labels: [] }
// 区间涨跌 / 回撤的锚点 = 区间起点下标：往左拖到更早历史时口径不变
const baseIdx = computed(() => d.value ? rangeStartIndex(d.value.dates, range.value) : 0)
const fullNav = computed(() => d.value ? agg(d.value.dates, d.value.values) : EMPTY)
const fullRet = computed(() => d.value ? agg(d.value.dates, cumulativeReturn(d.value.values, baseIdx.value)) : EMPTY)
const fullDd = computed(() => d.value ? agg(d.value.dates, drawdown(d.value.values, baseIdx.value)) : EMPTY)
// 可见窗口（聚合后的下标，含首尾）：右端固定到最新，左端落在区间起点那条记录上
const win = computed(() => {
  const a = fullNav.value
  if (!d.value || !a.dates.length) return null
  const anchor = d.value.dates[baseIdx.value]
  const i = a.dates.findIndex(x => x >= anchor)
  return [Math.max(0, i), a.dates.length - 1]
})
const visCount = computed(() => (win.value ? win.value[1] - win.value[0] + 1 : 0))
// 一个图四层联动：单位净值（含 MA20/MA60）/ MACD(12,26,9) / 区间涨跌 / 回撤，
// 共用 x 轴、缩放、tooltip、状态行。
// 指标由后端按**日线**算完（allweather/indicators.py，单一实现），这里只跟着主序列做同一套
// 月线/年线聚合 —— 先聚合再算会把「20 日均线」变成「20 月均线」。
const one = (x, name) => (x?.dates?.length ? { [name]: { dates: x.dates, ret: x.values } } : {})
const indSeries = (k, name, color, extra = {}) => {
  const a = d.value?.ind?.[k]
  if (!a?.length) return {}
  const g = agg(d.value.dates, a, pchar.value)
  return g.dates.length ? { [name]: { dates: g.dates, ret: g.values, color, ...extra } } : {}
}
const merge = (...os) => os.reduce((o, x) => ({ ...o, ...x }), {})
const fundPanels = computed(() => [
  { key: 'nav', label: '单位净值', unit: '', tipUnit: ' 元', decimals: 4, ratio: 0.42,
    color: CHART.line,
    series: merge(one(fullNav.value, '单位净值'),
                  indSeries('ma20', 'MA20', SERIES_COLORS[3]),
                  indSeries('ma60', 'MA60', SERIES_COLORS[4])) },
  // MACD：DIF/DEA 两条线 + 柱（正红负绿，signColor），零轴虚线由面板 zeroLine 给
  { key: 'macd', label: 'MACD 12,26,9', unit: '', decimals: 4, ratio: 0.22, zeroLine: true,
    series: merge(indSeries('dif', 'DIF', SERIES_COLORS[5]),
                  indSeries('dea', 'DEA', SERIES_COLORS[6]),
                  indSeries('hist', 'MACD', CHART.axisMuted, { kind: 'bar', signColor: true })) },
  { key: 'ret', label: '区间涨跌', unit: '%', ratio: 0.18, zeroLine: true,
    color: SERIES_COLORS[1], series: one(fullRet.value, '区间涨跌') },
  { key: 'dd', label: '回撤', unit: '%', ratio: 0.18, zeroLine: true,
    color: SERIES_COLORS[2], series: one(fullDd.value, '回撤') },
])
const stat = computed(() => stats(seg.value.values, seg.value.dates))
const last = computed(() => d.value?.values?.[d.value.values.length - 1])
const lastDate = computed(() => d.value?.dates?.[d.value.dates.length - 1] || '')
const dayPct = computed(() => {
  const v = d.value?.values
  return v?.length > 1 && v[v.length - 2] ? (v[v.length - 1] / v[v.length - 2] - 1) * 100 : null
})
// 头卡短标签：只放「选基金时一眼要看的」——类型 / 规模 / 风险 / 交易费；长句放基金档案
const feeShort = computed(() => {
  const m = d.value?.meta
  if (!m) return ''
  if (m.exchange) return '佣金 万1.5'
  return m.buy_rate == null ? '' : `申购费 ${(m.buy_rate * 100).toFixed(2)}%`
})
const tags = computed(() => {
  const m = d.value?.meta || {}
  return [m.type, m.size_text && `规模 ${m.size_text}`, m.risk && `${m.risk}风险`, feeShort.value].filter(Boolean)
})
// 基金档案：键值对，第三项 true = 占满整行（费率说明较长）
const profileRows = computed(() => {
  const m = d.value?.meta || {}
  return [
    ['类型', m.type], ['成立日期', m.inception && m.inception.replace(/-/g, '/')],
    ['基金规模', m.size_text], ['风险等级', m.risk],
    ['基金经理', m.manager], ['基金公司', m.company],
    ['交易费用', m.fee_desc, true],
  ].filter(r => r[1])
})
const stageRows = computed(() => RANGE_KEYS.map(k => {
  const dates = d.value?.dates, values = d.value?.values
  const s = values ? sliceRange(dates, values, k) : { values: [] }
  return { k, ret: rangeReturn(s.values), dd: rangeMaxDrawdown(dates, values, k) }
}))

// 收益日历
const calY = ref(+lastDate.value.slice(0, 4) || new Date().getFullYear())
const calM = ref(+lastDate.value.slice(5, 7) || new Date().getMonth() + 1)
watch(lastDate, v => { calY.value = +v.slice(0, 4); calM.value = +v.slice(5, 7) })
const calMode = ref('日')
const cal = computed(() => d.value ? calendarCells(d.value.dates, d.value.values, calMode.value, calY.value, calM.value) : { cells: [], months: [] })
function canCalStep(k) {
  if (!d.value) return false
  const ms = cal.value.months
  if (calMode.value === '日') {
    const t = new Date(calY.value, calM.value - 1 + k, 1)
    return ms.includes(`${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, '0')}`)
  }
  return ms.some(m => +m.slice(0, 4) === calY.value + k)
}
function calStep(k) {
  if (!canCalStep(k)) return
  if (calMode.value === '日') {
    const t = new Date(calY.value, calM.value - 1 + k, 1)
    calY.value = t.getFullYear(); calM.value = t.getMonth() + 1
  } else calY.value += k
}
// 喂给 ReturnCal 的格子（这一页只看不动，不接点击）
const calView = computed(() => cal.value.cells.map((c, k) => (c
  ? { key: c.date || c.label || k, d: c.d, label: c.label, v: c.p, p: c.p }
  : null)))
// 日视图有数据的日才写百分比，其余留空；月/年没有数据写「—」
const calFmt = c => (c.p == null ? (calMode.value === '日' ? '' : '—') : pctS(c.p))

// 多只对比：与单只同一套版式——一张联动图（区间涨跌 + 回撤）+ 阶段涨幅表
const picked = ref(JSON.parse(localStorage.getItem('aw-cmp') || '[]'))
const navs = ref({}), cq = ref(''), opts = ref([]), cmpRange = ref('近1月')
let t2 = null
watch(cq, v => {
  clearTimeout(t2)
  if (!v.trim()) { opts.value = []; return }
  t2 = setTimeout(async () => {
    const r = (await get(`/api/market/fund-search?q=${encodeURIComponent(v.trim())}`)).rows
    opts.value = r.length || !/^\d{6}$/.test(v.trim()) ? r : [{ code: v.trim(), name: `代码 ${v.trim()}`, src: '直接加' }]
  }, 300)
})
const missing = ref([]), busyCmp = ref(false)
watch(picked, async v => {
  localStorage.setItem('aw-cmp', JSON.stringify(v))
  const miss = []
  // 只读本地缓存（不联网）。本地没有的先记下来，页面明确告诉用户「缺哪几只」，
  // 而不是悄悄少画一条线让人以为这只基金没有历史。
  for (const p of v) if (!navs.value[p.code]) {
    try { const x = await fundOf(p.code); navs.value = { ...navs.value, [p.code]: x } }
    catch { miss.push(p.code) }
  }
  missing.value = miss
}, { immediate: true, deep: true })
// 一次性补齐缺失的那几只：每只都显式带 fresh=1，用户点了才有网络请求
async function fillMissing() {
  busyCmp.value = true
  const got = { ...navs.value }
  for (const c of missing.value) {
    try { const x = await get(`/api/market/fund/${c}?fresh=1`, { fresh: true }); got[c] = x } catch { /* 这只确实拉不到 */ }
  }
  navs.value = got
  missing.value = missing.value.filter(c => !got[c])
  busyCmp.value = false
}
async function pick(r) {
  if (picked.value.length >= 4) return showFailToast('最多对比 4 只')
  if (picked.value.some(p => p.code === r.code)) return
  picked.value = [...picked.value, { code: r.code, name: r.name }]
  opts.value = []; cq.value = ''
}
function drop(c) { picked.value = picked.value.filter(p => p.code !== c) }
const cmpPeriod = ref('日线')
const cmpChar = computed(() => cmpPeriod.value === '日线' ? '日' : cmpPeriod.value === '月线' ? '月' : '年')
const cmpBump = ref(0)
const setCmpRange = k => { cmpRange.value = k; cmpBump.value++ }
const cmpReset = computed(() => `${cmpRange.value}|${cmpPeriod.value}|${cmpBump.value}`)
// 每只基金：全历史 + 以区间起点为锚的涨跌 / 回撤；区间只决定视窗，能往左拖出更早历史
const cmpFull = computed(() => {
  const out = {}
  for (const p of picked.value) {
    const n = navs.value[p.code]
    if (!n?.dates?.length) continue
    const b = rangeStartIndex(n.dates, cmpRange.value)
    if (!n.values[b]) continue
    const ra = aggregate(n.dates, cumulativeReturn(n.values, b), cmpChar.value)
    const da = aggregate(n.dates, drawdown(n.values, b), cmpChar.value)
    // base 记的是「区间基准日」本身，窗口左端要用它
    out[shortName(p.name)] = { dates: ra.dates, ret: ra.values, dd: da.values, base: n.dates[b] }
  }
  return out
})
const cmpPanels = computed(() => {
  const ret = {}, dd = {}
  for (const [k, v] of Object.entries(cmpFull.value)) {
    ret[k] = { dates: v.dates, ret: v.ret }
    dd[k] = { dates: v.dates, ret: v.dd }
  }
  return [
    { key: 'ret', label: '区间涨跌', unit: '%', ratio: 0.62, zeroLine: true, series: ret },
    { key: 'dd', label: '回撤', unit: '%', ratio: 0.38, zeroLine: true, series: dd },
  ]
})
// 可见窗口：左端 = 各基金区间基准日里最晚的那天，保证每只都从自己的基准日开始
const cmpWin = computed(() => {
  const all = [...new Set(Object.values(cmpFull.value).flatMap(s => s.dates))].sort()
  if (!all.length) return null
  const anchors = Object.values(cmpFull.value).map(v => v.base).sort()
  const i = all.findIndex(x => x >= anchors[anchors.length - 1])
  return [Math.max(0, i), all.length - 1]
})
const cmpStageKeys = RANGE_KEYS
const cmpStageRows = computed(() => picked.value.map(p => {
  const n = navs.value[p.code]
  const vals = {}, dds = {}
  for (const k of cmpStageKeys) {
    const dates = n?.dates, values = n?.values
    const s = dates?.length ? sliceRange(dates, values, k) : { values: [] }
    vals[k] = rangeReturn(s.values)
    dds[k] = rangeMaxDrawdown(dates, values, k)
  }
  return { code: p.code, name: p.name, vals, dds }
}))
</script>
<style scoped>
/* 视图切换的视觉定义在 style.css 的 .mode-seg（与 .seg2 同一套），这里只管外边距 */
.mode-seg{ margin:12px 12px 4px; }
.sb{ background:transparent; padding:8px 12px 2px; }
.sb :deep(.van-search__content){ background:#fff; border:1px solid #D5DCE6; box-shadow:0 1px 2px rgba(15,23,42,.04); }
.sb :deep(.van-field__control){ color:var(--ink); font-size:14px; }
.sb :deep(.van-field__control::placeholder){ color:#64748B; -webkit-text-fill-color:#64748B; }
.sb :deep(.van-search__content .van-icon){ color:#64748B; }
.cmp-sb{ padding:0 0 4px; }
.src{ font-size:12px; color:var(--muted); }
/* 最近看过：一行横滑，不换行占两三行 */
.recent{ display:flex; align-items:center; gap:8px; padding:6px 12px 0; overflow-x:auto; scrollbar-width:none; }
.recent::-webkit-scrollbar{ display:none; }
.recent .chip{ flex:0 0 auto; max-width:170px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.clr{ flex:0 0 auto; color:var(--muted); font-size:12px; cursor:pointer; margin-left:auto; padding-left:4px; }

/* ① 头卡 */
.hn{ display:flex; align-items:center; gap:7px; min-width:0; }
.fname{ font-size:16px; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.hn .code{ flex:0 0 auto; font-size:11.5px; font-weight:600; line-height:18px; padding:0 7px; border-radius:6px;
  color:var(--brand); background:var(--brand-soft); letter-spacing:.3px; }
.hn .kind{ flex:0 0 auto; font-size:11.5px; font-weight:500; line-height:18px; padding:0 7px; border-radius:6px;
  color:#475569; background:#F1F3F6; }
.navline{ display:flex; align-items:baseline; gap:10px; margin-top:10px; flex-wrap:wrap; }
.navv{ font-size:30px; font-weight:700; line-height:1.1; letter-spacing:-.5px; }
.chg{ font-size:16px; font-weight:600; }
.asof{ font-size:12px; color:var(--muted); margin-left:auto; }
.tags{ display:flex; flex-wrap:wrap; gap:6px; margin-top:12px; }
.tags span{ font-size:11.5px; color:#475569; background:#F4F6F9; border-radius:6px; padding:3px 8px; line-height:1.4; }
.warn{ margin:10px 0 0; font-size:12px; color:#92400E; background:#FFFBEB; border-radius:8px; padding:6px 10px; }
/* 「补到最新」是页面里唯一的联网出口：必须是用户点得到的小按钮，不能做成看起来像链接的裸文字 */
.warn .fix{ margin-left:4px; padding:2px 9px; border:1px solid #F0C97A; border-radius:6px;
  background:var(--card); color:#92400E; font-size:12px; line-height:1.4; }
.warn .fix[disabled]{ opacity:.6; }
.empty-tip .fix{ margin-left:8px; padding:3px 10px; border:1px solid var(--line); border-radius:6px;
  background:var(--card); color:var(--brand); font-size:12px; }

/* 卡片标题：只有一个词，不带副标题 */
.st{ font-size:14px; font-weight:600; color:var(--ink); margin-bottom:10px; }

/* ② 图下一行区间指标：等分列 + 居中（CLAUDE.md「KPI 行对齐」） */
.kpi4{ display:grid; grid-template-columns:repeat(4,1fr); gap:8px; padding-top:12px; margin-top:6px; border-top:1px solid var(--line); }
.kpi4 > div{ min-width:0; text-align:center; }
.kpi4 span{ display:block; font-size:11.5px; color:var(--muted); white-space:nowrap; }
.kpi4 b{ display:block; font-size:15px; margin-top:3px; }
.sparse{ font-size:12px; color:#92400E; background:#FFFBEB; border-radius:8px; padding:7px 10px; margin:8px 0; line-height:1.6; }

/* ③ 阶段涨幅：一行一个区间、一列一个口径，两个数值列同字号同字重，只靠表头区分含义。
   行高按 8 行排下来约 220px —— 比原来的 8 列小格高，但换掉了「格里两行小字」那种要靠猜的写法 */
.stage-list{ width:100%; border-collapse:collapse; font-size:12.5px; }
.stage-list th{ padding:0 0 7px; font-size:11px; font-weight:500; color:var(--muted); }
.stage-list th:first-child, .stage-list td:first-child{ text-align:left; }
.stage-list th:nth-child(n+2), .stage-list td:nth-child(n+2){ text-align:right; }
.stage-list td{ padding:6px 0; border-bottom:1px solid var(--line); }
.stage-list tr:last-child td{ border-bottom:none; }
.stage-list td:first-child{ color:var(--muted); }
.stage-list td.num{ font-weight:600; font-variant-numeric:tabular-nums; }

/* ④ 收益日历：标题 + 月份翻页 + 日/月/年 同一行 */
.ch{ display:flex; align-items:center; gap:10px; margin-bottom:10px; }
.ch .st{ margin:0; }
.ch .seg2{ margin-left:auto; }
.nav{ display:flex; align-items:center; gap:4px; font-size:13px; margin-left:auto; }
.nav + .seg2{ margin-left:8px; }
.nav .van-icon{ cursor:pointer; padding:4px; } .nav .dis{ opacity:.25; cursor:default; }
/* ⑤ 基金档案：标签列固定宽、值左对齐，两组并排；费率占整行 */
.kv{ display:grid; grid-template-columns:64px 1fr 64px 1fr; column-gap:12px; row-gap:9px; margin:0; font-size:12.5px; line-height:1.5; }
.kv dt{ color:var(--muted); }
.kv dd{ margin:0; color:var(--ink); min-width:0; }
.kv dd.wide{ grid-column:2 / -1; }

/* 多只对比 */
.cmp-empty{ font-size:12px; color:var(--muted); margin:2px 0 0; line-height:1.7; }
.cmp-add{ margin-left:2px; padding:0; border:0; background:none; color:var(--brand); font-size:12px;
  font-weight:600; text-decoration:underline; text-underline-offset:2px; cursor:pointer; }
.picked{ display:flex; flex-wrap:wrap; gap:8px; padding:6px 0 0; }
.picked .chip{ display:inline-flex; align-items:center; gap:5px; max-width:210px; cursor:default; }
.picked .chip .cn{ min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.picked .chip .x{ flex:0 0 auto; display:inline-flex; align-items:center; justify-content:center;
  width:18px; height:18px; margin-right:-3px; padding:0; border:0; border-radius:50%;
  background:transparent; color:var(--muted); font:inherit; font-size:14px; line-height:1; cursor:pointer; }
.picked .chip .x:hover{ background:rgba(15,23,42,.08); color:var(--ink); }
.picked .chip .x:focus-visible{ outline:2px solid var(--brand); outline-offset:1px; }
.stage-tbl td:first-child .nm{ display:inline-block; max-width:150px; vertical-align:middle;
  overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.stage-tbl-wrap{ overflow-x:auto; }
.stage-tbl{ width:100%; min-width:720px; border-collapse:collapse; font-size:12px; }
.stage-tbl th, .stage-tbl td{ padding:7px 8px; border-bottom:1px solid var(--line); text-align:right; white-space:nowrap; }
.stage-tbl th:first-child, .stage-tbl td:first-child{ text-align:left; padding-left:2px; }
.stage-tbl th{ font-size:11px; color:var(--muted); font-weight:500; }
.stage-tbl td:first-child{ color:var(--ink); }
/* 第二块（阶段回撤）的小标题：只加间距，字号与第一块完全一致 */
.st.s2{ margin-top:18px; }
.stage-cap{ margin:9px 0 0; font-size:11px; color:var(--muted); line-height:1.5; }

@media (max-width:700px){
  .navv{ font-size:28px; }
  .kv{ grid-template-columns:64px 1fr; }
  .kv dd.wide{ grid-column:2; }
}
@media (max-width:400px){
  .kpi4 b{ font-size:14px; }
  .kpi4 span{ font-size:11px; }
}
</style>
