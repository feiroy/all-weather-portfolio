<template>
  <div class="upd">
    <span class="asof num" v-if="asof && !compact" :title="hint">{{ asof.slice(5).replace('-', '/') }} 行情</span>
    <button class="btn" :class="{ spin: running, labeled: label }" @click="start"
            :disabled="running" :title="title">
      <van-icon name="replay" /><span v-if="label" class="lbl">{{ running ? '更新中' : '更新数据' }}</span>
    </button>
    <span v-if="errors.length && !running" class="err" @click="show = true">{{ errors.length }} 项失败</span>
    <van-popup v-model:show="show" position="bottom" round closeable :style="{ maxHeight: '70vh' }">
      <div class="pop">
        <h4>这几项没拉到</h4>
        <p class="sub">其他数据已更新；失败的沿用上次的数据，过一会儿再点一次更新通常就好</p>
        <div v-for="(e, i) in errors" :key="i" class="eline">{{ e }}</div>
        <!-- 检索池（基金检索里查过的那些）：每趟更新都会拉，但缺了不判失败（清盘基金不该天天红），
             所以单独一行说清楚，不然用户不知道「查过的那只更没更」 -->
        <p v-if="watch" class="sub eline">{{ watch }}</p>
        <p class="sub hint">{{ hint }}<br />{{ autoTxt }}</p>
      </div>
    </van-popup>
  </div>
</template>
<script setup>
// 更新数据：后台拉，图标转圈；完了停转、页面数据自动刷新；失败的折成一个小红字，点开看明细
import { computed, onMounted, onBeforeUnmount, ref } from 'vue'
import { showSuccessToast } from 'vant'
import { get, post, dropAll, dataVer } from '../api'
defineProps({ compact: Boolean, label: Boolean })
const asof = ref(''), running = ref(false), errors = ref([]), show = ref(false)
// 净值公布时间由后端算（`expected_nav_date`：交易日 21:00 后算当天），前端只显示，
// 不再本地写一份「几点算今天」的规则 —— 两份规则迟早对不上。
const navExpected = ref(''), navHint = ref(''), auto = ref({}), watch = ref('')
const hint = computed(() => navHint.value || '交易日 21:00 后陆续公布当日净值，QDII 晚一天')
// 自动更新（后端守护线程，整点跑）：这里只把状态说清楚，不做任何判断
const autoTxt = computed(() => {
  const a = auto.value
  if (!a.at_time || a.at_time === 'off') return '自动更新已关闭'
  const state = { ok: '净值已齐', incomplete: '净值未齐', failed: '有失败项', running: '进行中' }[a.state] || ''
  const last = a.at ? `上次 ${a.at.slice(5)}${state ? '（' + state + '）' : ''}` : '还没跑过'
  // 没拉齐就留到下一个整点接着拉，这句得说出来，不然「上次」看着像成功了
  const gap = a.gap_n ? `；还缺 ${a.gap_n} 只，下个整点再拉` : ''
  const when = a.at_time === '每小时' ? '交易日每小时' : `每交易日 ${a.at_time}`
  return `${when}自动更新 · ${last}${gap}`
})
const title = computed(() => {
  if (running.value) return '正在拉取最新行情和净值'
  const base = navExpected.value ? `更新数据 · 应已公布净值到 ${navExpected.value}` : '更新数据'
  return `${base}\n${autoTxt.value}${watch.value ? '\n' + watch.value : ''}`
})
let timer = null
// 前端兜底：后端看门狗是 15 分钟，这里 12 分钟先停手 —— 页面开着的时候不能无限转圈。
// 行情接口卡住时既不返回也不报错，用户只会看到一个永远在转的图标（2026-11-11 就是这个现象）。
const MAX_WAIT = 12 * 60 * 1000
let pollStart = 0

async function poll() {
  const s = await get('/api/update', { fresh: true })
  const was = running.value
  running.value = s.running
  if (s.asof) asof.value = s.asof
  if (s.nav_expected) navExpected.value = s.nav_expected
  if (s.nav_hint) navHint.value = s.nav_hint
  if (s.auto) auto.value = s.auto
  if (s.watch != null) watch.value = s.watch
  if (s.running) {
    if (!pollStart) pollStart = Date.now()
    if (Date.now() - pollStart > MAX_WAIT) {
      running.value = false
      errors.value = [`更新超过 ${MAX_WAIT / 60000} 分钟没结束，已停止等待（多半是行情接口卡住，过一会儿再点一次）`]
      pollStart = 0
      return
    }
    timer = setTimeout(poll, 1500); return
  }
  pollStart = 0
  errors.value = s.errors || []
  if (was) {
    dropAll()
    showSuccessToast(errors.value.length ? `已更新，${errors.value.length} 项没拉到` : '数据已是最新')
    dataVer.value++
  }
}
async function start() {
  if (running.value) return
  running.value = true
  pollStart = Date.now()
  await post('/api/update', {})
  timer = setTimeout(poll, 1500)
}
onMounted(poll)
onBeforeUnmount(() => clearTimeout(timer))
</script>
<style scoped>
.upd{ display:flex; align-items:center; gap:6px; font-size:12px; color:var(--muted); }
.btn.labeled{ display:inline-flex; align-items:center; justify-content:center;
  width:auto; min-width:30px; padding:0 11px; gap:6px; border-radius:15px; }
.btn .lbl{ font-size:13px; white-space:nowrap; }
.btn{ width:30px; height:30px; border-radius:15px; border:0; background:rgba(0,0,0,.04); color:var(--sub); display:grid; place-items:center; font-size:16px; cursor:pointer; }
.btn:active{ background:rgba(0,0,0,.08); }
.btn.spin .van-icon{ animation:rot .9s linear infinite; color:var(--brand); }
@keyframes rot{ to{ transform:rotate(360deg) } }
.err{ color:#B45309; background:#FEF3C7; border-radius:9px; padding:0 7px; line-height:18px; cursor:pointer; }
.pop{ padding:18px 18px 28px; }
.pop h4{ margin:0 0 4px; font-size:16px; }
.pop .sub{ margin:0 0 12px; font-size:12.5px; color:var(--muted); }
.pop .hint{ margin:14px 0 0; padding-top:10px; border-top:1px solid var(--line); }
.eline{ font-size:13px; color:var(--sub); padding:8px 0; border-top:1px solid var(--line); word-break:break-all; }
</style>
