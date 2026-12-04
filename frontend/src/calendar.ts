// 순수 함수: 일정의 현지 날짜·남은 날·발표 전/후·달 묶음
import type { CalendarEvent } from './api'

const DOW = '일월화수목금토'
const days = (d: string) => Date.parse(d + 'T00:00:00Z') / 864e5

/** 그 시간대의 오늘('YYYY-MM-DD'). 모르는 시간대면 UTC */
export function todayIn(now: number, tz: string): string {
  try {
    return new Intl.DateTimeFormat('en-CA', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' }).format(now)
  } catch {
    return new Date(now).toISOString().slice(0, 10)
  }
}

/** 일정의 현지 날짜까지 남은 날(지났으면 음수). 기준은 그 시간대의 오늘 */
export const daysLeft = (e: Pick<CalendarEvent, 'date' | 'tz'>, now: number) => Math.round(days(e.date) - days(todayIn(now, e.tz)))

/** D-14 / D-day / D+3 */
export const dLabel = (n: number) => (n === 0 ? 'D-day' : n > 0 ? `D-${n}` : `D+${-n}`)

/** 발표됨: at이 있으면 그 시각부터, 없으면 현지 날짜가 지난 뒤(당일은 발표 전) */
export function isReleased(e: Pick<CalendarEvent, 'date' | 'tz' | 'at'>, now: number): boolean {
  const t = e.at ? Date.parse(e.at) : NaN
  return Number.isNaN(t) ? daysLeft(e, now) < 0 : now >= t
}

/** 'YYYY-MM-DD'의 요일 한 글자 */
export const dowOf = (date: string) => DOW[new Date(date + 'T00:00:00Z').getUTCDay()]

/** '2026-12-09' → '12-09 (수)' */
export const shortDate = (date: string) => `${date.slice(5)} (${dowOf(date)})`

/** '2026-12' → '2026년 12월' */
export const monthTitle = (ym: string) => `${ym.slice(0, 4)}년 ${Number(ym.slice(5, 7))}월`

/** 발표 전은 날짜순으로 달마다 묶고, 발표됨은 최근 것부터. 입력 순서와 상관없다 */
export function splitEvents(evs: CalendarEvent[], now: number) {
  const by = (a: CalendarEvent, b: CalendarEvent) => a.date.localeCompare(b.date) || a.id.localeCompare(b.id)
  const next = evs.filter((e) => !isReleased(e, now)).sort(by)
  const months: { month: string; events: CalendarEvent[] }[] = []
  for (const e of next) {
    const m = e.date.slice(0, 7)
    if (months[months.length - 1]?.month === m) months[months.length - 1].events.push(e)
    else months.push({ month: m, events: [e] })
  }
  return { months, next, past: evs.filter((e) => isReleased(e, now)).sort((a, b) => by(b, a)) }
}
