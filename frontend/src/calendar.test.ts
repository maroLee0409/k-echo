import { describe, expect, it } from 'vitest'
import type { CalendarEvent } from './api'
import { dLabel, daysLeft, dowOf, isReleased, monthTitle, shortDate, splitEvents, todayIn } from './calendar'

const ev = (o: Partial<CalendarEvent>): CalendarEvent => ({
  id: 'x', date: '2026-12-09', time: null, tz: 'America/New_York', at: null, institution: 'fed', type: 'us_mp', title: 't',
  changed: false, note: null, source_url: 'https://example.com', checked: '2026-11-25', ...o,
})
const utc = (s: string) => Date.parse(s)

describe('todayIn', () => {
  it('시간대에 따라 오늘이 다르다', () => {
    const t = utc('2026-11-25T01:00:00Z')
    expect(todayIn(t, 'Asia/Seoul')).toBe('2026-11-25')
    expect(todayIn(t, 'America/New_York')).toBe('2026-11-24')
  })
  it('모르는 시간대는 UTC', () => expect(todayIn(utc('2026-11-25T01:00:00Z'), 'Nope/Zone')).toBe('2026-11-25'))
})

describe('daysLeft·dLabel', () => {
  it('현지 오늘 기준으로 센다', () => {
    const t = utc('2026-11-25T01:00:00Z')
    expect(daysLeft(ev({ date: '2026-11-26', tz: 'Asia/Seoul' }), t)).toBe(1)
    expect(daysLeft(ev({ date: '2026-11-26' }), t)).toBe(2) // 뉴욕은 아직 24일
    expect(daysLeft(ev({ date: '2026-11-25', tz: 'Asia/Seoul' }), t)).toBe(0)
    expect(daysLeft(ev({ date: '2026-11-22', tz: 'Asia/Seoul' }), t)).toBe(-3)
  })
  it('표기', () => {
    expect([dLabel(14), dLabel(0), dLabel(-3)]).toEqual(['D-14', 'D-day', 'D+3'])
  })
})

describe('isReleased', () => {
  const bok = ev({ date: '2026-11-26', tz: 'Asia/Seoul' })
  it('at이 없으면 현지 날짜가 지난 뒤에만 발표됨', () => {
    expect(isReleased(bok, utc('2026-11-25T14:00:00Z'))).toBe(false) // 서울 25일 23시
    expect(isReleased(bok, utc('2026-11-26T14:00:00Z'))).toBe(false) // 서울 26일 23시, 당일은 발표 전
    expect(isReleased(bok, utc('2026-11-26T15:00:00Z'))).toBe(true) // 서울 27일 00시
  })
  it('at이 있으면 그 시각이 경계', () => {
    const e = ev({ date: '2026-11-26', tz: 'Asia/Seoul', time: '10:00', at: '2026-11-26T01:00:00Z' })
    expect(isReleased(e, utc('2026-11-26T00:59:59Z'))).toBe(false)
    expect(isReleased(e, utc('2026-11-26T01:00:00Z'))).toBe(true)
  })
})

describe('표기·묶기', () => {
  it('요일·달', () => {
    expect(dowOf('2026-12-09')).toBe('수')
    expect(shortDate('2026-12-09')).toBe('12-09 (수)')
    expect(monthTitle('2026-12')).toBe('2026년 12월')
  })
  it('발표 전은 달로 묶고 지난 것은 최근부터', () => {
    const evs = [ev({ id: 'c', date: '2026-12-18' }), ev({ id: 'a', date: '2026-10-01' }), ev({ id: 'b', date: '2026-12-09' }), ev({ id: 'z', date: '2026-09-01' })]
    const r = splitEvents(evs, utc('2026-11-25T12:00:00Z'))
    expect(r.months.map((m) => [m.month, m.events.map((e) => e.id)])).toEqual([['2026-12', ['b', 'c']]])
    expect(r.past.map((e) => e.id)).toEqual(['a', 'z'])
    expect(r.next[0].id).toBe('b')
  })
})

describe('서머타임·연말·윤년', () => {
  it('서머타임 전환일에도 현지 오늘이 맞다', () => {
    // 뉴욕 2026-11-01 02:00(EDT)→01:00(EST). 04:30Z = 00:30 EDT, 05:30Z = 01:30 EDT, 06:30Z = 01:30 EST
    for (const z of ['04:30', '05:30', '06:30']) expect(todayIn(utc(`2026-11-01T${z}:00Z`), 'America/New_York')).toBe('2026-11-01')
    expect(todayIn(utc('2026-11-01T04:59:59Z'), 'America/New_York')).toBe('2026-11-01') // 자정(04:00Z) 뒤
    expect(todayIn(utc('2026-11-02T04:59:59Z'), 'America/New_York')).toBe('2026-11-01') // 전환 뒤 자정은 05:00Z
    expect(todayIn(utc('2026-11-02T05:00:00Z'), 'America/New_York')).toBe('2026-11-02')
    const fed = ev({ date: '2026-11-01' })
    expect(isReleased(fed, utc('2026-11-02T04:59:59Z'))).toBe(false)
    expect(isReleased(fed, utc('2026-11-02T05:00:00Z'))).toBe(true)
    // 베를린 2027-03-28 02:00(CET)→03:00(CEST): 자정은 3월 27일 23:00Z
    const ecb = ev({ date: '2027-03-28', tz: 'Europe/Berlin' })
    expect(todayIn(utc('2027-03-27T22:59:59Z'), 'Europe/Berlin')).toBe('2027-03-27')
    expect(todayIn(utc('2027-03-27T23:00:00Z'), 'Europe/Berlin')).toBe('2027-03-28')
    expect(isReleased(ecb, utc('2027-03-28T21:59:59Z'))).toBe(false) // 다음 자정은 22:00Z(CEST)
    expect(isReleased(ecb, utc('2027-03-28T22:00:00Z'))).toBe(true)
  })
  it('연말·윤년 남은 날', () => {
    const t = utc('2026-12-31T12:00:00Z')
    expect(daysLeft(ev({ date: '2027-01-01', tz: 'Europe/Berlin' }), t)).toBe(1)
    expect(daysLeft(ev({ date: '2028-03-01', tz: 'Asia/Seoul' }), utc('2028-02-28T00:00:00Z'))).toBe(2) // 2028-02-29가 있다
    expect(daysLeft(ev({ date: '2027-03-01', tz: 'Asia/Seoul' }), utc('2027-02-28T00:00:00Z'))).toBe(1)
  })
})

describe('묶기', () => {
  it('여러 달·같은 날 id순, at으로 발표됨이 된 일정은 지난 쪽', () => {
    const evs = [
      ev({ id: 'd', date: '2027-02-03' }), ev({ id: 'b', date: '2026-12-09' }), ev({ id: 'a', date: '2026-12-09' }), ev({ id: 'c', date: '2027-01-20' }),
      ev({ id: 'at', date: '2026-12-09', tz: 'Asia/Seoul', time: '10:00', at: '2026-12-09T01:00:00Z' }),
    ]
    const r = splitEvents(evs, utc('2026-12-09T02:00:00Z'))
    expect(r.months.map((m) => [m.month, m.events.map((e) => e.id)])).toEqual([['2026-12', ['a', 'b']], ['2027-01', ['c']], ['2027-02', ['d']]])
    expect(r.past.map((e) => e.id)).toEqual(['at']) // 날짜는 오늘이지만 at이 지났다
  })
})
