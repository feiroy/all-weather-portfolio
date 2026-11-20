<template>
  <div class="page no-tab">
    <SubBar title="持有人结构" :fallback="`/a/${aid}/market`" />
    <!-- 一只基金一枚 chip（用户 2026-11-21：是各个基金的，不是整体的）；「全市场」放最前做总览 -->
    <div class="chips" ref="chipsEl">
      <span class="chip" :class="{ on: !code }" @click="code = ''">全市场</span>
      <span v-for="f in funds" :key="f.code" class="chip" :class="{ on: f.code === code }"
            :title="f.name" :data-code="f.code" @click="code = f.code">{{ short(f.name) }}</span>
    </div>
    <div class="wrap">
      <p v-if="hint" class="empty-tip">{{ hint }}</p>

      <template v-else-if="cur">
        <!-- 最新一期三个数：机构、个人、总量，各带份额和较上期变化 -->
        <div class="card sum">
          <div v-for="k in kpis" :key="k.label" class="kv">
            <span>{{ k.label }}</span>
            <b class="num">{{ k.pct }}</b>
            <i class="num">{{ k.share }}</i>
            <em class="num" :class="k.dir">{{ k.chg }}</em>
          </div>
        </div>

        <div class="card">
          <div class="ct"><b>持有份额</b><span class="k num">{{ cur.shareUnit }} · {{ asof }}</span></div>
          <!-- 半年一个点，只给有意义的档位；两张图共用同一区间，免得上下窗口对不上 -->
          <RangeBar :range="range" :keys="keys" @update:range="r => range = r" />
          <MultiLine :series="shareSeries" :colors="shareColors" :unit="cur.unit" :height="260"
                     :window="win" :reset-key="`${code}-${range}`" group="holders" />
        </div>

        <div class="card">
          <div class="ct"><b>持有人占比</b><span class="k">半年报 / 年报披露</span></div>
          <MultiLine :series="pctSeries" :colors="pctColors" unit="%" :height="220"
                     :window="win" :reset-key="`${code}-${range}`" group="holders"
                     note="内部持有单列，两项相加不足 100%" />
        </div>

        <!-- 只选基金时才有：这只的机构占比 vs 全市场，一眼看出是它自己的事还是全行业都在撤 -->
        <div v-if="code && mktRows.length" class="card">
          <div class="ct"><b>机构占比 · 对比全市场</b><span class="k">全市场为虚线</span></div>
          <!-- 不挂 group：这张图的时间轴含全市场 2004 年起的点，和上面两张不同长，
               按百分比联动会跳到别的年份 -->
          <MultiLine :series="vsSeries" :colors="vsColors" :dashed="['全市场']" unit="%" :height="220"
                     :window="winVs" :reset-key="`${code}-${range}`" />
        </div>
      </template>
    </div>
  </div>
</template>
<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { get, peek, dataVer } from '../api'
import SubBar from '../components/SubBar.vue'
import MultiLine from '../components/MultiLine.vue'
import RangeBar from '../components/RangeBar.vue'
import { windowForRange } from '../utils/series'
import { SERIES_COLORS } from '../utils/chartTheme'
const aid = useRoute().params.aid
const MKT = '/api/market/holders'
const FUNDS = '/api/market/holders/funds'
const mkt = ref(peek(MKT) || null)
const fd = ref(peek(FUNDS) || null)
const load = async (fresh = false) => {
  mkt.value = await get(MKT, { fresh })
  fd.value = await get(FUNDS, { fresh })
}
load(); watch(dataVer, () => load(true))

// 只列账户里的基金（策略库里还没买的排后面会一长串）；?code= 指定的那只也留着，链接进来不会空
const funds = computed(() => {
  const all = fd.value?.funds || []
  const mine = all.filter(f => f.mine || f.code === code.value)
  return mine.length ? mine : all
})
const code = ref(String(useRoute().query.code || ''))   // 支持 ?code=513500 直接打开某只
const sel = computed(() => (code.value ? funds.value.find(f => f.code === code.value) : null))
const mktRows = computed(() => mkt.value?.rows || [])

// 两种口径走同一套模板：全市场用接口给的万亿，单只基金用亿份，只换单位文字
const cur = computed(() => {
  if (!code.value) {
    const rs = mktRows.value
    if (!rs.length) return null
    return {
      dates: rs.map(r => r.d), total: rs.map(r => r.total), inst: rs.map(r => r.inst),
      ind: rs.map(r => r.ind), ip: rs.map(r => r.inst_pct), pp: rs.map(r => r.ind_pct),
      unit: '万亿', shareUnit: '万亿份', count: rs[rs.length - 1]?.n, countUnit: '只基金',
    }
  }
  const rs = sel.value?.rows || []
  if (!rs.length) return null
  return {
    dates: rs.map(r => r.d), total: rs.map(r => r.total), inst: rs.map(r => r.inst),
    ind: rs.map(r => r.ind), ip: rs.map(r => r.inst_pct), pp: rs.map(r => r.ind_pct),
    unit: '亿', shareUnit: '亿份', count: rs.length, countUnit: '期',
  }
})
const hint = computed(() => {
  if (!mkt.value && !fd.value) return '正在读本地数据…'
  if (!cur.value) return code.value ? '这只基金还没有披露持有人结构' : (mkt.value?.note || '还没有数据，点「更新数据」拉一次')
  return ''
})
const asof = computed(() => ((cur.value?.dates || []).slice(-1)[0] || '').replace(/-/g, '/'))

// 颜色固定语义，换作用域不用重新认：总量深蓝、机构橙、个人紫（与原来的全市场页一致）
const shareColors = ['#1E40AF', '#F59E0B', '#8B5CF6']
const pctColors = ['#F59E0B', '#8B5CF6']
const vsColors = [SERIES_COLORS[1], SERIES_COLORS[4]]
const shareSeries = computed(() => ({
  总份额: { dates: cur.value.dates, ret: cur.value.total },
  机构: { dates: cur.value.dates, ret: cur.value.inst },
  个人: { dates: cur.value.dates, ret: cur.value.ind },
}))
const pctSeries = computed(() => ({
  机构: { dates: cur.value.dates, ret: cur.value.ip },
  个人: { dates: cur.value.dates, ret: cur.value.pp },
}))
const vsSeries = computed(() => ({
  [short(sel.value?.name) || '这只']: { dates: cur.value.dates, ret: cur.value.ip },
  全市场: { dates: mktRows.value.map(r => r.d), ret: mktRows.value.map(r => r.inst_pct) },
}))

const range = ref('近5年')
const keys = ['近3年', '近5年', '全部']
const win = computed(() => windowForRange(cur.value?.dates || [], range.value))
// 对比图两条线日期不一样（全市场到 2004 年），窗口必须按并集算，
// 否则下标按基金自己的点算，截出来会跑到十几年前那段（2026-11-21 截图踩到）
const vsDates = computed(() => [...new Set([
  ...(cur.value?.dates || []), ...mktRows.value.map(r => r.d),
])].sort())
const winVs = computed(() => windowForRange(vsDates.value, range.value))

// 选中的基金可能排在 chip 行外面（20 只），选中后把它滚到中间，不然看不出选的是哪只
const chipsEl = ref(null)
const scrollToOn = () => {
  const box = chipsEl.value
  const on = box && box.querySelector('.chip.on')
  if (!box || !on) return
  box.scrollLeft = Math.max(0, on.offsetLeft - box.clientWidth / 2 + on.clientWidth / 2)
}
watch([code, funds], () => nextTick(scrollToOn), { immediate: true })

const short = n => (n || '').replace(/[（(][^）)]*[）)]/g, '').replace(/ETF|LOF|联接|\(|\)/g, '').trim() || n || '—'
const pct = v => v == null ? '—' : `${v.toFixed(2)}%`
const pp = (a, b) => (a == null || b == null) ? '' : `${a - b >= 0 ? '+' : ''}${(a - b).toFixed(2)}pp`
const dirOf = v => v == null || !v ? '' : (v > 0 ? 'up' : 'down')
const kpis = computed(() => {
  const c = cur.value || { total: [], inst: [], ind: [], ip: [], pp: [] }
  const i = (a) => a[a.length - 1], p = (a) => a[a.length - 2]
  const L = { ip: i(c.ip), pp: i(c.pp), total: i(c.total), inst: i(c.inst), ind: i(c.ind) }
  const P = { ip: p(c.ip), pp: p(c.pp), total: p(c.total) }
  const sh = v => v == null ? '—' : `${v.toFixed(2)} ${cur.value.shareUnit}`
  return [
    { label: '机构持有', pct: pct(L.ip), share: sh(L.inst),
      chg: pp(L.ip, P.ip), dir: dirOf(L.ip == null || P.ip == null ? null : L.ip - P.ip) },
    { label: '个人持有', pct: pct(L.pp), share: sh(L.ind),
      chg: pp(L.pp, P.pp), dir: dirOf(L.pp == null || P.pp == null ? null : L.pp - P.pp) },
    { label: '总份额', pct: L.total == null ? '—' : `${L.total.toFixed(2)} ${cur.value.unit}`,
      share: cur.value.count ? `${cur.value.count} ${cur.value.countUnit}` : '较上期',
      chg: P.total ? `${((L.total / P.total - 1) * 100).toFixed(2)}%` : '',
      dir: dirOf(P.total ? L.total - P.total : null) },
  ]
})
</script>
<style scoped>
.ct{ display:flex; justify-content:space-between; align-items:baseline; gap:2px 10px; font-size:15px; margin-bottom:8px; }
.ct > b{ white-space:nowrap; color:var(--ink); }
.ct > .k{ font-size:12px; color:var(--muted); white-space:nowrap; }
.sum{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; padding:14px 16px; }
.sum .kv{ min-width:0; text-align:center; }
.sum span{ display:block; font-size:12px; color:var(--muted); }
.sum b{ display:block; font-size:18px; font-weight:650; color:var(--ink); margin-top:4px; }
.sum i{ display:block; font-size:11.5px; color:var(--sub); font-style:normal; margin-top:2px; }
.sum em{ display:block; font-size:11.5px; font-style:normal; margin-top:2px; color:var(--muted); }
.sum em.up{ color:var(--up); } .sum em.down{ color:var(--down); }
.card + .card{ margin-top:12px; }
</style>
