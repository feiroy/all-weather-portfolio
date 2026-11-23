<template>
  <div class="page no-tab">
    <SubBar title="政策与信用" :fallback="`/a/${aid}/market`" />
    <div class="wrap">
      <p v-if="!d" class="empty-tip">加载中…</p>
      <p v-else-if="d.empty" class="empty-tip">
        还没有宏观数据，点右上角或研究首页的「更新数据」抓一次（四个源都是公开月度数据）
      </p>

      <template v-else>
        <!-- 当前落在哪一格：这是全页唯一的主结论 -->
        <div class="card">
          <div class="ct"><b>当前状态</b><span class="k num">{{ quadTxt }}</span></div>
          <div class="now">
            <b>{{ d.now?.label || '—' }}</b>
            <span v-if="d.now" class="num line">
              同状态 {{ d.now.n }} 个月 · 未来 12 个月中位
              <em :class="cls(d.now.fwd12)">{{ pctTxt(d.now.fwd12) }}</em>
              · 胜率 {{ d.now.win }}%
            </span>
          </div>
          <p v-if="d.now" class="tip">
            判定用历史中位切分：实际利率 {{ num(d.now.real, 2) }}%（中位 {{ num(d.now.r_med, 2) }}%）
            低于中位算宽货币；社融存量同比 {{ num(d.now.shrzgm, 2) }}%（中位 {{ num(d.now.c_med, 2) }}%）
            高于中位算宽信用。社融是信用侧判据、公布比 M1/M2 慢半年，<b>上面这一格以社融最新月为准</b>；
            M1/M2 与 CPI 已更新到 {{ asofTxt }}。
          </p>
        </div>

        <!-- 四格：同样两个维度，历史各走了多久、之后一年怎么样 -->
        <div class="card">
          <div class="ct"><b>四种组合</b><span class="k">之后 12 个月 · 沪深300</span></div>
          <div class="qhead">
            <span>组合</span><span class="num">中位</span><span class="num">胜率</span><span class="num">月数</span>
          </div>
          <div v-for="q in d.quads" :key="q.label" class="qrow" :class="{ on: q.now }">
            <span class="ql">{{ q.label }}<i v-if="q.now">当前</i></span>
            <span class="num" :class="cls(q.fwd12)">{{ pctTxt(q.fwd12) }}</span>
            <span class="num">{{ q.win == null ? '—' : q.win + '%' }}</span>
            <span class="num dim">{{ q.n }}</span>
          </div>
          <p class="tip">
            「宽货币 + 紧信用」是最容易误判的一格：钱放出来了但没人借，只看降准降息就进场会踩在这里。
          </p>
        </div>

        <!-- 五个刻度，各带历史分位 -->
        <div class="card">
          <div class="ct"><b>五个刻度</b><span class="k">右侧为历史分位</span></div>
          <div v-for="m in d.metrics" :key="m.k" class="mrow">
            <span class="mk">{{ m.k }}</span>
            <b class="num mv">{{ num(m.v, 2) }}<i>{{ m.u }}</i></b>
            <span class="bar"><i :style="{ width: barW(m.pct) }"></i></span>
            <span class="num pc">{{ m.pct == null ? '—' : m.pct + '%' }}</span>
          </div>
          <p class="tip">
            分位是当前值在自身历史中的位置，不是「越高越好」：M1−M2 与未来收益是反向关系。
            社融看变化（信用脉冲）而不是水平。
          </p>
        </div>

        <!-- 水平与变化放一张图：上面是脉冲，下面是同比 -->
        <div class="card">
          <div class="ct"><b>信用脉冲</b><span class="k">社融存量同比的 12 个月变化 · 下方为水平</span></div>
          <MultiLine :series="impSeries" :second="lvlSeries" unit="pp" second-unit="%"
                     second-label="社融存量同比" :second-ratio="0.34" :height="270" />
        </div>

        <p class="foot">
          样本 {{ d.sample.from }}～{{ d.sample.to }}，共 {{ d.sample.n }} 个月。
          未来 12 个月收益逐月滚动，相邻观测重叠 11 个月，有效独立样本只有行数 ÷ 12，
          所以胜率与中位的置信度有限。这页只描述状态，不产生买卖信号，目标权重仍由回测引擎算。
        </p>
      </template>
    </div>
  </div>
</template>
<script setup>
defineOptions({ name: 'Policy' })
import { computed, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { get, peek, dataVer } from '../api'
import SubBar from '../components/SubBar.vue'
import MultiLine from '../components/MultiLine.vue'
const aid = useRoute().params.aid
const API = '/api/market/macro_policy'
const d = ref(peek(API) || null)
const load = async (fresh = false) => { d.value = await get(API, { fresh }) }
load(); watch(dataVer, () => load(true))

// 月期间一律写「2026年4月」，与全站 `_period_label` 一致
const mLabel = iso => {
  if (!iso) return ''
  const [y, m] = iso.split('-')
  return `${y}年${+m}月`
}
const asofTxt = computed(() => (d.value?.asof ? mLabel(d.value.asof) : '—'))
// 象限用的是「实际利率 × 社融同比」，而社融公布最慢 —— 标题必须标判据所在的月份，
// 不能拿 M1/M2 的月份冒充，否则会让人以为这是本月状态
const quadTxt = computed(() => (d.value?.now?.d ? `截至 ${mLabel(d.value.now.d)}` : '—'))
const num = (v, n = 2) => (v == null ? '—' : (+v).toFixed(n))
const pctTxt = v => (v == null ? '—' : `${v > 0 ? '+' : ''}${(+v).toFixed(1)}%`)
const cls = v => (v == null ? '' : v > 0 ? 'up' : v < 0 ? 'down' : '')
const barW = p => (p == null ? '0%' : Math.max(2, Math.min(100, p)) + '%')

const rows = computed(() => d.value?.rows || [])
const seriesOf = (key) => {
  const rs = rows.value.filter(r => r[key] != null)
  return { dates: rs.map(r => r.d), ret: rs.map(r => r[key]) }
}
const impSeries = computed(() => ({ 信用脉冲: seriesOf('imp') }))
const lvlSeries = computed(() => ({ 社融存量同比: seriesOf('shrzgm') }))
</script>
<style scoped>
/* 卡片间距用全局 .card 的 margin:12px 12px 0，这里不要覆盖它（会丢左右边距） */
/* 卡片标题行照搬 Holders.vue：全局 style.css 只定义 .card，.ct 各页自己写 */
.ct{ display:flex; justify-content:space-between; align-items:baseline; gap:2px 10px;
  font-size:15px; margin-bottom:8px; }
.ct > b{ white-space:nowrap; color:var(--ink); }
.ct > .k{ font-size:12px; color:var(--muted); white-space:nowrap; }
.now{ display:flex; align-items:baseline; flex-wrap:wrap; gap:8px; margin:2px 0 8px; }
.now b{ font-size:20px; font-weight:700; color:var(--ink); letter-spacing:-.2px; }
.now .line{ font-size:12px; color:var(--sub); }
.now em{ font-style:normal; font-weight:600; }
.tip{ margin:6px 0 0; font-size:12px; line-height:1.5; color:var(--muted); }
.up{ color:var(--up); }
.down{ color:var(--down); }
.qhead,.qrow{ display:grid; grid-template-columns:1fr 68px 48px 44px; align-items:center; gap:6px;
  font-size:13px; padding:7px 0; border-top:1px solid var(--line); }
.qhead{ border-top:0; padding-top:0; font-size:11px; color:var(--muted); }
.qhead span:not(:first-child),.qrow span:not(:first-child){ text-align:right; }
.qrow.on{ background:#FEF6F6; }
.ql{ display:flex; align-items:center; gap:6px; min-width:0; color:var(--ink); }
.ql i{ font-style:normal; font-size:10px; color:#fff; background:var(--brand); border-radius:4px; padding:1px 5px; }
.dim{ color:var(--muted); }
.mrow{ display:grid; grid-template-columns:96px 66px 1fr 40px; align-items:center; gap:8px;
  padding:7px 0; border-top:1px solid var(--line); font-size:13px; }
.mrow:first-of-type{ border-top:0; }
.mk{ color:var(--sub); white-space:nowrap; }
.mv{ font-size:14px; color:var(--ink); }
.mv i{ font-style:normal; font-size:11px; color:var(--muted); margin-left:1px; }
.bar{ height:6px; border-radius:3px; background:var(--line); overflow:hidden; }
.bar i{ display:block; height:100%; border-radius:3px; background:var(--brand); opacity:.55; }
.pc{ font-size:12px; color:var(--muted); text-align:right; }
.foot{ font-size:12px; line-height:1.6; color:var(--muted); padding:0 4px 20px; }
@media (max-width:420px){
  .mrow{ grid-template-columns:88px 62px 1fr 36px; }
  .qhead,.qrow{ grid-template-columns:1fr 60px 44px 38px; }
}
</style>
