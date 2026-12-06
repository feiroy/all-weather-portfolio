<template>
  <div class="page no-tab">
    <SubBar :title="editIdx == null ? '记一笔' : '改这一笔'" :fallback="`/a/${aid}/trades`" />
    <div class="wrap narrow">
      <van-skeleton v-if="!opt" :row="6" style="padding:16px" />
      <template v-else>
        <!-- 只有买入 / 卖出：账户不经手现金，钱都在基金里 -->
        <div class="seg">
          <button :class="{ on: side === '买入', buy: true }" @click="side = '买入'">买入</button>
          <button :class="{ on: side === '卖出', sell: true }" @click="side = '卖出'">卖出</button>
        </div>
        <van-cell-group inset>
          <!-- 基金这一行自己画：名称 + 场内/场外标签 + 代码。
               标签必须紧跟名称，不能塞进 right-icon 那一侧（会被代码挤出去、还被截断） -->
          <van-field label="基金" is-link :label-width="72" @click="showFund = true">
            <template #input>
              <div class="fsel" v-if="fund">
                <span class="fname">{{ fund.name }}</span>
                <span class="tag" :class="isEtf ? 'etf' : 'otc'">{{ isEtf ? '场内' : '场外' }}</span>
                <span class="fcode num">{{ fund.code }}</span>
              </div>
              <span v-else class="fph">选一只基金</span>
            </template>
          </van-field>
          <van-field :model-value="date" label="日期" readonly is-link @click="showDate = true" :label-width="72" />

          <!-- 场内：数量 + 市价 + 手续费，金额由这三项算出来（2026-11-21 用户要求，
               照券商成交回报的四栏填，不用再纠结「金额」和「成交金额」是不是含佣金） -->
          <template v-if="isEtf">
            <van-field v-model="qty" label="数量" type="number" :label-width="72"
                       :placeholder="side === '买入' ? '100 的整数倍' : '要卖多少股'">
              <template #extra><span class="ex">股</span></template>
            </van-field>
            <van-field v-model="nav" label="市价" type="number" :placeholder="navHint" :label-width="72"
                       @update:model-value="navTouched = true">
              <template #extra><span class="ex">元/股</span></template>
            </van-field>
            <van-field v-model="fee" label="手续费" type="number" placeholder="0.00" :label-width="72"
                       @update:model-value="feeTouched = true">
              <template #extra><span class="ex">元</span></template>
            </van-field>
          </template>

          <!-- 场外：只填金额，手续费 / 净值 / 份额都自动带出 -->
          <template v-else>
            <van-field v-model="amount" :label="side === '买入' ? '金额' : '到账金额'" type="number"
                       placeholder="0.00" :label-width="72" clearable>
              <template #extra><span class="ex">元</span></template>
            </van-field>
            <!-- 场外费率由基金公司定，用户改不了，所以只读；费率跟在右边，一眼看出扣了多少个点 -->
            <van-field :model-value="feeUse > 0 || feeRate === 0 ? money(feeUse, 2) : '—'" label="手续费" readonly :label-width="72">
              <template #extra><span class="ex">{{ feeHint }}</span></template>
            </van-field>
            <van-field v-if="!navEdit" :model-value="nav" label="净值" readonly is-link :label-width="72"
                       placeholder="这天还没有净值，点这里手填" @click="navEdit = true">
              <template #extra><span class="ex">{{ navDate ? navDate.slice(5).replace('-', '/') : '自动' }}</span></template>
            </van-field>
            <van-field v-else v-model="nav" label="净值" type="number" placeholder="手工填那天的净值" :label-width="72"
                       @update:model-value="navTouched = true">
              <template #extra><span class="ex">元/份</span></template>
            </van-field>
            <!-- 净值日期不是成交日 = 那天还没公布，页面只能带出上一交易日的旧值。
                 不提示的话用户就照着记了，份额永久偏（2026-12-01 与东财对账发现的）。 -->
            <p class="navstale" v-if="navStale">
              这天净值还没出（最新 {{ navDate ? navDate.slice(5).replace('-', '/') : '上一交易日' }}），先按它记账，公布后自动按成交日净值重算份额
            </p>
          </template>
        </van-cell-group>

        <!-- 结果区只说数字，不写说明书：字段名和单位已经说清楚在填什么 -->
        <div class="preview" v-if="fund">
          <div class="kv" v-if="deal > 0 && isEtf">
            <span>成交</span>
            <b class="num">{{ money(deal, 2) }}</b>
            <i class="num" v-if="lots">{{ lots }} 手</i>
          </div>
          <div class="kv" v-if="deal > 0 && isEtf">
            <span>{{ side === '买入' ? '实际扣款' : '实际到账' }}</span>
            <b class="num">{{ money(payTotal, 2) }}</b>
          </div>
          <div class="kv" v-if="shares > 0 && !isEtf">
            <span>份额</span>
            <b class="num">≈ {{ money(shares, 2) }}</b>
          </div>
          <div class="kv" v-if="prem">
            <span>现价</span>
            <b class="num">{{ prem.price }}</b>
            <i class="num">净值 {{ prem.nav }}</i>
            <PremiumTag :q="prem" />
          </div>
          <div class="kv" v-if="side === '卖出' && held != null">
            <span>持有</span>
            <b class="num">{{ money(held, isEtf ? 0 : 2) }}</b>
            <i>{{ isEtf ? '股' : '份' }}</i>
            <a @click="sellAll" v-if="held > 0 && Number(nav) > 0">全部卖出</a>
          </div>
          <div class="warn" v-if="lotWarn">{{ lotWarn }}</div>
          <div class="warn" v-if="overSell">{{ overSell }}</div>
          <div class="warn" v-if="premWarn">{{ premWarn }}</div>
        </div>

        <div class="btn-row">
          <van-button v-if="editIdx != null" round plain type="danger" @click="remove">删除</van-button>
          <van-button round type="primary" :loading="saving" @click="save">{{ editIdx == null ? '保存这一笔' : '保存修改' }}</van-button>
        </div>
      </template>
    </div>

    <van-popup v-model:show="showFund" position="bottom" round>
      <van-picker title="选择基金" :columns="fundCols" :model-value="fund ? [fund.code] : []" @confirm="pickFund" @cancel="showFund = false">
        <!-- 选之前就要能分清场内/场外：两套表单的填法完全不同 -->
        <template #option="op">
          <div class="popt">
            <span class="pname">{{ op.text }}</span>
            <span class="tag" :class="op.unit === '股' ? 'etf' : 'otc'">{{ op.unit === '股' ? '场内' : '场外' }}</span>
            <span class="pcode num">{{ op.code }}</span>
          </div>
        </template>
      </van-picker>
    </van-popup>
    <van-popup v-model:show="showDate" position="bottom" round>
      <van-date-picker title="成交日期" v-model="dateParts" :max-date="today" :min-date="minDate"
                       @confirm="pickDate" @cancel="showDate = false" />
    </van-popup>
  </div>
</template>
<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showSuccessToast, showFailToast, showConfirmDialog } from 'vant'
import { get, post, put, del } from '../api'
import { money } from '../fmt'
import SubBar from '../components/SubBar.vue'
import PremiumTag from '../components/PremiumTag.vue'

const route = useRoute(), router = useRouter()
const aid = route.params.aid
const q = route.query
const editIdx = q.edit != null ? Number(q.edit) : null
const opt = ref(null)
const side = ref(q.side === '卖出' ? '卖出' : '买入')   // 只有买入 / 卖出，没有资金进出
const fund = ref(null)
// 场外只用 amount；场内用 qty(股) / nav(市价) / fee。两套字段互不干扰
const amount = ref(q.amount ? String(q.amount) : '')
const qty = ref(q.qty ? String(q.qty) : '')
const nav = ref(q.nav ? String(q.nav) : ''), navHint = ref('选好基金和日期后自动带出'), navTouched = ref(!!q.nav)
const fee = ref(q.fee ? String(q.fee) : '')
const feeTouched = ref(!!q.fee), feeAuto = ref(0)   // 场外手续费只做展示，保存交给后端按真实费率算
const navEdit = ref(false), navDate = ref(''), navStale = ref(false)
const isEtf = computed(() => fund.value?.unit === '股')

// 场内买入只能是 100 股的整数倍：汇总一律按「实际能成交的数量」算，
// 否则填 1250 股会算出 1250 股的成交额，而券商只会成交 1200 股
const execQty = computed(() => {
  const n = +qty.value || 0
  return isEtf.value && side.value === '买入' ? Math.floor(n / 100) * 100 : n
})
// 场内 = 数量 × 市价（成交金额）；场外 = 你填的金额
const deal = computed(() => isEtf.value ? execQty.value * (+nav.value || 0) : (+amount.value || 0))
const feeUse = computed(() => isEtf.value ? (+fee.value || 0) : feeAuto.value)
const shares = computed(() => {
  const n = +nav.value || 0
  if (n <= 0) return 0
  if (isEtf.value) return execQty.value
  return side.value === '买入' ? (deal.value - feeUse.value) / n : (deal.value + feeUse.value) / n
})
// 台账里的 amount 是「实际扣款 / 实际到账」：场内 = 成交金额 ± 手续费，场外就是金额本身。
// 这样后端 shares=(amount∓fee)/价格 正好还原成整股，不会再出现 199.8 股。
const payTotal = computed(() => {
  if (!isEtf.value) return deal.value
  return side.value === '买入' ? deal.value + feeUse.value : deal.value - feeUse.value
})
const lots = computed(() => isEtf.value ? Math.floor(execQty.value / 100) : 0)

// 选了基金、填了数字后，按该基金真实费率带出手续费；场内手改过就不动
const holdDays = ref(null)  // 这笔能卖出的份额已持有多少天（后端算），决定赎回费档位
const feeRate = ref(null)   // 申购 / 赎回费率，只用于在「手续费」右侧标出几个点
async function autoFee() {
  const code = fund.value?.code
  const amt = deal.value
  if (!code || !amt) {
    feeAuto.value = 0
    feeRate.value = null
    if (isEtf.value && !feeTouched.value) fee.value = ''
    return
  }
  if (isEtf.value && feeTouched.value) return
  // 赎回费按持有天数分档，天数由后端从台账算出来（记旧账时也准）
  const days = side.value === '卖出' && holdDays.value != null ? `&days=${holdDays.value}` : ''
  try {
    const r = await get(`/api/market/fund/${code}/fee?amount=${amt}&side=${encodeURIComponent(side.value)}${days}`)
    if (r.fee != null) {
      feeAuto.value = r.fee
      feeRate.value = isEtf.value ? null : (r.rate ?? null)
      if (isEtf.value) fee.value = String(r.fee)        // 场内佣金默认带出，可改
    }
  } catch { /* 费率取不到就先留空，保存时后端还会再算一次 */ }
}
// 卖出且查不到持有天数时，只给提示不给百分比（猜一个反而误导）
const feeHint = computed(() => {
  if (side.value === '卖出' && feeRate.value == null) return '按持有天数'
  if (feeRate.value == null) return '自动'
  return feeRate.value > 0 ? `${(feeRate.value * 100).toFixed(2)}%` : '免费'
})
watch([() => fund.value?.code, deal, side, holdDays], autoFee)

const held = ref(null)
const showFund = ref(false), showDate = ref(false)
const today = new Date(), minDate = new Date(2015, 0, 1)
const date = ref(''), dateParts = ref([])
const saving = ref(false)

async function init() {
  const o = await get(`/api/acct/${aid}/record-options`, { fresh: true })
  let funds = o.funds
  if (editIdx != null) {
    const tr = await get(`/api/acct/${aid}/trades`, { fresh: true })
    const t = tr.rows.find(r => r.i === editIdx)
    if (!t) { showFailToast('这一笔不存在了'); return router.replace(`/a/${aid}/trades`) }
    side.value = t.side
    // 基金已经从选基配置里拿掉了也能改：临时补一项
    if (t.code && !funds.find(f => f.code === t.code)) funds = [...funds, { code: t.code, name: t.name, slot: '', unit: t.unit || '份' }]
    fund.value = funds.find(f => f.code === t.code) || null
    amount.value = String(t.amount)
    if (t.code) { nav.value = String(t.nav); navTouched.value = true }
    if (t.unit === '股' || fund.value?.unit === '股') qty.value = String(Math.round(t.shares || 0))
    fee.value = t.fee ? String(t.fee) : ''
    feeTouched.value = !!t.fee
    date.value = t.date
  } else {
    fund.value = funds.find(f => f.code === q.code) || funds[0] || null
    date.value = o.asof
  }
  dateParts.value = date.value.split('-')
  opt.value = { ...o, funds }
}
init()
const fundCols = computed(() => (opt.value?.funds || []).map(f => ({ text: f.name, value: f.code, code: f.code, unit: f.unit })))
function pickFund({ selectedValues }) { fund.value = opt.value.funds.find(f => f.code === selectedValues[0]); navTouched.value = false; showFund.value = false }
function pickDate({ selectedValues }) { date.value = selectedValues.join('-'); showDate.value = false }

// 基金或日期一变就去取那天的净值（用户手改过就不覆盖）；改单笔时，持有数不算它自己
watch([fund, date], async () => {
  if (!fund.value || !date.value) return
  const skip = editIdx != null ? `&skip=${editIdx}` : ''
  const r = await get(`/api/acct/${aid}/nav/${fund.value.code}?date=${date.value}${skip}`, { fresh: true })
  held.value = r.held
  holdDays.value = r.hold_days ?? null
  navDate.value = r.nav_date || date.value
  navStale.value = !!r.nav_stale
  // 场内最近的买入：成交价应当是现价，净值只作参考（下面 prem 取到现价后会填进来）
  const usePx = fund.value.unit === '股' && side.value === '买入' && editIdx == null && isRecent()
  if (r.nav) { navHint.value = String(r.nav); if (!navTouched.value && !(usePx && prem.value?.price)) nav.value = String(r.nav) }
  else { navHint.value = '这天没有净值，手工填成交价'; if (fund.value.unit !== '股') navEdit.value = true }
})

const lotWarn = computed(() => {
  if (!isEtf.value || !(+qty.value > 0) || side.value !== '买入') return ''
  if (+qty.value % 100 === 0) return ''
  const near = Math.floor(+qty.value / 100) * 100
  return near <= 0 ? '不足一手（100 股）' : `多的 ${(+qty.value - near).toLocaleString()} 股买不到`
})
const overSell = computed(() => {
  if (side.value !== '卖出' || held.value == null || shares.value <= held.value + 1e-6) return ''
  return `只持有 ${money(held.value, isEtf.value ? 0 : 2)} ${isEtf.value ? '股' : '份'}`
})
function sellAll() {
  if (!held.value) return
  if (isEtf.value) {
    const l = Math.floor(held.value / 100) * 100
    qty.value = String(l > 0 ? l : Math.floor(held.value))
  } else {
    amount.value = (held.value * (+nav.value || 0) - feeAuto.value).toFixed(2)
  }
}

// 溢价：只有「场内 + 买入 + 最近这几天」才有意义。
//   - 卖出按现价成交，溢价高是好事，不提示；
//   - 改旧账、补记几个月前的一笔，今天这份溢价和那一笔无关，也不提示。
// 取不到就整个不显示，绝不因此拦住记账（台账是本机数据，不该依赖外网）。
const prem = ref(null)
const isRecent = () => Date.now() - new Date(`${date.value}T00:00:00`).getTime() < 7 * 864e5
watch([() => fund.value?.code, side, date], async () => {
  prem.value = null
  const f = fund.value
  if (!f || f.unit !== '股' || side.value !== '买入' || editIdx != null || !isRecent()) return
  try {
    const r = await get(`/api/market/premium?codes=${f.code}`, { fresh: true })
    prem.value = (r.rows || []).find(x => x.ok) || null
    if (prem.value?.price && !navTouched.value) nav.value = String(prem.value.price)
  } catch { /* 溢价拿不到不影响这一笔 */ }
}, { immediate: true })

// 按现价成交，所以金额里「多付给溢价」的那一份 = 金额 × p / (1 + p)，不是 × p
const premWarn = computed(() => {
  const o = prem.value, p = o?.ok ? o.premium : 0
  if (!p || (o.level !== 'high' && o.level !== 'block')) return ''
  const amt = deal.value
  const over = amt * p / (1 + p)
  return over >= 1
    ? `多付约 ¥${money(over, 0)} 溢价（回落就没了）`
    : `比净值高 ${(p * 100).toFixed(1)}%（回落就没了）`
})

const back = () => (window.history.state?.back ? router.back() : router.replace(`/a/${aid}/trades`))

async function save() {
  if (!fund.value) return showFailToast('先选基金')
  if (!(+nav.value > 0)) return showFailToast(isEtf.value ? '市价要大于 0' : '这天还没有净值，点「净值」手填')
  if (isEtf.value && !(+qty.value > 0)) return showFailToast('先填数量（股）')
  if (isEtf.value && side.value === '买入' && +qty.value % 100 !== 0) return showFailToast('数量要按整手，100 股的整数倍')
  if (!isEtf.value && !(+amount.value > 0)) return showFailToast('先填金额')
  if (overSell.value) return showFailToast(overSell.value)
  if (premWarn.value) {
    try {
      await showConfirmDialog({ title: `溢价 ${(prem.value.premium * 100).toFixed(1)}%，仍然买入？`,
                                message: premWarn.value, confirmButtonText: '仍然买入', cancelButtonText: '再想想' })
    } catch { return }
  }
  const b = { side: side.value, code: fund.value.code, slot: fund.value.slot, date: date.value,
              amount: Math.round(payTotal.value * 100) / 100, nav: +nav.value,
              // 场内佣金各家不同，照用户填的存；场外让后端按申购费率 / 持有天数算，不用前端估算值覆盖
              fee: isEtf.value ? (fee.value === '' ? null : +fee.value) : null }
  saving.value = true
  try {
    if (editIdx == null) await post(`/api/acct/${aid}/trades`, b)
    else await put(`/api/acct/${aid}/trades/${editIdx}`, b)
    showSuccessToast(editIdx == null
      ? `已记录 ${side.value} ${isEtf.value ? money(execQty.value, 0) + ' 股' : '¥' + money(+amount.value)}`
      : '已修改')
    back()
  } catch (e) {
    showFailToast({ message: e.message, duration: 3500 })
  } finally { saving.value = false }
}
async function remove() {
  try { await showConfirmDialog({ title: '删除这一笔？', message: '删了持仓和收益会按剩下的记录重算', confirmButtonColor: 'var(--danger)' }) } catch { return }
  try { await del(`/api/acct/${aid}/trades/${editIdx}`); showSuccessToast('已删除'); back() } catch (e) { showFailToast(e.message) }
}
</script>
<style scoped>
.narrow{ max-width:960px !important; }
.seg{ display:flex; gap:10px; margin:12px 16px; }
.seg button{ flex:1; height:42px; border-radius:12px; border:1px solid var(--line); background:#fff; font-size:15px; font-weight:600; color:var(--sub); cursor:pointer; }
.seg button.on.buy{ background:#FEECEC; border-color:#FBC4C4; color:var(--up); }
.seg button.on.sell{ background:#E8F7EE; border-color:#B7E6C9; color:var(--down); }
.ex{ color:var(--muted); font-size:13px; margin-left:6px; }
.navstale{ margin:6px 16px 0; font-size:12px; line-height:1.55; color:#B45309; }
/* 基金行：名称可截断，标签和代码永远完整（代码是核对 App 用的，不能被挤掉） */
.fsel{ display:flex; align-items:center; gap:6px; min-width:0; line-height:1.45; }
.fname{ font-size:14px; color:var(--ink); overflow:hidden; text-overflow:ellipsis; white-space:nowrap; min-width:0; }
.fcode{ font-size:12.5px; color:var(--muted); flex-shrink:0; }
.fph{ font-size:14px; color:var(--muted); }
/* 选基弹窗：名称可以省略，标签和代码不省 */
.popt{ display:flex; align-items:center; justify-content:center; gap:6px; padding:0 8px; }
.pname{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.pcode{ font-size:12px; color:var(--muted); flex-shrink:0; }
/* 结果区：左边标签固定宽、右边数字大一号，右端留给「全部卖出」这类动作 */
.preview{ margin:10px 18px 0; }
.kv{ display:flex; align-items:baseline; gap:8px; line-height:1.95; font-size:12.5px; color:var(--muted); }
.kv > span{ min-width:60px; }
.kv > b{ font-size:14.5px; font-weight:600; color:var(--ink); }
.kv > i{ font-style:normal; font-size:11.5px; }
.kv > a{ margin-left:auto; color:var(--brand); cursor:pointer; font-size:12.5px; }
.preview .warn{ color:#B45309; font-size:12px; }
</style>
