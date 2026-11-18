<template>
  <div class="page no-tab">
    <div class="wrap">
      <div class="brand"><img src="/icon.svg" alt="" /><span>全天候再平衡</span>
        <UpdateBtn class="upd" /></div>
      <div class="sec-t"><span>选择账户</span></div>
      <van-skeleton v-if="!list" :row="4" style="padding:16px" />
      <div v-else class="grid">
        <div v-for="a in list" :key="a.id" class="acard" :class="{ last: a.id === last }" @click="$router.push(`/a/${a.id}`)">
          <template v-if="a.error"><div class="row1"><b>{{ a.name || a.id }}</b></div><div class="st err">打不开：{{ a.error }}</div></template>
          <template v-else>
            <div class="row1"><b>{{ a.name }}</b><span class="tag" :class="a.kind === '模拟' ? 'sim' : 'real'">{{ a.kind }}</span>
              <span v-if="a.id === last" class="tag gray">上次用</span>
              <van-icon name="arrow" class="go" /></div>
            <div class="st">跟随 {{ a.strategy_name }} · {{ a.n_trades }} 笔</div>
            <div class="amt num">¥{{ money(a.total) }}</div>
            <div class="pnl num"><span :class="tone(a.pnl)">{{ signed(a.pnl) }}</span>
              <span :class="tone(a.pnl_pct)">{{ pct(a.pnl_pct) }}</span><small>持有收益</small></div>
          </template>
          <!-- 操作行放在错误分支外面：跟随的自定义策略被删了也要能换策略，否则这个账户就死锁了 -->
          <div class="ops" @click.stop>
            <a @click="openRename(a)">改名</a>
            <a @click="openStrategy(a)">换策略</a>
            <a class="red" :class="{ dis: list.length <= 1 }" @click="askDelete(a)">删除</a>
            <span class="enter">进入 <van-icon name="arrow" /></span>
          </div>
        </div>
        <div class="acard add" @click="openNew"><van-icon name="plus" /><span>新建账户</span><small>模拟盘试策略 / 再开一个实盘</small></div>
      </div>
      <template v-if="trash.length">
        <div class="sec-t"><span>回收站 · {{ trash.length }}</span></div>
        <van-cell-group inset>
          <van-cell v-for="t in trash" :key="t.file" :title="t.name" :label="`${t.kind} · ${(t.deleted || '').replace(/-/g, '/')} 删除`">
            <template #value>
              <a class="lk" @click="restore(t)">恢复</a><a class="lk red" @click="purge(t)">彻底删除</a>
            </template>
          </van-cell>
        </van-cell-group>
      </template>
    </div>

    <!-- 改名（和删除、回收站一样，都放在入口页） -->
    <van-dialog v-model:show="showRename" title="改名" show-cancel-button @confirm="doRename">
      <van-field v-model="renameVal" label="名称" placeholder="账户名称" maxlength="20" :label-width="56" />
    </van-dialog>

    <!-- 新建账户 -->
    <van-popup v-model:show="showNew" position="bottom" round closeable :style="{ maxHeight: '90vh' }">
      <div class="pop">
        <h4>新建账户</h4>
        <van-cell-group inset>
          <van-field v-model="f.name" label="名字" placeholder="比如 模拟-风险平价" maxlength="20" :label-width="76" />
          <van-cell title="类型"><template #value><span class="seg2"><button v-for="k in ['模拟', '实盘']" :key="k" :class="{ on: f.kind === k }" @click="f.kind = k">{{ k }}</button></span></template></van-cell>
          <van-cell title="跟随策略" :value="stgName(f.strategy)" is-link @click="showStg = true" />
          <van-cell title="选基配置" :value="f.from ? `抄「${list.find(a => a.id === f.from)?.name}」` : '项目默认'" is-link @click="showFrom = true" />
          <van-cell v-if="f.from" title="连交易记录一起复制" center>
            <template #right-icon><van-switch v-model="f.copy_trades" size="20px" /></template>
          </van-cell>
          <!-- 没有「起始资金」：账户不存钱，本金由买入/卖出自动算出来 -->
          <template v-if="!f.copy_trades || !f.from">
            <van-field :model-value="f.created" label="建立日期" readonly is-link :label-width="76" @click="showDate = true" />
          </template>
        </van-cell-group>
        <p class="tip">类型只在新建时选一次，建好以后不能改；它只是列表里的一个标签，两种账户的算法完全一样。</p>
        <p class="tip" v-if="f.from && f.copy_trades">复制后两个账户各记各的，互不影响 —— 适合「如果当时换个策略会怎样」</p>
        <div class="btn-row"><van-button round block type="primary" :loading="saving" @click="create">创建并进入</van-button></div>
      </div>
    </van-popup>
    <van-action-sheet v-model:show="showFrom" :actions="fromActs" cancel-text="取消" close-on-click-action
                      description="新账户每个位置买哪几只基金" @select="x => { f.from = x.value; if (!x.value) f.copy_trades = false }" />
    <van-popup v-model:show="showStgChange" position="bottom" round>
      <van-picker title="换策略" :columns="stgCols" @confirm="doStrategy" @cancel="showStgChange = false" />
    </van-popup>
    <van-popup v-model:show="showStg" position="bottom" round>
      <van-picker title="跟随策略" :columns="stgCols" @confirm="({ selectedValues }) => { f.strategy = selectedValues[0]; showStg = false }" @cancel="showStg = false" />
    </van-popup>
    <van-popup v-model:show="showDate" position="bottom" round>
      <van-date-picker title="建立日期" v-model="dateParts" :max-date="new Date()" :min-date="new Date(2015, 0, 1)"
                       @confirm="({ selectedValues }) => { f.created = selectedValues.join('-'); showDate = false }" @cancel="showDate = false" />
    </van-popup>
  </div>
</template>
<script setup>
defineOptions({ name: 'Accounts' })
import { computed, reactive, ref, onActivated, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { showConfirmDialog, showSuccessToast, showFailToast } from 'vant'
import { get, peek, post, patch, del, dataVer } from '../api'
import { loadStrategies } from '../strategyStore'
import { money, signed, pct, tone } from '../fmt'
import UpdateBtn from '../components/UpdateBtn.vue'
const router = useRouter(), route = useRoute()
const c0 = peek('/api/accounts')
const list = ref(c0?.accounts || null), trash = ref(c0?.trash || []), asof = ref(c0?.asof || '')
const last = ref(localStorage.getItem('aw-last') || '')
const load = async (fresh = false) => {
  const r = await get('/api/accounts', { fresh })
  list.value = r.accounts; trash.value = r.trash; asof.value = r.asof
  last.value = localStorage.getItem('aw-last') || ''
}
load(); onActivated(() => load()); watch(dataVer, () => load(true))

// 跟随策略 = 内置三策略 + 策略工厂存下来的自定义策略（自定义的 id 形如 custom:cs-xxxxxx）
const BASE_STG = [{ text: 'V3-B 保守增强', value: 'B-Con' }, { text: 'V3-B 风险平价', value: 'B-RP' }, { text: 'V3c 多元', value: 'V3c' }]
const customs = ref([])
const STG = computed(() => [...BASE_STG, ...customs.value.map(r => ({ text: `自定义 · ${r.name}`, value: `custom:${r.id}` }))])
const stgCols = computed(() => STG.value)
// 策略被删了 / 还没读到时，直接显示 key，别显示空白
const stgName = k => STG.value.find(s => s.value === k)?.text || (k?.startsWith('custom:') ? '自定义（已删除）' : k)
loadStrategies().then(r => { customs.value = r }).catch(() => {})
const today = new Date().toISOString().slice(0, 10)
const f = reactive({ name: '', kind: '模拟', strategy: 'B-Con', from: '', copy_trades: false, created: today })
const dateParts = ref(today.split('-'))
const showFrom = ref(false)
const fromActs = computed(() => [{ name: '项目默认', subname: '每个位置一只默认 ETF', value: '' }, ...(list.value || []).map(a => ({ name: `抄「${a.name}」`, subname: '同样的基金和占比', value: a.id }))])
const showNew = ref(false), showStg = ref(false), showDate = ref(false), saving = ref(false)
function openNew() { Object.assign(f, { name: '', kind: '模拟', strategy: 'B-Con', from: '', copy_trades: false, created: today }); showNew.value = true }
async function create() {
  if (!f.name.trim()) return showFailToast('起个名字')
  saving.value = true
  try {
    const r = await post('/api/accounts', { ...f, name: f.name.trim(), capital: 0 })
    showNew.value = false
    router.push(`/a/${r.id}`)
  } catch (e) { showFailToast(e.message) } finally { saving.value = false }
}
// 改名 / 删除：账户管理只在这一页，不另开「账户设置」
const showRename = ref(false), renameId = ref(''), renameVal = ref('')
function openRename(a) { renameId.value = a.id; renameVal.value = a.name; showRename.value = true }
async function doRename() {
  const nm = renameVal.value.trim()
  if (!nm) { showFailToast('名字不能为空'); showRename.value = true; return }
  try { await patch(`/api/acct/${renameId.value}`, { name: nm }); showSuccessToast('已改名'); load(true) }
  catch (e) { showFailToast(e.message) }
}
async function askDelete(a) {
  if (list.value.length <= 1) return showFailToast('最后一个账户不能删：先新建一个再来删它')
  try {
    await showConfirmDialog({ title: `删除「${a.name}」？`, message: '移到回收站，交易记录和选基配置都留着，随时可以恢复',
      confirmButtonColor: 'var(--danger)', confirmButtonText: '删除' })
  } catch { return }
  try { await del(`/api/acct/${a.id}`); showSuccessToast('已移到回收站'); load(true) } catch (e) { showFailToast(e.message) }
}
// 换策略：策略是账户属性，和改名/删除一样放在入口页；先给预览再确认
const showStgChange = ref(false), stgAcct = ref(null)
function openStrategy(a) { stgAcct.value = a; showStgChange.value = true }
async function doStrategy({ selectedValues }) {
  const to = selectedValues[0], a = stgAcct.value
  showStgChange.value = false
  if (!a) return
  if (to === a.strategy) return showFailToast(`已经在跟随「${stgName(to)}」了`)
  // 一次交易都没记过的账户：换策略不动任何持仓和成交，别再弹那个「0 笔 / 卖 ¥0 / 买 ¥0」
  // 的确认框。2026-11-16 踩过：全 0 看着像「就是确认一下」，一滑过去策略其实没换，
  // 后面按旧策略下了一整轮单，账户卡上却显示新策略，查了一晚上。空仓直接切。
  // 用 === 0 而不是 !a.n_trades：字段缺失（接口异常）时要退回到确认框那条安全路径，
  // 绝不能把「不知道有没有交易」当成空账户直接切 —— 那会跳过真正的持仓预览。
  if (a.n_trades === 0) {
    try {
      await post(`/api/acct/${a.id}/strategy`, { to })
      showSuccessToast(`已改为跟随「${stgName(to)}」`)
      load(true)
    } catch (e) { showFailToast(e.message) }
    return
  }
  let p
  try { p = await get(`/api/acct/${a.id}/switch-preview?to=${to}`, { fresh: true }) }
  catch (e) { return showFailToast(e.message) }
  const lines = [`换过去这一轮要下 ${p.n} 笔（现在是 ${p.n_now} 笔）`,
                 `卖出 ¥${money(p.sell, 0)} · 买入 ¥${money(p.buy, 0)}`]
  if (p.liq.length) lines.push(`清仓：${p.liq.map(x => `${x.name} ¥${money(x.amount, 0)}`).join('、')}`)
  if (p.zero.length) lines.push(`目标为 0 的位置：${p.zero.join('、')}`)
  if (p.added?.length) lines.push(`会新建 ${p.added.length} 个位置：${p.added.join('、')}`)
  if (p.opened?.length) lines.push(`新策略要用，会打开：${p.opened.join('、')}`)
  if (p.closed?.length) lines.push(`新策略不用，会关闭：${p.closed.join('、')}`)
  if (p.unplaced.length) lines.push(`新策略有、还没配位置的资产：${p.unplaced.map(x => `${x.name} ${x.w}%`).join('、')}`)
  // 自定义策略特有的口径差异，先说清楚再让人点确认
  const dg = p.diag || {}
  if (dg.cash_dropped) lines.push('这条策略设了留现金，实盘不留现金：按比例摊回满仓')
  if (dg.buckets_fallback) lines.push('分桶没覆盖全部基金，风险平价按单桶算')
  if (dg.safe_missing) lines.push('避风港不在持仓里，趋势过滤不会生效')
  if (dg.asof) lines.push(`按 ${dg.asof} 收盘后的净值算的权重`)
  try {
    await showConfirmDialog({ title: `「${a.name}」改为跟随「${p.to_name}」？`,
      message: lines.join('\n'), messageAlign: 'left', confirmButtonText: '确认更换' })
  } catch { return }
  try { await post(`/api/acct/${a.id}/strategy`, { to }); showSuccessToast('已更换'); load(true) }
  catch (e) { showFailToast(e.message) }
}
// 回测页点「用它实盘」跳过来：/ ?use=<策略key>&acct=<账户id>，直接走同一个预览确认
let usedOnce = false
watch(list, v => {
  const sid = String(route.query.use || ''), a = (v || []).find(x => x.id === route.query.acct)
  if (usedOnce || !sid || !a) return
  usedOnce = true
  router.replace({ path: '/', query: {} })   // 清掉参数，刷新不会又弹一次
  stgAcct.value = a
  doStrategy({ selectedValues: [sid] })
}, { immediate: true })
async function restore(t) {
  try { await post(`/api/trash/${t.file}/restore`, {}); showSuccessToast('已恢复'); load(true) } catch (e) { showFailToast(e.message) }
}
async function purge(t) {
  try { await showConfirmDialog({ title: `彻底删除「${t.name}」？`, message: '删了就找不回来了（git 历史里还有）', confirmButtonColor: 'var(--danger)', confirmButtonText: '彻底删除' }) } catch { return }
  try { await del(`/api/trash/${t.file}`); load(true) } catch (e) { showFailToast(e.message) }
}
</script>
<style scoped>
.brand{ display:flex; align-items:center; gap:10px; padding:calc(18px + env(safe-area-inset-top)) 18px 4px; font-size:20px; font-weight:700; }
.brand img{ width:34px; height:34px; }
.upd{ margin-left:auto; font-weight:400; }
.grid{ display:grid; gap:12px; padding:0 12px; grid-template-columns:repeat(auto-fill,minmax(300px,1fr)); }
.acard{ background:#fff; border-radius:16px; padding:16px; cursor:pointer; border:1.5px solid transparent; }
.acard.last{ border-color:#C7D2FE; }
.acard:active{ transform:scale(.99); }
.row1{ display:flex; align-items:center; gap:8px; font-size:16px; }
.row1 .go{ margin-left:auto; color:var(--muted); }
.st{ font-size:12.5px; color:var(--muted); margin-top:4px; } .st.err{ color:var(--up); }
.amt{ font-size:26px; font-weight:700; margin-top:12px; letter-spacing:-.5px; }
.pnl{ display:flex; gap:10px; align-items:baseline; font-size:14px; font-weight:600; margin-top:2px; }
.pnl small{ color:var(--muted); font-weight:400; font-size:12px; }
.add{ display:flex; flex-direction:column; align-items:center; justify-content:center; gap:4px; border:1.5px dashed #D1D5DB; background:transparent; color:var(--sub); min-height:120px; }
.add .van-icon{ font-size:24px; color:var(--brand); } .add span{ font-size:15px; font-weight:600; } .add small{ font-size:12px; color:var(--muted); }
.lk{ color:var(--brand); margin-left:14px; font-size:13px; cursor:pointer; } .lk.red{ color:var(--up); }
.ops{ display:flex; align-items:center; gap:12px; flex-wrap:wrap; margin-top:12px; padding-top:10px; border-top:1px solid var(--line); font-size:13px; }
.ops a{ color:var(--sub); cursor:pointer; } .ops a.red{ color:var(--up); } .ops a.dis{ opacity:.35; }
.ops .enter{ margin-left:auto; color:var(--brand); display:flex; align-items:center; gap:3px; }
.pop{ padding:18px 0 24px; max-width:560px; margin:0 auto; }
.pop h4{ margin:0 18px 12px; font-size:17px; }
.pop .seg2{ flex-wrap:wrap; justify-content:flex-end; }
.ex{ color:var(--muted); font-size:13px; margin-left:6px; }
.tip{ font-size:12px; color:var(--muted); margin:10px 18px 0; }
</style>
