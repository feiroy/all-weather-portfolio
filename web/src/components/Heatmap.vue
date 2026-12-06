<template>
  <div class="aw-chart-box">
    <div ref="el" class="aw-chart" :style="{ height: h + 'px' }"></div>
    <div v-if="tip" class="row-tip" :style="{ top: tip.y + 'px' }">{{ tip.text }}</div>
    <ChartState :note="note" :range="span" />
  </div>
</template>
<script setup>
// 单期收益热力图：行 = 策略，列 = 期间，颜色 = 该期涨跌（红涨绿跌）。
// 比 3 组并排柱形好读：一眼看出哪几个月谁在挨打，不需要逐个比高度。
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import * as echarts from 'echarts/core'
import { HeatmapChart } from 'echarts/charts'
import { GridComponent, TooltipComponent, VisualMapComponent, DataZoomComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import ChartState from './ChartState.vue'
import { axisLabel, rangeText } from '../utils/chartAxis'
import { CHART, TIP_BASE, tipRows } from '../utils/chartTheme'
import { attachWheel } from '../utils/chartWheel'

echarts.use([HeatmapChart, GridComponent, TooltipComponent, VisualMapComponent, DataZoomComponent, CanvasRenderer])

const props = defineProps({
  series: Object,                       // { 策略名: { dates:[], labels:[], ret:[] } }
  rowHeight: { type: Number, default: 30 },
  // 名字 → 颜色：由父组件传图上曲线那套（colorOf），tooltip 的点才和曲线对得上。
  // 不传就退回原来的内置四色轮换（其它页面也复用这个组件，别硬依赖）。
  colors: { type: Object, default: null },
  // 当前选中的那一行：其余行变淡、行名换成该策略的颜色加粗；空串 = 都不选
  picked: { type: String, default: '' },
})
const emit = defineEmits(['pick'])
const el = ref(null)
const span = ref('')
const tip = ref(null)
let chart = null

// 文本量宽（canvas 一次性初始化，避免每帧新建）
let _mctx = null
function textWidth(text, size) {
  if (!_mctx) { try { _mctx = document.createElement('canvas').getContext('2d') } catch { return text.length * size } }
  _mctx.font = `${size}px -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif`
  return _mctx.measureText(text).width
}

const names = computed(() => Object.keys(props.series || {}))
const labels = computed(() => props.series[names.value[0]]?.labels || [])
const dates = computed(() => props.series[names.value[0]]?.dates || [])
const h = computed(() => Math.max(90, names.value.length * props.rowHeight + 52))
const note = ref('')

// 颜色：以绝对值最大值为对称端点，0 落在近白的中点，涨红跌绿（中国习惯）
const maxAbs = computed(() => {
  let m = 0
  for (const n of names.value) for (const v of props.series[n].ret || []) if (v != null) m = Math.max(m, Math.abs(v))
  return m || 1
})

// 目标格子宽度：「09/18」在 9px 下约 22px 宽，两侧各留 6px 才不会和邻格粘成一串
// （26px 时实测标签首尾相接，看起来像「09/1809/21」）。日线近1年 = 243 列，
// 硬塞进 760px 只有 3px/格，肉眼只能看到一条彩色条纹（2026-11-09 验收发现）。
// 这里沿用全站时间轴那套：给全量数据，窗口只决定初始可见列，左右拖动能看到更早的期间。
// 手机也按 34px 给：22px 时「10/28」和邻格首尾相接（实测糊成一串 10/2810/27），
// 宁可一屏少两列，靠左右拖动看更早。
const win = ref({ start: 0, end: 100 })

function winOf(plotW, n) {
  const cell = 34
  const vis = Math.max(6, Math.min(n, Math.floor(plotW / cell)))
  return { vis, start: n > vis ? +((1 - vis / n) * 100).toFixed(2) : 0, more: n > vis }
}

function build() {
  const ns = names.value
  const xs = labels.value
  const cells = []
  for (let y = 0; y < ns.length; y++) {
    const s = props.series[ns[y]]
    const m = new Map(s.dates.map((d, k) => [d, s.ret[k]]))
    for (let x = 0; x < xs.length; x++) {
      const v = m.get(dates.value[x])
      if (v == null) continue
      const dark = Math.abs(v) / maxAbs.value > 0.55
      // 选中某一行时，其余行整行压暗（格子本体 + 数字一起），一眼能追到那条曲线
      const dim = props.picked && ns[y] !== props.picked
      cells.push({
        value: [x, y, +v.toFixed(2)],
        label: { color: dark ? '#fff' : '#475569' },
        itemStyle: dim ? { opacity: 0.22 } : undefined,
      })
    }
  }
  const boxW = el.value?.clientWidth || 320
  const nameW = boxW >= 560 ? 104 : 78
  const plotW = boxW - (nameW + 10) - 30
  const { vis, start, more } = winOf(plotW, xs.length)
  // 格子窄到放不下「+1.4」时不要写字，否则文字会压到隔壁格子（手机 14 列时约 14px）
  const cellW = plotW / Math.max(1, vis)
  const labelsOff = vis > 40 || cellW < 26     // 放不下「+1.4」就不写字
  const cellsTight = cellW < 9                 // 格子只剩几像素时连描边也去掉
  // **不抽稀**：可见的每一列都标日期。放不下完整日期时退成「09/30」（年份由下方状态行给），
  // 再放不下就整行不画（此时靠 tooltip 读值）
  const plainFits = vis * 40 <= plotW
  const shortFits = vis * 24 <= plotW
  const shortLabel = v => {
    const t = axisLabel(v)
    return /^\d{4}\//.test(t) ? t.slice(5) : t      // 2026/09/30 → 09/30；「2026年10月」保持原样
  }
  const labelCfg = plainFits
    ? { color: CHART.axisText, fontSize: 9, interval: 0, formatter: axisLabel }
    : shortFits
      ? { color: CHART.axisText, fontSize: 9, interval: 0, formatter: shortLabel }
      : { show: false }
  // 行名：一个名字一行、超宽就省略号（换行会把行高撑开、还占掉格子的宽度）；
  // 完整名字靠悬停提示（见 onMounted 里的 zr mousemove）
  // 选中那行用该策略的颜色加粗，其余照旧：行名被省略号截成同一个前缀时，靠这个才能认出是谁
  // rich 文本不受 width/overflow:truncate 约束，选中行自己按名字带宽度截一下，
  // 否则「V3-B 风险平价-模拟-纳斯达克100」会横穿进格子里
  const pickCol = props.picked ? colorOf(props.picked, ns.indexOf(props.picked)) : ''
  const clipN = Math.max(4, Math.floor(nameW / 11) - 1)
  const clip = v => (String(v).length > clipN ? String(v).slice(0, clipN) + '…' : String(v))
  const wrapName = v => (pickCol && v === props.picked ? `{on|${clip(v)}}` : String(v))
  const labelY = {
    color: CHART.axisText, fontSize: 11, align: 'left', margin: nameW + 6,
    width: nameW, overflow: 'truncate', formatter: wrapName,
    rich: pickCol ? { on: { color: pickCol, fontWeight: 700 } } : undefined,
  }
  note.value = more ? `每列 ${vis} 期 · 左右拖动看更早` : ''
  win.value = { start, end: 100 }
  return {
    animation: false,
    grid: { left: nameW + 10, right: 30, top: 6, bottom: 26 },
    tooltip: {
      ...TIP_BASE,
      formatter: p => {
        const xi = p.value[0]
        // 选中某条时，tooltip 里那条加粗、名字用该策略颜色，其余淡到 45% ——
        // 一列 8 个数字全一样粗细的话，仍然看不出刚点的是哪一个（2026-12-06 用户）
        const picked = props.picked
        return tipRows(String(xs[xi] ?? ''), ns.map((n, i) => {
          const s = props.series[n]
          const m = new Map(s.dates.map((d, k) => [d, s.ret[k]]))
          const v = m.get(dates.value[xi])
          const on = !!picked && picked === n
          const fade = picked && !on
          const txt = v == null ? '—' : `${v > 0 ? '+' : ''}${(+v).toFixed(1)}%`
          const lbl = fade
            ? `<span style="opacity:.5">${dot(n, i)}${n}</span>`
            : on
              ? `<b style="color:${colorOf(n, i)}">${dot(n, i)}${n}</b>`
              : `${dot(n, i)}${n}`
          return [lbl, fade ? `<span style="opacity:.5">${txt}</span>` : (on ? `<b>${txt}</b>` : txt)]
        }))
      },
    },
    xAxis: {
      type: 'category', data: xs, splitArea: { show: false }, axisTick: { show: false },
      axisLine: { lineStyle: { color: CHART.axisLine } },
      axisLabel: labelCfg,
    },
    yAxis: {
      type: 'category', data: ns, inverse: true, axisTick: { show: false },
      axisLine: { show: false },
      // align:left 让所有行名从同一 x 起排（默认右对齐会让短名字看起来「前面多空格」）
      axisLabel: labelY,
      splitArea: { show: false },
    },
    visualMap: {
      show: false, min: -maxAbs.value, max: maxAbs.value, calculable: false,
      inRange: { color: [CHART.down, '#F7F9F8', CHART.up] },   // 跌绿 → 近白 → 涨红
    },
    // 与全站时间轴同一套：只留 inside（禁止 slider 滑块条）。
    // 水平拖动自己接管（见 onPanDown）：热力图的格子上按下时 ECharts 自带的 moveOnMouseMove
    // 实测拖不动（dataZoom 不变），和 MultiLine 双面板是同一个毛病。
    dataZoom: [{
      type: 'inside', xAxisIndex: 0, start, end: 100,
      zoomOnMouseWheel: false, moveOnMouseWheel: false, moveOnMouseMove: false,
    }],
    series: [{
      type: 'heatmap', data: cells,
      itemStyle: { borderWidth: cellsTight ? 0 : 1, borderColor: '#fff', borderRadius: cellsTight ? 0 : 3 },
      label: { show: !labelsOff, fontSize: 10, formatter: p => `${p.value[2] > 0 ? '+' : ''}${p.value[2].toFixed(1)}` },
      emphasis: { itemStyle: { borderColor: CHART.axisText, borderWidth: 1 } },
    }],
  }
}
const FALLBACK = ['#1E40AF', '#F59E0B', '#8B5CF6', '#0EA5E9']
const colorOf = (n, i) => (props.colors && props.colors[n]) || FALLBACK[i % FALLBACK.length]
const dot = (n, i) => `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:${colorOf(n, i)}"></span>`

// 可见窗口 → 状态行文本：把 dataZoom 百分比换算回真实日期（与 LineChart / iframe 同一口径）
function syncSpan() {
  if (!chart) return
  const d = dates.value
  if (!d.length) { span.value = ''; return }
  const dz = (chart.getOption().dataZoom || [])[0] || {}
  const i = Math.max(0, Math.round((dz.start ?? 0) / 100 * (d.length - 1)))
  const j = Math.min(d.length - 1, Math.round((dz.end ?? 100) / 100 * (d.length - 1)))
  span.value = rangeText(d[i], d[j])
}
// 双击复位：回到当前区间算出来的初始窗口（不是全量 —— 全量是一堵条纹墙）
function reset() { if (chart) chart.dispatchAction({ type: 'dataZoom', ...win.value }) }
const onDbl = () => reset()

// 鼠标按住左右拖动 = 平移时间轴（与所有曲线一致）。
// 必须自己算：热力图上按下时 ECharts 的 moveOnMouseMove 实测不生效（dataZoom 一点不动）；
// 并且要在捕获阶段拦住 zrender 的 mousedown，否则它会按自己的拖拽态把窗口拉回去。
let panFrom = null
const plotW = () => {
  try { return chart.getModel().getComponent('grid', 0).coordinateSystem.getRect().width } catch { return 600 }
}
const dzState = () => {
  const x = ((chart && chart.getOption()) || {}).dataZoom?.[0] || {}
  return { start: x.start ?? 0, end: x.end ?? 100 }
}
function onPanDown(e) {
  if (!chart || e.button !== 0) return
  const r = el.value.getBoundingClientRect()
  if (e.clientY - r.top < 4) return              // 顶部留给 tooltip 触发，不抢
  e.stopPropagation()
  panFrom = { x: e.clientX, dz: dzState() }
}
function onPanMove(e) {
  if (!panFrom || !chart) return
  const dx = e.clientX - panFrom.x
  dragged = Math.max(dragged, Math.abs(dx))
  if (!dx) return
  const span = panFrom.dz.end - panFrom.dz.start
  const shift = -(dx / plotW()) * 100
  const start = Math.max(0, Math.min(100 - span, panFrom.dz.start + shift))
  chart.dispatchAction({ type: 'dataZoom', start, end: start + span })
}
const onPanUp = () => { panFrom = null }
// 行名被省略号截断：用容器上的 DOM mousemove 判断指针是否落在最左那条行名带里
// （zr 的 mousemove 在真实鼠标下收不到、axisLabel.triggerEvent 也被 tooltip 吃掉，DOM 事件最稳）
function onHover(e) {
  const names = Object.keys(props.series || {})
  const r = el.value?.getBoundingClientRect()
  if (!r || !names.length) { tip.value = null; return }
  const nameWNow = r.width >= 560 ? 104 : 78
  if (e.clientX - r.left > nameWNow + 4) { tip.value = null; return }
  const gridTop = 6, gridBottom = 26
  const rowH = (r.height - gridTop - gridBottom) / names.length
  const i = Math.floor((e.clientY - r.top - gridTop) / rowH)
  tip.value = names[i] ? { text: names[i], y: Math.max(0, e.clientY - r.top - 13) } : null
}
const onLeave = () => { tip.value = null }
// 点某一行 = 选 / 取消选这条策略。和 onHover 一样走 DOM 事件：容器在捕获阶段
// stopPropagation 掉了 mousedown，zrender 那边的 click 根本收不到。
// 拖动过（>4px）就不算点击，否则平移时间轴会顺手改掉选中。
let dragged = 0
function onClick(e) {
  const wasDrag = dragged > 4
  dragged = 0                  // 每次点击都清零，别让上一次拖动把这次点击吃掉
  if (wasDrag) return
  const names = Object.keys(props.series || {})
  const r = el.value?.getBoundingClientRect()
  if (!r || !names.length) return
  const rowH = (r.height - 6 - 26) / names.length
  const i = Math.floor((e.clientY - r.top - 6) / rowH)
  if (i >= 0 && i < names.length) emit('pick', names[i])
}

let detachWheel = null
onMounted(() => {
  chart = echarts.init(el.value, null, { renderer: 'canvas' })
  chart.setOption(build(), true)
  el.value.__awChart = chart      // 与 MultiLine 一致，便于调试/自动化断言
  el.value.addEventListener('mousemove', onHover)
  el.value.addEventListener('click', onClick)
  el.value.addEventListener('click', onClick)
  el.value.addEventListener('mouseleave', onLeave)
  el.value.addEventListener('dblclick', onDbl)
  el.value.addEventListener('mousedown', onPanDown, true)   // 捕获阶段：zrender 会吃掉 canvas 上的 mousedown
  window.addEventListener('mousemove', onPanMove)
  window.addEventListener('mouseup', onPanUp)
  chart.on('dataZoom', syncSpan)
  detachWheel = attachWheel(chart, el.value)
  syncSpan()
  window.addEventListener('resize', resize)
})
function resize() { if (chart) { chart.resize(); chart.setOption(build(), true); syncSpan() } }
// 行数变了（图例里关掉几条策略、或数据刚回来）容器高度 h 就变，必须让 ECharts 按新尺寸重算 canvas。
// 只 setOption 不 resize 的话，画布还是上一轮的旧高度，会往下溢出、压在状态行上 —— 底部
// 「每列 N 期 · 左右拖动」和 x 轴日期糊成一团（2026-11-11 用户截图：关掉策略后只剩 2 行）。
// flush:'post' 不能省：pre 阶段 DOM 还挂着旧高度，chart.resize() 读到的仍是旧尺寸，等于没改。
watch(() => props.series, () => { if (chart) resize() }, { flush: 'post' })
watch(() => props.picked, () => {
  if (!chart) return
  const o = build()
  delete o.dataZoom          // 保留用户当前拖出来的窗口，只换配色与压暗
  chart.setOption(o)
})
onBeforeUnmount(() => {
  el.value?.removeEventListener('mousemove', onHover)
  el.value?.removeEventListener('click', onClick)
  el.value?.removeEventListener('click', onClick)
  el.value?.removeEventListener('mouseleave', onLeave)
  el.value?.removeEventListener('dblclick', onDbl)
  el.value?.removeEventListener('mousedown', onPanDown, true)
  window.removeEventListener('mousemove', onPanMove)
  window.removeEventListener('mouseup', onPanUp)
  detachWheel && detachWheel()
  window.removeEventListener('resize', resize)
  chart && chart.dispose()
})
</script>

<style scoped>
.aw-chart-box{ position:relative; }
.row-tip{ position:absolute; left:2px; padding:2px 7px; border-radius:6px; background:#fff; color:#0F172A;
  font-size:11.5px; white-space:nowrap; border:1px solid #E2E8F0; box-shadow:0 4px 16px rgba(15,23,42,.16);
  pointer-events:none; z-index:5; }
</style>

<style scoped>
.aw-chart-box{ position:relative; }
</style>