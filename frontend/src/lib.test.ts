import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchMeta, type IssueEvent, type TargetScore } from './api'
import {
  MARKER_GAP, MARKER_MAX, MINUS, addMonths, countBy, countExcl, excludesZero, fmtBand, fmtLevel, fmtShock, fmtSigned, groupByKstDate, kst, markers, matches,
  parseState, ratios, reviewSummary, safeUrl, serializeState, since, isStale, snapShock, sourceList, statusActions, statusName, summarizeCollect, toLevel,
  typeForCategory, withStatus,
} from './lib'

const ISSUE_DEFAULTS = { cat: [] as string[], kind: 'decision' as const, pick: null, status: 'all' as const, type: null, esCrisis: false }

describe('단위 변환', () => {
  it('log 변수는 exp(x/100), level 변수는 그대로', () => {
    expect(toLevel(100 * Math.log(1337.66), 'log')).toBeCloseTo(1337.66, 8)
    expect(toLevel(3.86, 'level')).toBe(3.86)
  })
})

describe('숫자 형식', () => {
  it('부호와 소수 둘째 자리, 음수는 진짜 빼기 기호', () => {
    expect(fmtSigned(1.14475)).toBe('+1.14')
    expect(fmtSigned(-0.387216)).toBe(MINUS + '0.39')
    expect(fmtSigned(0)).toBe('0.00')
    expect(fmtSigned(-0.004)).toBe('0.00') // -0.00 금지
    expect(fmtBand(-1.04, 0.33)).toBe(`[${MINUS}1.04, +0.33]`)
  })
  it('충격 크기', () => {
    expect(fmtShock(25)).toBe('+25bp')
    expect(fmtShock(-50)).toBe(MINUS + '50bp')
    expect(fmtShock(0)).toBe('0bp')
  })
  it('원자료 값은 시리즈 단위별로', () => {
    expect(fmtLevel(1337.66, '원')).toBe('1,337.66원')
    expect(fmtLevel(3.861, '%')).toBe('3.86%')
    expect(fmtLevel(120.73, '지수')).toBe('120.7')
  })
})

describe('URL 상태', () => {
  it('기본값', () => {
    expect(parseState('')).toEqual({ shock: 25, v: null, view: 'change', tab: 'scenario', cmp: [], ...ISSUE_DEFAULTS })
  })
  it('직렬화 → 해석 왕복', () => {
    const s = { shock: -45, v: '160b90d99d29', view: 'level', tab: 'validation', cmp: ['recursive', 'pre2020'] } as const
    const q = serializeState({ ...s, cmp: [...s.cmp], ...ISSUE_DEFAULTS })
    expect(q).toBe('?shock_bp=-45&v=160b90d99d29&view=level&tab=validation&cmp=recursive,pre2020')
    expect(parseState(q)).toEqual({ ...s, ...ISSUE_DEFAULTS })
  })
  it('잘못된 값은 버리거나 슬라이더 값으로 맞춘다', () => {
    const s = parseState('?shock_bp=500&view=3d&tab=x&cmp=pre2020,bogus,recursive,pre2020')
    expect(s).toEqual({ shock: 100, v: null, view: 'change', tab: 'scenario', cmp: ['recursive', 'pre2020'], ...ISSUE_DEFAULTS })
    expect(parseState('?shock_bp=abc').shock).toBe(25)
    expect(parseState('?shock_bp=12').shock).toBe(10)
    expect(snapShock(-1)).toBe(0)
    expect(parseState('?v=').v).toBe(null)
    expect(Object.is(snapShock(-1), -0)).toBe(false)
  })
})

describe('잘못된 v', () => {
  it('버리지 않고 그대로 둔다(API가 422로 거절하고 화면이 알린다), URL에는 인코딩해서 쓴다', () => {
    const s = parseState('?v=..%2Fetc')
    expect(s.v).toBe('../etc')
    expect(serializeState(s)).toBe('?shock_bp=25&v=..%2Fetc&view=change&tab=scenario')
  })
})

describe('90% 구간이 0을 벗어나는가', () => {
  it('양쪽 모두 같은 부호일 때만', () => {
    expect(excludesZero(0.1, 0.5)).toBe(true)
    expect(excludesZero(-0.5, -0.1)).toBe(true)
    expect(excludesZero(-0.1, 0.5)).toBe(false)
    expect(excludesZero(0, 0)).toBe(false) // 충격 0
  })
})

describe('기준모형 대비 RMSE 비율', () => {
  const score = {
    ratio: { rw: [1.27, 0.9, 1.1, 2], rw_drift: [1.2, 0.95, 1.3, 1], ar1: [1.3, 0.8, 1.0, 1.5] },
  } as unknown as TargetScore
  it('best = 세 비율 중 가장 큰 값', () => {
    expect(ratios(score, 'best')).toEqual([1.3, 0.95, 1.3, 2])
    expect(ratios(score, 'ar1')).toEqual([1.3, 0.8, 1.0, 1.5])
  })
})

describe('달 이동', () => {
  it('연도 경계', () => {
    expect(addMonths('2026-10', -35)).toBe('2023-11')
    expect(addMonths('2026-12', 1)).toBe('2027-01')
  })
})

describe('API 오류 정리 (api.ts)', () => {
  afterEach(() => vi.unstubAllGlobals())
  const fail = async (res: Response | Error) => {
    vi.stubGlobal('fetch', async () => { if (res instanceof Error) throw res; return res })
    return fetchMeta('2cc29465d6fc').then(() => null, (e: ApiError) => [e.status, e.detail])
  }
  it('문자열 detail, 422 목록, 본문 없는 500(프록시: 백엔드 꺼짐), 연결 실패', async () => {
    expect(await fail(new Response(JSON.stringify({ detail: '모델 version x가 없다' }), { status: 404 }))).toEqual([404, '모델 version x가 없다'])
    expect(await fail(new Response(JSON.stringify({ detail: [{ msg: 'a' }, { msg: 'b' }] }), { status: 422 }))).toEqual([422, 'a; b'])
    const [code, detail] = (await fail(new Response('', { status: 500 })))!
    expect(code).toBe(500)
    expect(String(detail)).toContain('API 서버가 꺼져 있을 수 있다')
    expect(await fail(new TypeError('fetch failed'))).toEqual([0, 'API 서버에 연결할 수 없다'])
  })
})

describe('이슈 탭 URL 상태', () => {
  it('cat·kind·pick·status·type·es_cmp 왕복, 기본값(정책 결정만, 상태 전체)은 URL에 쓰지 않는다', () => {
    const s = {
      ...parseState(''), tab: 'issues' as const, cat: ['us_mp', 'energy'], kind: 'all' as const, pick: { category: 'energy', sources: ['eia', 'fedreg'] },
      status: 'approved' as const, type: 'energy', esCrisis: true,
    }
    const q = serializeState(s)
    expect(q).toBe('?shock_bp=25&view=change&tab=issues&cat=us_mp,energy&kind=all&pick=energy:eia,fedreg&status=approved&type=energy&es_cmp=with_crisis')
    expect(parseState(q)).toEqual(s)
    expect(serializeState(parseState('?tab=issues'))).toBe('?shock_bp=25&view=change&tab=issues')
  })
  it('id 모양이 아닌 값과 중복은 버리고, 출처 없는 pick은 무시', () => {
    const s = parseState('?cat=us_mp,<x>,us_mp,,a%20b&kind=other&pick=energy:&status=done&type=<b>&es_cmp=1')
    expect(s.cat).toEqual(['us_mp'])
    expect(s.kind).toBe('decision')
    expect(s.pick).toBe(null)
    expect([s.status, s.type, s.esCrisis]).toEqual(['all', null, false])
    expect(parseState('?pick=%3Cb%3E:fed').pick).toBe(null)
    expect(parseState('?pick=us_mp:fed,<x>').pick).toEqual({ category: 'us_mp', sources: ['fed'] })
  })
})

const ev = (o: Partial<IssueEvent>): IssueEvent => ({
  id: 'x', source: 'fed', category: 'us_mp', kind: 'other', published: '2026-10-28T18:00:00Z', title: 't', url: 'https://x.org',
  country: 'US', lat: 38.893, lon: -77.045, status: 'auto', ...o,
})

describe('한국시간', () => {
  it('UTC+9, 자정 경계와 요일', () => {
    expect(kst('2026-10-28T18:00:00Z')).toEqual({ date: '2026-10-29', time: '03:00', dow: '목' })
    expect(kst('2026-10-28T14:59:00Z')).toEqual({ date: '2026-10-28', time: '23:59', dow: '수' })
    expect(kst('2026-10-28T15:00:00Z')?.date).toBe('2026-10-29')
    expect(kst('2026-10-29T10:00:00+09:00')?.time).toBe('10:00')
    expect(kst('어제')).toBe(null)
  })
  it('KST 날짜별 묶음, 최신 먼저, 읽지 못한 시각은 맨 뒤', () => {
    const evs = [
      ev({ id: 'a', published: '2026-10-28T14:00:00Z' }), // 10-28 23:00
      ev({ id: 'b', published: 'bad' }),
      ev({ id: 'c', published: '2026-10-28T16:00:00Z' }), // 10-29 01:00
      ev({ id: 'd', published: '2026-10-29T01:00:00Z' }), // 10-29 10:00
    ]
    const g = groupByKstDate(evs)
    expect(g.map((d) => [d.date, d.items.map((e) => e.id)])).toEqual([['2026-10-29', ['d', 'c']], ['2026-10-28', ['a']], ['', ['b']]])
  })
})

describe('이슈 필터', () => {
  const evs = [
    ev({ id: '1', kind: 'decision' }),
    ev({ id: '2', source: 'eia', category: 'energy' }),
    ev({ id: '3', source: 'fedreg', category: 'energy', kind: 'decision' }),
    ev({ id: '4', source: 'bok', category: 'kr_mp', lat: 37.566, lon: 126.978 }),
  ]
  const ids = (f: Parameters<typeof matches>[1]) => evs.filter((e) => matches(e, f)).map((e) => e.id)
  it('kind·범주·지도 선택은 모두 AND, 빈 조건은 전체', () => {
    expect(ids({})).toEqual(['1', '2', '3', '4'])
    expect(ids({ kind: 'decision' })).toEqual(['1', '3'])
    expect(ids({ cat: ['energy', 'kr_mp'] })).toEqual(['2', '3', '4'])
    expect(ids({ pick: { category: 'energy', sources: ['eia'] } })).toEqual(['2'])
    expect(ids({ kind: 'decision', cat: ['energy'], pick: { category: 'energy', sources: ['eia', 'fedreg'] } })).toEqual(['3'])
    expect(ids({ status: 'all' })).toEqual(['1', '2', '3', '4'])
    expect(evs.filter((e) => matches({ ...e, status: e.id === '2' ? 'approved' : 'auto' }, { status: 'approved' })).map((e) => e.id)).toEqual(['2'])
    expect(countBy(evs, 'category')).toEqual({ us_mp: 1, energy: 2, kr_mp: 1 })
  })
})

describe('지도 표식', () => {
  const evs = [
    ...Array.from({ length: 9 }, (_, i) => ev({ id: `f${i}` })), // 워싱턴 us_mp 9
    ev({ id: 'e1', source: 'eia', category: 'energy' }),
    ev({ id: 'e2', source: 'fedreg', category: 'energy' }), // 워싱턴 energy 2 (출처 둘)
    ev({ id: 't1', source: 'fedreg', category: 'trade' }),
    ev({ id: 'k1', source: 'bok', category: 'kr_mp', lat: 37.566, lon: 126.978 }),
    ev({ id: 'n1', source: 'bok', category: 'kr_mp', lat: NaN }), // 위치 없음 → 지도 밖
  ]
  const ms = markers(evs, ['us_mp', 'kr_mp', 'energy', 'trade'])
  it('(위치, 범주)마다 하나, 출처별 건수', () => {
    expect(ms.map((m) => [m.category, m.count])).toEqual([['kr_mp', 1], ['us_mp', 9], ['energy', 2], ['trade', 1]])
    expect(ms.find((m) => m.category === 'energy')!.sources).toEqual([['eia', 1], ['fedreg', 1]])
  })
  it('크기는 건수를 따라 커지고, 최대 건수가 최대 크기', () => {
    const us = ms.find((m) => m.category === 'us_mp')!
    const en = ms.find((m) => m.category === 'energy')!
    const tr = ms.find((m) => m.category === 'trade')!
    expect(us.size).toBeCloseTo(MARKER_MAX, 6) // 원, k = 1
    expect(en.size / 1.15).toBeGreaterThan(tr.size / 1.05) // 모양 보정을 빼고 비교
  })
  it('같은 위치의 표식은 겹치지 않고 가운데 정렬, 혼자면 제자리', () => {
    const dc = ms.filter((m) => m.lon === -77.045)
    expect(dc).toHaveLength(3)
    for (let i = 1; i < dc.length; i++) {
      expect(dc[i].offset[0] - dc[i - 1].offset[0]).toBeCloseTo((dc[i].size + dc[i - 1].size) / 2 + MARKER_GAP, 6)
    }
    const left = dc[0].offset[0] - dc[0].size / 2
    const right = dc[2].offset[0] + dc[2].size / 2
    expect(left + right).toBeCloseTo(0, 6)
    expect(ms.find((m) => m.category === 'kr_mp')!.offset).toEqual([0, 0])
  })
})

describe('링크', () => {
  it('http(s)만', () => {
    expect(safeUrl('https://www.federalreserve.gov/a')).toBe('https://www.federalreserve.gov/a')
    expect(safeUrl('javascript:alert(1)')).toBe(null)
    expect(safeUrl('/relative')).toBe(null)
  })
})

describe('구간 표시(*)', () => {
  it('90% 구간이 0을 벗어난 칸만 센다, 칸을 고를 수 있다', () => {
    const b = [{ lo90: [0.1, -0.2, -3], hi90: [0.5, 0.3, -1] }, { lo90: [-1, 0, 2], hi90: [1, 1, 4] }]
    expect(countExcl(b)).toBe(3)
    expect(countExcl(b, [0, 1])).toBe(1)
    expect(countExcl([])).toBe(0)
  })
})

describe('유형 찾기', () => {
  const types = { us_mp: { category: 'us_mp' }, geo: { category: null }, oil: { category: 'energy' } }
  it('이슈 범주 → 유형 id, 없으면 null', () => {
    expect(typeForCategory(types, 'energy')).toBe('oil')
    expect(typeForCategory(types, 'us_mp')).toBe('us_mp')
    expect(typeForCategory(types, 'trade')).toBe(null)
  })
})

describe('검토 상태', () => {
  it('지금 상태를 뺀 버튼, 자동에서는 승인·기각만', () => {
    expect(statusActions('auto')).toEqual(['approved', 'rejected'])
    expect(statusActions('approved')).toEqual(['rejected', 'auto'])
    expect(statusActions('rejected')).toEqual(['approved', 'auto'])
  })
  it('낙관적 갱신과 되돌리기는 한 건만 바꾸고 원본은 그대로', () => {
    const evs = [ev({ id: 'a' }), ev({ id: 'b' })]
    const up = withStatus(evs, 'b', 'approved')
    expect(up.map((e) => e.status)).toEqual(['auto', 'approved'])
    expect(evs[1].status).toBe('auto')
    expect(up[0]).toBe(evs[0])
    expect(withStatus(up, 'b', 'auto').map((e) => e.status)).toEqual(['auto', 'auto'])
  })
})

describe('출처 목록', () => {
  it('labels.source 순서, 빈 값·중복 제외', () => {
    expect(sourceList({ fed: '미 연준', ecb: '유럽중앙은행', x: '', y: '미 연준', fedreg: '미 연방관보' })).toBe('미 연준·유럽중앙은행·미 연방관보')
  })
})

describe('마지막 수집', () => {
  const now = Date.parse('2026-11-24T06:00:00Z')
  it('얼마 전인지', () => {
    expect(since('2026-11-24T05:59:40Z', now)?.text).toBe('방금')
    expect(since('2026-11-24T05:59:40Z', now)?.days).toBeCloseTo(20 / 86400, 12)
    expect(since('2026-11-24T05:15:00Z', now)?.text).toBe('45분 전')
    expect(since('2026-11-23T21:00:00Z', now)?.text).toBe('9시간 전')
    expect(since('2026-11-04T06:00:00Z', now)?.text).toBe('20일 전')
    expect(since('2026-11-24T07:00:00Z', now)?.text).toBe('방금') // 시계 차이로 미래
    expect(since(null, now)).toBe(null)
    expect(since('어제', now)).toBe(null)
  })
  it('14일을 넘거나 기록이 없으면 오래됨', () => {
    expect(isStale('2026-11-10T06:00:00Z', now)).toBe(false) // 정확히 14일
    expect(isStale('2026-11-10T05:59:00Z', now)).toBe(true)
    expect(isStale(null, now)).toBe(true)
    expect(isStale(undefined, now)).toBe(true)
  })
})

describe('수집 결과 요약', () => {
  it('새 건수 합계(실패한 출처는 빼고), 출처별 한 줄', () => {
    const r = summarizeCollect({
      ok: false,
      sources: [
        { source: 'fed', fetched: 20, new: 2, decisions: 1, skipped: 0, latest: null, error: null },
        { source: 'ecb', fetched: 0, new: 0, decisions: 0, skipped: 0, latest: null, error: 'timeout' },
        { source: 'boj' },
      ],
    }, (x) => ({ fed: '미 연준', ecb: '유럽중앙은행' } as Record<string, string>)[x] ?? x)
    expect(r.added).toBe(2)
    expect(r.failed).toBe(1)
    expect(r.head).toBe('새 이슈 2건, 실패한 출처 1곳')
    expect(r.lines.map((l) => `${l.label}: ${l.text}`)).toEqual(['미 연준: 새 2건(정책 결정 1건) · 받음 20건', '유럽중앙은행: 오류: timeout', 'boj: 새 0건 · 받음 0건'])
    expect(summarizeCollect({ ok: false, sources: [] }, String).head).toBe('새 이슈 0건 (수집기가 실패를 알렸다)')
  })
})

describe('검토 반영 요약', () => {
  it('셋 다 비거나 키가 없으면 null', () => {
    expect(reviewSummary(undefined)).toBe(null)
    expect(reviewSummary({ excluded: [], added: [], unmatched: [] })).toBe(null)
    expect(reviewSummary({ excluded: ['2025-04-02'], unmatched: ['2025-01-29', '2025-03-19'] })).toBe('검토 반영: 제외 1건, 추가 0건, 크기 자료가 없어 반영하지 못한 승인 2건')
  })
  it('상태 이름은 API labels.status 우선', () => {
    expect(statusName({ auto: '자동 분류' }, 'auto')).toBe('자동 분류')
    expect(statusName(undefined, 'rejected')).toBe('기각')
    expect(statusName({}, 'odd')).toBe('odd')
  })
})
