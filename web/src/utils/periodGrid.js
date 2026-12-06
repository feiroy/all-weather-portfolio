// 收益日历的「期间槽位」：一格 = 日历上确定的一期（第 N 周 / N 月 / 某年）。
// 那一期有没有数据，它都存在 —— 所以槽位要按日历补齐，不是「有数据才给一格」。
//
// 三处日历（账户 · 基金详情 Fund.vue、收益明细 Period.vue、市场 · 基金详情 Funds.vue）
// 共用这一份。以前三处各写一遍生成循环，2026-12-06 用户就为这个发火：
// 「为啥不能做的类似这个页面的，又开始不遵守规范了，又开始另外造页面了」。
//
// 槽位两个名字：
//   label —— 和后端 `/daily`、`/period` 的 `label` 逐字一致（`2026年第47周` / `2026年10月` / `2026年`），
//            用来认「这一格对应后端哪一行」，别拿它显示；
//   name  —— 格子里显示的短名（`第47周` / `10月` / `2026年`）。年份已经写在卡片头上
//            （`‹ 2026年 ›`），格子里再写一遍就是 12 格重复 12 遍。

/** ISO 周（周一开头、跨年按 ISO 年算），和后端 `_bucket` 的 `pandas.isocalendar()` 同口径 */
export function isoWeek(ymd) {
  const t = new Date(`${ymd}T00:00:00Z`)
  t.setUTCDate(t.getUTCDate() - ((t.getUTCDay() + 6) % 7) + 3)            // 落到本周周四
  const y = t.getUTCFullYear()
  const jan4 = new Date(Date.UTC(y, 0, 4))
  const mon1 = new Date(Date.UTC(y, 0, 4 - ((jan4.getUTCDay() + 6) % 7))) // 第 1 周的周一
  return { y, w: 1 + Math.round((t - mon1) / 604800000) }
}

/** 某年有几个 ISO 周（52 或 53）：12/28 必定落在当年最后一周 */
export const weeksInYear = y => isoWeek(`${y}-12-28`).w

/** 第 y 年第 w 周的周一（ISO 周 → 日期） */
export const isoWeekMonday = (y, w) => {
  const jan4 = new Date(Date.UTC(y, 0, 4))
  const mon1 = new Date(Date.UTC(y, 0, 4 - ((jan4.getUTCDay() + 6) % 7)))
  return new Date(+mon1 + (w - 1) * 604800000)
}

/** 这一周算哪个月：按周四（ISO 周的锚天）落在哪个月。
 *  日视图按「这一天」归月，周视图按「这一周」归月 —— 同一套口径，跨月那周只出现一次。 */
export const isoWeekMonth = (y, w) => {
  const t = new Date(+isoWeekMonday(y, w) + 3 * 86400000)
  return `${t.getUTCFullYear()}-${String(t.getUTCMonth() + 1).padStart(2, '0')}`
}

const slot = (y, n, label, name) => ({ y, n, label, name })

/** 一年的周槽位：第 1..52/53 周 */
export const weekSlots = y => Array.from({ length: weeksInYear(y) }, (_, i) =>
  slot(y, i + 1, `${y}年第${i + 1}周`, `第${i + 1}周`))

/** 一个月的周槽位（4~5 个）：周视图和日视图一样，一屏一个月 */
export const weekSlotsOfMonth = (y, m) => weekSlots(y).filter(s => isoWeekMonth(s.y, s.n) === `${y}-${String(m).padStart(2, '0')}`)

/** 一年的月槽位：1 月..12 月 */
export const monthSlots = y => Array.from({ length: 12 }, (_, i) =>
  slot(y, i + 1, `${y}年${i + 1}月`, `${i + 1}月`))

/** 年槽位：一年一格，年份由调用方给（有数据的年份，正序） */
export const yearSlots = ys => ys.map(y => slot(y, null, `${y}年`, `${y}年`))
