<template>
  <div class="page no-tab">
    <SubBar title="新钱怎么分" :fallback="`/a/${aid}/calc`" />
    <div class="wrap">
      <div class="card inp">
        <div class="k">这次要投入（元）</div>
        <div class="amt"><span>¥</span><input v-model="amount" type="number" inputmode="decimal" placeholder="0" /></div>
        <div class="chips q"><span v-for="v in [5000, 10000, 20000, 50000]" :key="v" class="chip" :class="{ on: +amount === v }" @click="amount = String(v)">{{ v / 10000 >= 1 ? v / 10000 + ' 万' : v }}</span></div>
      </div>
      <template v-if="d && +amount > 0">
        <div class="sum">
          <div><span>实付（含费）</span><b class="num">¥{{ money(d.buy, 0) }}</b></div>
          <div><span>剩下</span><b class="num">¥{{ money(Math.max(0, +amount - d.buy), 0) }}</b></div>
          <div><span>其中手续费</span><b class="num">¥{{ money(d.fee, 0) }}</b></div>
        </div>
        <p class="hint" v-if="d.lost > 1">有 ¥{{ money(d.lost, 0) }} 因为不够一手买不进，这次先不投，下次一起买</p>
        <div class="sec-t"><span>每只买多少 · 按下单顺序</span><span>手数 / 金额</span></div>
        <van-cell-group inset>
          <van-cell v-for="r in d.rows" :key="r.code">
            <template #title>
              <div class="rn"><span v-if="r.step" class="stp" :class="'s' + r.step">{{ '①②③'[r.step - 1] }}</span>
                <span class="nm">{{ r.name }}</span></div>
              <div class="rs"><span class="tag" :class="r.otc ? 'otc' : 'etf'">{{ r.otc ? '场外' : '场内' }}</span>
                <span class="num">{{ r.code }}</span> · 目标 {{ r.w_tgt.toFixed(1) }}%<template v-if="r.slot_n > 1"> · 位置内 {{ r.x.toFixed(0) }}%</template></div>
              <div class="rs warn" v-if="r.note">{{ r.note }}</div>
            </template>
            <!-- 列表只说「下多少」：手数或金额 + 实付。市价、佣金、份额都在「记一笔」里 -->
            <template #value>
              <div class="num rv" :class="{ zero: !r.amount }">
                <template v-if="!r.amount">—</template>
                <template v-else-if="r.otc">¥{{ money(r.amount, 0) }}</template>
                <template v-else>{{ r.lots }} 手</template>
              </div>
              <div class="num rs" v-if="r.amount && !r.otc">实付 ¥{{ money(r.amount + r.fee, 0) }}</div>
              <!-- 场外金额就是实付，所以单独写手续费；免申购费的 C 类直接说免，不写 ¥0 -->
              <div class="num rs" v-if="r.amount && r.otc">
                <template v-if="r.fee > 0">手续费 ¥{{ money(r.fee, 2) }}</template>
                <template v-else>免申购费</template>
              </div>
              <van-button v-if="r.amount" size="mini" round plain type="primary" class="rb"
                          :to="{ path: `/a/${aid}/record`, query: r.otc ? { code: r.code, side: '买入', amount: r.amount }
                            : { code: r.code, side: '买入', qty: Math.round(r.qty), nav: r.px, fee: r.fee } }">记一笔</van-button>
            </template>
          </van-cell>
        </van-cell-group>
      </template>
      <p v-else class="empty-tip">输入这次要投的金额，按目标比例算出每只该买多少</p>
    </div>
  </div>
</template>
<script setup>
import { ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { get } from '../api'
import { money } from '../fmt'
import SubBar from '../components/SubBar.vue'
const aid = useRoute().params.aid
const amount = ref(localStorage.getItem('aw-dca') || '')
const d = ref(null)
let t = null
watch(amount, v => {
  clearTimeout(t)
  if (!(+v > 0)) { d.value = null; return }
  localStorage.setItem('aw-dca', v)
  t = setTimeout(async () => { d.value = await get(`/api/acct/${aid}/dca?amount=${+v}`) }, 250)
}, { immediate: true })
</script>
<style scoped>
.inp{ padding:16px 18px 12px; }
.k{ font-size:12.5px; color:var(--muted); }
.amt{ display:flex; align-items:baseline; gap:6px; border-bottom:1px solid var(--line); padding:6px 0 8px; }
.amt span{ font-size:24px; font-weight:600; }
.amt input{ flex:1; border:0; outline:0; font-size:32px; font-weight:700; width:100%; background:transparent; font-variant-numeric:tabular-nums; }
.q{ padding:12px 0 0; }
/* 三格汇总：等分列 + 每格居中（与首页资产卡同一套，见 CLAUDE.md「KPI 行对齐」） */
.sum{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; margin:12px 12px 0; background:#fff; border-radius:14px; padding:12px 14px; }
.sum > div{ min-width:0; text-align:center; }
.sum span{ display:block; font-size:12px; color:var(--muted); } .sum b{ display:block; font-size:16px; margin-top:4px; }
.hint{ font-size:12px; color:var(--muted); margin:8px 18px 0; line-height:1.6; }
.rn{ display:flex; align-items:center; gap:5px; font-size:14.5px; font-weight:500; }
.nm{ overflow:hidden; text-overflow:ellipsis; white-space:nowrap; } .rs{ font-size:12px; color:var(--muted); margin-top:2px; }
/* 数值列定宽：手数 / 市价 / 佣金三行要跨行右对齐（同 Home.vue 持仓列表的做法） */
:deep(.van-cell__value){ min-width:92px; text-align:right; }
.rs.warn{ color:#B45309; }
.rv{ color:var(--up); font-weight:650; font-size:15px; } .rv.zero{ color:var(--muted); font-weight:400; }
.rb{ margin-top:4px; }
.stp{ display:inline-block; margin-right:5px; font-weight:700; }
.stp.s1{ color:#1E40AF; } .stp.s2{ color:#0F766E; } .stp.s3{ color:#B45309; }
</style>
