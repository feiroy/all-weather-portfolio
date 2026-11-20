<template>
  <div class="page no-tab">
    <SubBar title="持有人结构" :fallback="`/a/${aid}/market`" />
    <div class="wrap">
      <van-skeleton v-if="!d" title :row="8" style="padding:16px" />
      <p v-else-if="!rows.length" class="empty-tip">{{ d.note || '还没有数据' }}</p>
      <template v-else>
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
          <div class="ct"><b>持有份额</b><span class="k num">万亿份 · {{ asof }}</span></div>
          <!-- 半年一个点，只给有意义的档位；两张图共用同一区间，免得上下窗口对不上 -->
          <RangeBar :range="range" :keys="keys" @update:range="r => range = r" />
          <MultiLine :series="shareSeries" :colors="shareColors" unit="万亿" :height="260"
                     :window="win" :reset-key="range" group="holders" />
        </div>

        <div class="card">
          <div class="ct"><b>持有人占比</b><span class="k">半年报 / 年报披露</span></div>
          <MultiLine :series="pctSeries" :colors="pctColors" unit="%" :height="220"
                     :window="win" :reset-key="range" group="holders"
                     note="内部持有单列，两项相加不足 100%" />
        </div>
      </template>
    </div>
  </div>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { get, peek, dataVer } from '../api'
import SubBar from '../components/SubBar.vue'
import MultiLine from '../components/MultiLine.vue'
import RangeBar from '../components/RangeBar.vue'
import { windowForRange } from '../utils/series'
const aid = useRoute().params.aid
const url = '/api/market/holders'
const d = ref(peek(url) || null)
const load = async (fresh = false) => { d.value = await get(url, { fresh }) }
load(); watch(dataVer, () => load(true))
const rows = computed(() => d.value?.rows || [])
const last = computed(() => rows.value[rows.value.length - 1] || {})
const prev = computed(() => rows.value[rows.value.length - 2] || {})
const asof = computed(() => (d.value?.asof || '').replace(/-/g, '/'))
const dates = computed(() => rows.value.map(r => r.d))

// 颜色：总量深蓝；机构 / 个人两张图共用一套（橙 / 紫），换图不用重新认颜色
const shareColors = ['#1E40AF', '#F59E0B', '#8B5CF6']
const pctColors = ['#F59E0B', '#8B5CF6']
const shareSeries = computed(() => ({
  总份额: { dates: dates.value, ret: rows.value.map(r => r.total) },
  机构: { dates: dates.value, ret: rows.value.map(r => r.inst) },
  个人: { dates: dates.value, ret: rows.value.map(r => r.ind) },
}))
const pctSeries = computed(() => ({
  机构: { dates: dates.value, ret: rows.value.map(r => r.inst_pct) },
  个人: { dates: dates.value, ret: rows.value.map(r => r.ind_pct) },
}))
// 默认看近 5 年（10 个报告期）：2004 年 0.47 万亿和现在 33 万亿同框，前半段会被压平
const range = ref('近5年')
const keys = ['近3年', '近5年', '全部']
const win = computed(() => windowForRange(dates.value, range.value))

const pct = (v) => v == null ? '—' : `${v.toFixed(2)}%`
const pp = (a, b) => (a == null || b == null) ? '' : `${a - b >= 0 ? '+' : ''}${(a - b).toFixed(2)}pp`
const dirOf = v => v == null || !v ? '' : (v > 0 ? 'up' : 'down')
const kpis = computed(() => {
  const L = last.value, P = prev.value
  const dp = (a, b) => (a == null || b == null) ? null : a - b
  return [
    { label: '机构持有', pct: pct(L.inst_pct), share: `${(L.inst ?? 0).toFixed(2)} 万亿份`,
      chg: pp(L.inst_pct, P.inst_pct), dir: dirOf(dp(L.inst_pct, P.inst_pct)) },
    { label: '个人持有', pct: pct(L.ind_pct), share: `${(L.ind ?? 0).toFixed(2)} 万亿份`,
      chg: pp(L.ind_pct, P.ind_pct), dir: dirOf(dp(L.ind_pct, P.ind_pct)) },
    { label: '总份额', pct: `${(L.total ?? 0).toFixed(2)} 万亿`, share: `${L.n ?? '—'} 只基金`,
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
