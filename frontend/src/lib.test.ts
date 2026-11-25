import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchMeta, type IssueEvent, type LlmItem, type LlmStatus, type TargetScore } from './api'
import {
  MARKER_GAP, MARKER_MAX, MINUS, addMonths, autoLine, countBy, countExcl, dayAge, excludesZero, filterOf, fmtBand, fmtChange, fmtLevel, fmtShock, fmtSigned,
  foldClusters, kst, markers, matches, newIssues, newestDaily, parseState, pollDue, ratios, relTime, reviewSummary, safeUrl, serializeState, since, isStale,
  DEFAULT_VIEW, ZOOM_MAX, ZOOM_MIN, clampZoom, readView, stepZoom,
  FEW_SCORED, fmtScore, intervalChart, llmConn, losesToRw, sourceName, sourceText,
  snapShock, sortEvents, sourceList, statusActions, statusName, summarizeCollect, toLevel, typeForCategory, withStatus,
} from './lib'

const ISSUE_DEFAULTS = {
  cat: [] as string[], kind: 'all' as const, src: 'all' as const, kr: false, sort: 'new' as const, pick: null, status: 'all' as const, type: null, esCrisis: false,
}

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
  it('cat·kind·src·kr·sort·pick·status·type·es_cmp 왕복, 기본값(전체·최신·상태 전체)은 URL에 쓰지 않는다', () => {
    const s = {
      ...parseState(''), tab: 'issues' as const, cat: ['us_mp', 'energy'], kind: 'decision' as const, src: 'news' as const, kr: true, sort: 'imp' as const,
      pick: { category: 'fx', country: 'KR' }, status: 'approved' as const, type: 'energy', esCrisis: true,
    }
    const q = serializeState(s)
    expect(q).toBe('?shock_bp=25&view=change&tab=issues&cat=us_mp,energy&kind=decision&src=news&kr=1&sort=imp&pick=fx:KR&status=approved&type=energy&es_cmp=with_crisis')
    expect(parseState(q)).toEqual(s)
    expect(serializeState(parseState('?tab=issues'))).toBe('?shock_bp=25&view=change&tab=issues')
    expect(parseState('?kind=all').kind).toBe('all') // 예전 링크
  })
  it('id 모양이 아닌 값과 중복은 버리고, 국가 없는 pick·예전 형식 pick은 무시', () => {
    const s = parseState('?cat=us_mp,<x>,us_mp,,a%20b&kind=other&src=wire&kr=yes&sort=old&pick=energy:&status=done&type=<b>&es_cmp=1')
    expect(s.cat).toEqual(['us_mp'])
    expect([s.kind, s.src, s.kr, s.sort]).toEqual(['all', 'all', false, 'new'])
    expect(s.pick).toBe(null)
    expect([s.status, s.type, s.esCrisis]).toEqual(['all', null, false])
    expect(parseState('?pick=%3Cb%3E:US').pick).toBe(null)
    expect(parseState('?pick=energy:eia,fedreg').pick).toBe(null)
    expect(parseState('?pick=us_mp:US').pick).toEqual({ category: 'us_mp', country: 'US' })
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
})

describe('피드 시각', () => {
  const now = Date.parse('2026-11-25T07:32:00Z') // 16:32 KST
  it('하루 안은 상대 시각, 그보다 오래면 KST 날짜와 시각', () => {
    expect(relTime('2026-11-25T07:31:30Z', now)).toBe('방금')
    expect(relTime('2026-11-25T07:29:00Z', now)).toBe('3분 전')
    expect(relTime('2026-11-25T05:20:00Z', now)).toBe('2시간 전')
    expect(relTime('2026-11-24T07:32:01Z', now)).toBe('23시간 전')
    expect(relTime('2026-11-24T07:32:00Z', now)).toBe('2026-11-24 16:32')
    expect(relTime('2026-11-25T08:00:00Z', now)).toBe('방금') // 시계 차이로 미래
    expect(relTime('bad', now)).toBe('—')
  })
  it('일별 관측일이 한국 날짜로 며칠 전인지', () => {
    expect(dayAge('2026-11-25', now)).toBe('오늘')
    expect(dayAge('2026-11-24', now)).toBe('어제')
    expect(dayAge('2026-11-21', now)).toBe('4일 전')
    expect(dayAge('2026-11-24', Date.parse('2026-11-24T15:00:00Z'))).toBe('어제') // KST 자정을 넘긴 직후
    expect(dayAge('2026-11', now)).toBe(null)
  })
})

describe('상단 타일', () => {
  it('변화: 금리는 %p 차이, 환율·지수는 % 변화율, 낭독용 말', () => {
    expect(fmtChange(3.62, 3.59, '%')).toEqual({ text: '+0.03%p', sr: '0.03%p 상승' })
    expect(fmtChange(1437.2, 1440.1, '원')).toEqual({ text: MINUS + '0.20%', sr: '0.20% 하락' })
    expect(fmtChange(2500, 2475, '지수')).toEqual({ text: '+1.01%', sr: '1.01% 상승' })
    expect(fmtChange(2.5, 2.5, '%')).toEqual({ text: '0.00%p', sr: '변동 없음' })
    expect(fmtChange(2.5, undefined, '%')).toBe(null)
    expect(fmtChange(null, 2.5, '%')).toBe(null)
    expect(fmtChange(5, 0, '지수')).toBe(null)
  })
  it('가장 최근 일별 관측일(월간 대체는 빼고)', () => {
    const x = (last_period: string | null) => ({ last_period })
    expect(newestDaily({ kr_fx_d: x('2026-11-24'), us_rate_d: x('2026-11-21'), kr_base: x('2026-11'), kr_kospi_d: x(null) })).toBe('2026-11-24')
    expect(newestDaily({ kr_fx: x('2026-10') })).toBe(null)
    expect(newestDaily(undefined)).toBe(null)
  })
})

const an = (o: Partial<NonNullable<IssueEvent['analysis']>>): IssueEvent['analysis'] => ({
  categories: [], countries: [], direction: null, direction_label: null, tone: null, korea: 0, importance: 0, cluster: '', cluster_size: 1, matched: [], ...o,
})

describe('이슈 필터', () => {
  const evs = [
    ev({ id: '1', kind: 'decision' }),
    ev({ id: '2', source: 'eia', category: 'energy' }),
    ev({ id: '3', source: 'fedreg', category: 'energy', kind: 'decision' }),
    ev({ id: '4', source: 'bok', category: 'kr_mp', country: 'KR', lat: 37.566, lon: 126.978 }), // 분석 없음 → 한국 출처면 한국 관련
    ev({ id: '5', source: 'gdelt', category: 'fx', kind: 'news', country: 'KR', analysis: an({ korea: 1 }) }),
    ev({ id: '6', source: 'hankyung', category: 'fx', kind: 'news', country: 'CN', analysis: an({ korea: 0 }) }),
  ]
  const ids = (f: Parameters<typeof matches>[1]) => evs.filter((e) => matches(e, f)).map((e) => e.id)
  it('kind·출처·한국·범주·지도 선택은 모두 AND, 빈 조건은 전체', () => {
    expect(ids({})).toEqual(['1', '2', '3', '4', '5', '6'])
    expect(ids({ kind: 'decision' })).toEqual(['1', '3'])
    expect(ids({ src: 'news' })).toEqual(['5', '6'])
    expect(ids({ src: 'official' })).toEqual(['1', '2', '3', '4'])
    expect(ids({ src: 'all', kind: 'all' })).toEqual(['1', '2', '3', '4', '5', '6'])
    expect(ids({ kr: true })).toEqual(['4', '5'])
    expect(ids({ cat: ['energy', 'kr_mp'] })).toEqual(['2', '3', '4'])
    expect(ids({ pick: { category: 'energy', country: 'US' } })).toEqual(['2', '3'])
    expect(ids({ pick: { category: 'fx', country: 'KR' } })).toEqual(['5'])
    expect(ids({ kind: 'decision', cat: ['energy'], pick: { category: 'energy', country: 'US' } })).toEqual(['3'])
    expect(ids({ status: 'all' })).toEqual(['1', '2', '3', '4', '5', '6'])
    expect(evs.filter((e) => matches({ ...e, status: e.id === '2' ? 'approved' : 'auto' }, { status: 'approved' })).map((e) => e.id)).toEqual(['2'])
    expect(countBy(evs, 'category')).toEqual({ us_mp: 1, energy: 2, kr_mp: 1, fx: 2 })
    expect(ids(filterOf({ ...parseState('?src=news&kr=1') }))).toEqual(['5'])
  })
  it('정렬: 최신, 중요도(같으면 최신), 읽지 못한 시각은 맨 뒤. 원본은 그대로', () => {
    const xs = [
      ev({ id: 'a', published: '2026-11-25T01:00:00Z', analysis: an({ importance: 40 }) }),
      ev({ id: 'b', published: 'bad', analysis: an({ importance: 90 }) }),
      ev({ id: 'c', published: '2026-11-25T03:00:00Z', analysis: an({ importance: 40 }) }),
      ev({ id: 'd', published: '2026-11-25T02:00:00Z' }), // 분석 없음 = 0
    ]
    expect(sortEvents(xs, 'new').map((e) => e.id)).toEqual(['c', 'd', 'a', 'b'])
    expect(sortEvents(xs, 'imp').map((e) => e.id)).toEqual(['b', 'c', 'a', 'd'])
    expect(xs.map((e) => e.id)).toEqual(['a', 'b', 'c', 'd'])
  })
  it('관련 기사 묶기: 자리 = 처음 나온 자리, 대표 = 가장 최신, cluster 없으면 혼자', () => {
    const xs = [
      ev({ id: 'big', published: '2026-11-25T01:00:00Z', analysis: an({ cluster: 'k1' }) }), // 중요도 순으로 맨 앞이지만 묶음에서 오래된 것
      ev({ id: 'solo', published: '2026-11-25T04:00:00Z' }),
      ev({ id: 'new', published: '2026-11-25T03:00:00Z', analysis: an({ cluster: 'k1' }) }),
      ev({ id: 'mid', published: '2026-11-25T02:00:00Z', analysis: an({ cluster: 'k1' }) }),
      ev({ id: 'own', published: '2026-11-25T05:00:00Z', analysis: an({ cluster: 'k2' }) }),
    ]
    expect(foldClusters(xs).map((f) => [f.key, f.head.id, f.rest.map((e) => e.id)])).toEqual([
      ['c:k1', 'new', ['mid', 'big']], ['e:solo', 'solo', []], ['c:k2', 'own', []],
    ])
    expect(foldClusters([])).toEqual([])
  })
  it('새 이슈 = 보이는 목록에 없고 지금 조건에 맞는 것', () => {
    const cur = evs.slice(0, 3)
    expect(newIssues(cur, evs, {}).map((e) => e.id)).toEqual(['4', '5', '6'])
    expect(newIssues(cur, evs, { src: 'official' }).map((e) => e.id)).toEqual(['4'])
    expect(newIssues(evs, evs, {})).toEqual([])
  })
})

describe('주기 갱신', () => {
  it('탭이 숨겨져 있으면 쉬고, 보이면 간격이 지났을 때만', () => {
    expect(pollDue(false, 0, 60e3, 60e3)).toBe(true)
    expect(pollDue(false, 0, 59e3, 60e3)).toBe(false)
    expect(pollDue(true, 0, 3600e3, 60e3)).toBe(false)
  })
})

describe('자동 수집 한 줄', () => {
  const now = Date.parse('2026-11-25T07:35:00Z')
  it('간격·마지막(얼마 전)·다음·시장 자료, 꺼져 있거나 없으면 null', () => {
    const a = { enabled: true, interval_min: 10, last: '2026-11-25T07:32:00Z', next: '2026-11-25T07:42:00Z' }
    expect(autoLine(a, now)).toBe('자동 수집 10분마다 · 마지막 16:32 (3분 전) · 다음 16:42')
    expect(autoLine({ ...a, market_last: '2026-11-25T07:00:00Z' }, now)).toBe('자동 수집 10분마다 · 마지막 16:32 (3분 전) · 다음 16:42 · 시장 자료 16:00')
    expect(autoLine({ ...a, last: null, next: null }, now)).toBe('자동 수집 10분마다 · 마지막 기록 없음')
    expect(autoLine({ ...a, enabled: false }, now)).toBe(null)
    expect(autoLine(undefined, now)).toBe(null)
  })
})

describe('지도 표식', () => {
  const evs = [
    ...Array.from({ length: 9 }, (_, i) => ev({ id: `f${i}` })), // 워싱턴 us_mp 9
    ev({ id: 'e1', source: 'eia', category: 'energy' }),
    ev({ id: 'e2', source: 'fedreg', category: 'energy' }), // 워싱턴 energy 2 (출처 둘)
    ev({ id: 't1', source: 'fedreg', category: 'trade' }),
    ev({ id: 'k1', source: 'bok', category: 'kr_mp', country: 'KR', lat: 37.566, lon: 126.978 }),
    ev({ id: 'n1', source: 'bok', category: 'kr_mp', country: 'KR', lat: NaN }), // 위치 없음 → 지도 밖
  ]
  const ms = markers(evs, ['us_mp', 'kr_mp', 'energy', 'trade'])
  it('(국가, 범주)마다 하나, 출처별 건수', () => {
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
  it('같은 국가의 표식은 겹치지 않고 가운데 정렬, 혼자면 제자리', () => {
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

describe('출처 이름', () => {
  it('API 이름 > 수집 중단 출처 이름 > id', () => {
    expect(sourceName({ gdelt: 'GDELT(해외 언론)' }, 'gdelt')).toBe('GDELT(해외 언론)')
    expect(sourceName({ gdelt: 'GDELT(해외 언론)' }, 'yna')).toBe('연합뉴스 (수집 중단)')
    expect(sourceName(null, 'yna')).toBe('연합뉴스 (수집 중단)')
    expect(sourceName({ yna: '연합뉴스' }, 'yna')).toBe('연합뉴스')
    expect(sourceName(undefined, 'newsrc')).toBe('newsrc')
  })
})

describe('출처 표시(GDELT 언론사)', () => {
  it('publisher가 있으면 괄호 설명과 www.를 빼고 붙인다', () => {
    expect(sourceText('GDELT(해외 언론)', 'koreaherald.com')).toBe('GDELT · koreaherald.com')
    expect(sourceText('GDELT (해외 언론)', 'www.reuters.com')).toBe('GDELT · reuters.com')
    expect(sourceText('정책브리핑', null)).toBe('정책브리핑')
    expect(sourceText('미 연준', '  ')).toBe('미 연준')
    expect(sourceText('gdelt', undefined)).toBe('gdelt') // labels에 없는 출처는 id 그대로
  })
})

// 계약(/api/llm/*) 모양 그대로의 고정 자료
const STATUS: LlmStatus = {
  configured: true, host: 'http://10.0.0.5:8080', model: 'qwen3-32b', reachable: true, models: ['qwen3-32b'],
  checked: '2026-11-25T01:00:00Z', error: null, no_ai_sources: ['gdelt'],
}
const item = (o: Partial<LlmItem>): LlmItem => ({
  target: 'kr_fx_d', k: 1, target_date: '2026-11-26', point: 1400, lo68: 1395, hi68: 1405, lo90: 1390, hi90: 1410, p_up: 0.55, rw: 1398, reason: '...', ...o,
})

describe('Qwen 연결 카드', () => {
  it('요청 실패 → 조용한 안내, 그 밖에는 설정·도달 여부로', () => {
    expect(llmConn(null, 404)).toMatchObject({ kind: 'missing', title: 'API에 아직 Qwen 연결 정보가 없다' })
    expect(llmConn(null, 0).title).toBe('API 서버에 연결할 수 없다')
    expect(llmConn(STATUS, 503).kind).toBe('missing') // 실패가 이전 응답보다 앞선다
    expect(llmConn(null, null).kind).toBe('loading')
    expect(llmConn({ ...STATUS, configured: false, host: null, model: null, reachable: null }, null).kind).toBe('unconfigured')
    expect(llmConn({ ...STATUS, reachable: false, error: 'connection refused' }, null).kind).toBe('unreachable')
    expect(llmConn({ ...STATUS, reachable: null }, null).kind).toBe('unchecked')
    expect(llmConn(STATUS, null)).toEqual({ kind: 'ok', title: '연결됨' })
  })
})

describe('Qwen 채점', () => {
  const sc = { n: 12, rmse: 5.2, rmse_rw: 4, ratio: 1.3, cover68: 0.5, cover90: 0.8333, hit: 0.5833 }
  it('비율 > 1이면 무변화에 진다. 비율이 없으면 두 RMSE로, 그것도 없으면 지지 않은 것으로', () => {
    expect(losesToRw(sc)).toBe(true)
    expect(losesToRw({ ...sc, ratio: 1 })).toBe(false) // 같으면 진 것이 아니다
    expect(losesToRw({ ...sc, ratio: 0.9 })).toBe(false)
    expect(losesToRw({ ...sc, ratio: null })).toBe(true) // 5.2 / 4
    expect(losesToRw({ ...sc, ratio: null, rmse_rw: 0 })).toBe(false)
    expect(losesToRw({ n: 0, rmse: null, rmse_rw: null, ratio: null, cover68: null, cover90: null, hit: null })).toBe(false)
    expect(losesToRw(undefined)).toBe(false)
  })
  it('글자: 소수 둘째 자리, 적중률은 %, 없는 값은 —, 적은 n 표시', () => {
    expect(fmtScore(sc)).toEqual({ n: 12, few: true, lose: true, rmse: '5.20', rmse_rw: '4.00', ratio: '1.30', cover68: '50%', cover90: '83%', hit: '58%' })
    expect(fmtScore({ ...sc, n: FEW_SCORED }).few).toBe(false)
    expect(fmtScore({ ...sc, ratio: null }).ratio).toBe('1.30')
    expect(fmtScore(undefined)).toEqual({ n: 0, few: true, lose: false, rmse: '—', rmse_rw: '—', ratio: '—', cover68: '—', cover90: '—', hit: '—' })
  })
})

describe('Qwen 예측 차트 자료', () => {
  const obs = [
    { period: '2026-11-19', value: 1390 }, { period: '2026-11-20', value: 1392 }, { period: '2026-11-21', value: 1395 },
    { period: '2026-11-24', value: 1398 }, { period: '2026-11-25', value: 1401 },
  ]
  const items = [item({ k: 1, target_date: '2026-11-25' }), item({ k: 5, target_date: '2026-12-01', point: 1405 })]
  it('기준일까지 관측 n개 + 1..K 칸(대상일 > 기준일 뒤 관측일 > +k영업일), 관측은 칸 날짜에만', () => {
    const d = intervalChart(obs, '2026-11-24T07:00:00Z', items, 3)
    expect(d.cats).toEqual(['2026-11-20', '2026-11-21', '2026-11-24', '2026-11-25', '+2영업일', '+3영업일', '+4영업일', '2026-12-01'])
    expect(d.observed).toEqual([1392, 1395, 1398, 1401, null, null, null, null])
    expect(d.originIdx).toBe(2)
    expect(d.rw).toBe(1398)
    expect(d.rwLine).toEqual([null, null, 1398, 1398, 1398, 1398, 1398, 1398])
    expect(d.points.map((p) => [p.i, p.k, p.point])).toEqual([[3, 1, 1400], [7, 5, 1405]])
  })
  it('관측이 없으면 예측 칸만, 무변화는 첫 칸부터', () => {
    const d = intervalChart([], '2026-11-24', items)
    expect(d.cats).toEqual(['2026-11-25', '+2영업일', '+3영업일', '+4영업일', '2026-12-01'])
    expect(d.originIdx).toBe(-1)
    expect(d.rwLine.every((x) => x === 1398)).toBe(true)
    expect(d.points.map((p) => p.i)).toEqual([0, 4])
  })
  it('예측이 없으면 관측만, 무변화는 마지막 관측', () => {
    const d = intervalChart(obs, '2026-11-25', [])
    expect(d.cats).toHaveLength(5)
    expect(d.rw).toBe(1401)
    expect(d.points).toEqual([])
  })
})

describe('Qwen 탭 URL', () => {
  it('tab=llm 왕복', () => {
    expect(parseState('?tab=llm').tab).toBe('llm')
    expect(serializeState(parseState('?tab=llm'))).toBe('?shock_bp=25&view=change&tab=llm')
  })
})

describe('이슈 지도 확대', () => {
  it('버튼 한 번 = ×2·÷2, 0.5~8에서 멈춘다', () => {
    expect([1, 2, 4].map((z) => stepZoom(z, 1))).toEqual([2, 4, 8])
    expect(stepZoom(ZOOM_MAX, 1)).toBe(ZOOM_MAX)
    expect(stepZoom(6, 1)).toBe(ZOOM_MAX) // 휠로 6까지 왔으면 12가 아니라 8
    expect(stepZoom(1, -1)).toBe(0.5)
    expect(stepZoom(ZOOM_MIN, -1)).toBe(ZOOM_MIN)
    expect(clampZoom(0.1)).toBe(ZOOM_MIN)
    expect(clampZoom(Number.NaN)).toBe(1)
  })
  it('차트에서 읽은 보기: 숫자 경·위도만 받고, 확대는 범위 안으로', () => {
    expect(readView({ zoom: 3.2, center: [127, 37.5] })).toEqual({ zoom: 3.2, center: [127, 37.5] })
    expect(readView({ zoom: 20 })).toEqual({ zoom: ZOOM_MAX, center: null })
    expect(readView({ center: ['50%', '50%'] })).toEqual(DEFAULT_VIEW)
    expect(readView({ center: [127] })).toEqual(DEFAULT_VIEW)
    expect(readView(undefined)).toEqual(DEFAULT_VIEW)
  })
})
