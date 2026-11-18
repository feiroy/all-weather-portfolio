<template>
  <div class="page">
    <div class="wrap">
      <div class="ptitle"><b>交易记录</b>
        <div class="acts">
          <van-button size="small" round plain icon="down" @click="showExport = true">导出报告</van-button>
          <van-button size="small" round type="primary" icon="plus" :to="`/a/${aid}/record`">记一笔</van-button>
        </div></div>
      <van-skeleton v-if="!d" :row="8" style="padding:16px" />
      <template v-else>
        <div class="sum">
          <div><span>买入</span><b class="num up">¥{{ money(tot.buy, 0) }}</b><small>{{ tot.nb }} 笔</small></div>
          <div><span>卖出</span><b class="num down">¥{{ money(tot.sell, 0) }}</b><small>{{ tot.ns }} 笔</small></div>
          <div><span>净投入</span><b class="num">¥{{ money(tot.net, 0) }}</b><small>还在基金里</small></div>
        </div>
        <p class="follow">跟随「{{ d.account.strategy_name }}」<template v-if="oldTrades"> · 其中 {{ oldTrades }} 笔是换策略前记的</template></p>
        <div class="card exec" v-if="plan.length">
          <div class="ch"><b>本轮执行进度</b><span class="num">{{ matched }} / {{ plan.length }} 笔</span></div>
          <div class="bar"><i :style="{ width: (plan.length ? matched / plan.length * 100 : 0) + '%' }"></i></div>
          <p>按「基金 + 买卖方向」把最近 7 天的实际记录和当前调仓清单对照；金额以支付宝实际成交为准</p>
        </div>
        <div class="filt">
          <span class="chip" :class="{ on: !code }" @click="code = ''">全部</span>
          <button class="fsel" :class="{ on: !!code }" @click="showFund = true">
            <span class="fs-txt">{{ fundLabel }}</span><van-icon name="arrow-down" />
          </button>
          <span class="fcount num">{{ rows.length }} 笔</span>
        </div>
        <van-action-sheet v-model:show="showFund" :actions="fundActs" cancel-text="取消"
                          description="只看某一只基金的成交" close-on-click-action @select="pickFund" />
        <template v-for="g in groups" :key="g.date">
          <div class="sec-t"><span class="num">{{ g.date.replace(/-/g, '/') }} {{ wk(g.date) }}</span>
            <span class="num">{{ g.rows.length }} 笔</span></div>
          <van-cell-group inset>
            <van-swipe-cell v-for="t in g.rows" :key="t.i">
              <van-cell is-link @click="edit(t)" class="trow">
                <template #title>
                  <div class="t1"><span class="tag" :class="cls(t.side)">{{ t.side }}</span>
                    <span v-if="t.close" class="tag liq">清仓</span>
                    <span class="tn">{{ t.name }}</span></div>
                  <div class="t2 num" v-if="t.code">{{ t.code }} · {{ qty(t.shares, t.unit) }} {{ t.unit }} × {{ money(t.nav, 4) }}<template v-if="t.fee"> · 费 {{ money(t.fee) }}</template><template v-if="t.strategy && t.strategy !== d.account.strategy"> · 当时跟「{{ short(t.strategy_name) }}」</template></div>
                </template>
                <template #value><b class="num ta" :class="{ 买入: 'up', 卖出: 'down' }[t.side] || ''">¥{{ money(t.amount) }}</b></template>
              </van-cell>
              <template #right><van-button square type="danger" text="删除" class="del" @click="remove(t)" /></template>
            </van-swipe-cell>
          </van-cell-group>
        </template>
        <van-empty v-if="!groups.length" image-size="80" description="还没有记录，点右上角「记一笔」" />
        <p class="empty-tip" v-else>左滑一笔可删除，点开可修改</p>
      </template>
    </div>
    <van-action-sheet v-model:show="showExport" :actions="exportActs" cancel-text="取消"
                      description="导出当前账户的汇总、持仓、流水和每日收益" close-on-click-action @select="doExport" />
    <TabBar :aid="aid" active="trades" />
  </div>
</template>
<script setup>
defineOptions({ name: 'Trades' })
import { computed, ref, onActivated, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showConfirmDialog, showSuccessToast, showFailToast } from 'vant'
import { get, peek, del, dataVer } from '../api'
import { money, qty } from '../fmt'
import TabBar from '../components/TabBar.vue'

const route = useRoute(), router = useRouter()
const aid = route.params.aid
const url = `/api/acct/${aid}/trades`
const d = ref(peek(url) || null)
const plan = ref([])
get(`/api/acct/${aid}/calc`).then(x => { plan.value = x.orders || [] }).catch(() => {})
const weekAgo = new Date(Date.now() - 7 * 864e5).toISOString().slice(0, 10)
const matched = computed(() => {
  const rows = (d.value?.rows || []).filter(t => t.date >= weekAgo)
  return plan.value.filter(o => rows.some(t => t.code === o.code && t.side === o.side)).length
})
const showExport = ref(false)
const exportActs = [{ name: 'Markdown 报告' }, { name: 'Excel 报告' }]
function doExport(x) { window.location.href = `/api/acct/${aid}/export?fmt=${x.name.includes('Excel') ? 'xlsx' : 'md'}` }
const code = ref('')
const load = async (fresh = false) => { d.value = await get(url, { fresh }) }
load(); onActivated(() => load()); watch(dataVer, () => load(true))

const rows = computed(() => (d.value?.rows || []).filter(t => !code.value || t.code === code.value))
// 15 只基金不再各占一个按钮，收进一个下拉；「全部」是高频项保留
const showFund = ref(false)
const fundLabel = computed(() => {
  if (!code.value) return '按基金筛选'
  const c = (d.value?.codes || []).find(x => x.code === code.value)
  return c ? short(c.name) : '按基金筛选'
})
const fundActs = computed(() => [{ name: '全部基金', value: '' },
  ...(d.value?.codes || []).map(c => ({ name: c.name, value: c.code }))])
function pickFund(x) { code.value = x.value }
const groups = computed(() => {
  const m = new Map()
  for (const t of rows.value) { if (!m.has(t.date)) m.set(t.date, []); m.get(t.date).push(t) }
  return [...m].map(([date, rows]) => ({ date, rows }))
})
const tot = computed(() => {
  const r = rows.value, s = side => r.filter(t => t.side === side)
  const buy = s('买入').reduce((a, t) => a + t.amount, 0)
  const sell = s('卖出').reduce((a, t) => a + t.amount, 0)
  // 账户不留现金：净投入 = 买入 − 卖出 = 现在还押在基金里的本金
  return { buy, nb: s('买入').length, sell, ns: s('卖出').length, net: buy - sell }
})
const cls = s => (s === '买入' ? 'buy' : s === '卖出' ? 'sell' : 'gray')
// 换过策略以后，哪些笔是按旧策略下的单（2026-11-16 那次只能靠份额反推，现在每笔都有快照）
const oldTrades = computed(() => rows.value.filter(t => t.strategy && t.strategy !== d.value?.account?.strategy).length)
// 金额只显示绝对值：方向由「买入 / 卖出」标签 + 涨红跌绿表达，不再叠 +/- 号
const short = n => (n.length > 9 ? n.slice(0, 9) + '…' : n)
const wk = s => '周' + '日一二三四五六'[new Date(s).getDay()]
const edit = t => router.push({ path: `/a/${aid}/record`, query: { edit: t.i } })
async function remove(t) {
  try {
    await showConfirmDialog({ title: '删除这一笔？', message: `${t.date} ${t.side} ${t.name || ''} ¥${money(t.amount)}\n删了持仓和收益会按剩下的记录重算`, confirmButtonColor: 'var(--danger)' })
  } catch { return }
  try { await del(`${url}/${t.i}`); showSuccessToast('已删除'); load(true) } catch (e) { showFailToast(e.message) }
}
</script>
<style scoped>
.acts{ margin-left:auto; display:flex; gap:8px; }
.exec{ padding:12px 14px; }
.exec .ch{ display:flex; justify-content:space-between; font-size:14px; } .exec .ch span{ color:var(--brand); }
.exec .bar{ height:6px; border-radius:3px; background:#F1F2F4; margin:10px 0 6px; overflow:hidden; }
.exec .bar i{ display:block; height:100%; background:var(--brand); border-radius:3px; }
.exec p{ font-size:11.5px; color:var(--muted); line-height:1.6; margin:0; }
.ptitle b{ font-size:24px; font-weight:700; color:var(--ink); letter-spacing:-.3px; line-height:1.25; }
.ptitle{ display:flex; align-items:center; gap:8px; padding:calc(26px + env(safe-area-inset-top)) 16px 14px; font-size:20px; }
.add{ margin-left:auto; }
/* 三格汇总：等分列 + 每格居中（与首页资产卡同一套，见 CLAUDE.md「KPI 行对齐」） */
.sum{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin:12px 12px 0; background:#fff; border-radius:14px; padding:12px 14px; }
.sum > div{ min-width:0; text-align:center; }
.sum span{ display:block; font-size:12px; color:var(--muted); } .sum b{ display:block; font-size:16px; margin-top:4px; }
.sum small{ font-size:11px; color:var(--muted); }
.follow{ margin:8px 14px 0; padding:0 2px; font-size:12px; color:var(--muted); }
.filt{ margin-top:12px; padding:0 12px; display:flex; align-items:center; gap:8px; flex-wrap:wrap; }
.fsel{ display:inline-flex; align-items:center; gap:5px; max-width:180px; padding:5px 10px;
  border:1px solid var(--line); border-radius:16px; background:#fff; color:var(--sub); font-size:12.5px; }
.fsel.on{ color:var(--brand); border-color:var(--brand); background:var(--brand-soft); }
.fs-txt{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.fcount{ margin-left:auto; font-size:12px; color:var(--muted); }
.t1{ display:flex; align-items:center; gap:6px; }
.tn{ font-size:14.5px; font-weight:500; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.t2{ font-size:12px; color:var(--muted); margin-top:3px; }
.trow :deep(.van-cell__title){ flex:1.8; min-width:0; }
.ta{ font-size:15px; } .ta.gray{ color:var(--ink); }
.tag.liq{ color:#fff; background:var(--safe); }
.del{ height:100%; }
@media (min-width:900px){ .ptitle{ padding-top:16px; } }
</style>
