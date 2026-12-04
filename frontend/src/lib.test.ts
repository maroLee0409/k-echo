import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchMeta, type IssueEvent, type LlmItem, type LlmStatus, type TargetScore } from './api'
import {
  MAP_HOURS, MARKER_MAX, byCount, withinHours, MINUS, addMonths, autoLine, countBy, countExcl, dayAge, excludesZero, filterOf, fmtBand, fmtChange, fmtLevel, fmtShock, fmtSigned,
  clusterFlow, markerEvents, reaction, relatedCountries, sampleText, typeOfIssue, windowText,
  foldClusters, countryName, kst, markers, matches, newIssues, newestDaily, parseState, pollDue, ratios, relTime, reviewSummary, safeUrl, serializeState, since, isStale,
  DEFAULT_VIEW, ZOOM_MAX, ZOOM_MIN, clampZoom, readView, stepZoom,
  chronological, displayOrder, fmtMap, neighbors, parseMap, roundView, seriesSummary, tileSeries, tileStart,
  FEW_SCORED, fmtScore, intervalChart, llmConn, losesToRw, sourceName, sourceText,
  snapShock, sortEvents, sourceList, statusActions, statusName, summarizeCollect, toLevel, typeForCategory, withStatus,
} from './lib'

const ISSUE_DEFAULTS = {
  cat: [] as string[], kind: 'all' as const, src: 'all' as const, kr: false, sort: 'new' as const, pick: null, status: 'all' as const, type: null, issue: null, cal: null, esCrisis: false,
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
      pick: 'KR', status: 'approved' as const, type: 'energy', issue: '0123456789abcdef', esCrisis: true,
    }
    const q = serializeState(s)
    expect(q).toBe('?shock_bp=25&view=change&tab=issues&cat=us_mp,energy&kind=decision&src=news&kr=1&sort=imp&pick=KR&status=approved&type=energy&issue=0123456789abcdef&es_cmp=with_crisis')
    expect(parseState(q)).toEqual(s)
    expect(serializeState(parseState('?tab=issues'))).toBe('?shock_bp=25&view=change&tab=issues')
    expect(parseState('?kind=all').kind).toBe('all') // 예전 링크
  })
  it('id 모양이 아닌 값과 중복은 버리고, 국가 없는 pick·예전 형식 pick은 무시', () => {
    const s = parseState('?cat=us_mp,<x>,us_mp,,a%20b&kind=other&src=wire&kr=yes&sort=old&pick=energy:&status=done&type=<b>&issue=<i>&es_cmp=1')
    expect(s.cat).toEqual(['us_mp'])
    expect([s.kind, s.src, s.kr, s.sort]).toEqual(['all', 'all', false, 'new'])
    expect(s.pick).toBe(null)
    expect([s.status, s.type, s.issue, s.esCrisis]).toEqual(['all', null, null, false])
    expect(parseState('?pick=%3Cb%3E').pick).toBe(null)
    expect(parseState('?pick=energy:eia,fedreg').pick).toBe(null)
    expect(parseState('?pick=us_mp:US').pick).toBe('US') // 예전 형식: 콜론 뒤의 국가만
    expect(parseState('?pick=KR').pick).toBe('KR')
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
    expect(ids({ pick: 'US' })).toEqual(['1', '2', '3'])
    expect(ids({ pick: 'KR' })).toEqual(['4', '5'])
    expect(ids({ kind: 'decision', cat: ['energy'], pick: 'US' })).toEqual(['3'])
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
  const imp = (importance: number) => an({ importance })
  const evs = [
    ev({ id: 'u1', published: '2026-11-01T00:00:00Z', analysis: imp(30) }),
    ev({ id: 'u2', category: 'energy', published: '2026-11-02T00:00:00Z', analysis: imp(80) }), // US 가장 중요
    ev({ id: 'u3', category: 'energy', published: '2026-11-03T00:00:00Z', analysis: imp(10) }),
    ev({ id: 'u4', category: 'trade', analysis: imp(5) }),
    ev({ id: 'k1', source: 'bok', category: 'kr_mp', country: 'KR', lat: 37.5665, lon: 126.978, analysis: imp(50) }),
    ev({ id: 'k2', category: 'fx', country: 'KR', lat: 37, lon: 127.5, analysis: imp(50), published: '2026-11-05T00:00:00Z' }), // 동률 → 더 최신
    ev({ id: 'k3', category: 'fx', country: 'KR', lat: 37, lon: 127.5 }), // 좌표 2곳 → 더 많은 (37, 127.5)
    ev({ id: 'n1', category: 'kr_mp', country: 'KR', lat: NaN }), // 위치 없음 → 지도 밖
  ]
  const ms = markers(evs)
  it('국가마다 하나, 가장 중요한 이슈의 범주(동률은 최신, 그다음 id), 범주별 건수 많은 순', () => {
    expect(ms.map((m) => m.country)).toEqual(['US', 'KR']) // 큰 표식 먼저
    const us = ms[0], kr = ms[1]
    expect([us.category, us.top, us.count]).toEqual(['energy', { id: 'u2', title: 't', importance: 80 }, 4])
    expect(us.cats).toEqual([['energy', 2], ['trade', 1], ['us_mp', 1]])
    expect([kr.category, kr.top.id, kr.count]).toEqual(['fx', 'k2', 3])
    const same = markers([ev({ id: 'b', analysis: imp(1) }), ev({ id: 'a', category: 'fx', analysis: imp(1) })])
    expect(same[0].top.id).toBe('a') // 중요도·시각이 같으면 id순
  })
  it('위치 = 가장 많은 좌표, 동률이면 위도·경도가 작은 쪽(순서와 무관)', () => {
    expect([ms[1].lat, ms[1].lon]).toEqual([37, 127.5])
    const t = [ev({ id: 'a', country: 'KR', lat: 37.5, lon: 127 }), ev({ id: 'b', country: 'KR', lat: 37, lon: 127.5 })]
    expect([markers(t)[0].lat, markers([...t].reverse())[0].lat]).toEqual([37, 37])
  })
  it('크기는 건수를 따라 커지고(최대 건수 = 최대 크기), 큰 것부터 그린다', () => {
    const us = ms[0]
    expect(us.size / 1.15).toBeCloseTo(MARKER_MAX, 6) // 물방울 k = 1.15
    expect(ms[1].size).toBeLessThan(us.size)
    const sizes = ms.map((m) => m.size)
    expect(sizes).toEqual([...sizes].sort((a, b) => b - a))
  })
  it('빈 입력은 빈 배열, 입력 순서를 뒤집어도 결과 전체가 같다', () => {
    expect(markers([])).toEqual([])
    expect(markers([...evs].reverse())).toEqual(ms)
  })
  it('크기가 같으면 국가 코드순으로 그리고, 글·낭독 순서는 건수 내림차순(같으면 국가 이름순)', () => {
    const t = [ev({ id: 'a', country: 'JP', lat: 35, lon: 139 }), ev({ id: 'b', country: 'CN', lat: 39, lon: 116 }), ev({ id: 'c', country: 'KR', lat: 37, lon: 127 }), ev({ id: 'd', country: 'KR', lat: 37, lon: 127 })]
    expect(markers(t).map((m) => m.country)).toEqual(['KR', 'CN', 'JP'])
    expect(byCount(markers(t)).map((m) => m.country)).toEqual(['KR', 'JP', 'CN']) // 일본 < 중국
  })
  it('옆으로 벌리는 값은 없다', () => {
    expect('offset' in ms[0]).toBe(false)
  })
})

describe('최근 24시간', () => {
  const now = Date.parse('2026-11-26T12:00:00Z')
  const at = (id: string, published: string) => ev({ id, published })
  it('경계(정확히 24시간은 포함)와 읽지 못하는 시각', () => {
    const evs = [at('in', '2026-11-25T12:00:00Z'), at('out', '2026-11-25T11:59:59Z'), at('new', '2026-11-26T11:59:00Z'), at('bad', 'not a date'), at('empty', '')]
    expect(MAP_HOURS).toBe(24)
    expect(withinHours(evs, now, MAP_HOURS).map((e) => e.id)).toEqual(['in', 'new'])
    const fut = [at('skew', '2026-11-26T12:05:00Z'), at('far', '2026-12-30T00:00:00Z'), at('edge', '2026-11-27T12:00:00Z')]
    expect(withinHours(fut, now, MAP_HOURS).map((e) => e.id)).toEqual(['skew', 'edge']) // 시계 어긋남은 세고 먼 미래는 뺀다
  })
  it('마커 창 항목 순서 = 중요도 높은 순, 같으면 최신', () => {
    const a = ev({ id: 'a', published: '2026-11-26T01:00:00Z', analysis: an({ importance: 10 }) })
    const b = ev({ id: 'b', published: '2026-11-26T02:00:00Z', analysis: an({ importance: 10 }) })
    const c = ev({ id: 'c', published: '2026-11-26T00:00:00Z', analysis: an({ importance: 90 }) })
    const d = ev({ id: 'd', country: 'KR' })
    expect(sortEvents(markerEvents([a, b, c, d], 'US'), 'imp').map((e) => e.id)).toEqual(['c', 'b', 'a'])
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

describe('이슈 상세', () => {
  it('issue는 type과 별개로 왕복하고, id 모양이 아니면 버린다', () => {
    expect(parseState('?tab=issues&type=energy&issue=ab12').issue).toBe('ab12')
    expect(serializeState(parseState('?tab=issues&issue=ab12'))).toBe('?shock_bp=25&view=change&tab=issues&issue=ab12')
    expect(parseState('?issue=a/b').issue).toBe(null)
  })
  it('이슈의 유형: type 키가 우선(null 포함), 없으면 범주, 연구 목록이 없으면 알 수 없음', () => {
    const types = { us_fomc: { category: 'us_mp' } }
    expect(typeOfIssue(ev({ category: 'us_mp' }), types)).toBe('us_fomc')
    expect(typeOfIssue(ev({ category: 'fx' }), types)).toBe(null)
    expect(typeOfIssue(ev({ category: 'us_mp', type: null }), types)).toBe(null)
    expect(typeOfIssue(ev({ category: 'fx', type: 'x' }), undefined)).toBe('x')
    expect(typeOfIssue(ev({ category: 'us_mp' }), undefined)).toBe(undefined)
  })
  it('관련 국가와 표식이 센 이슈, 묶음 전개(오래된 것부터, 혼자면 없음)', () => {
    expect(relatedCountries(ev({ country: 'KR', analysis: an({ countries: ['US', 'JP'] }) }))).toEqual([countryName('US'), countryName('JP')])
    expect(relatedCountries(ev({ country: 'KR' }))).toEqual([countryName('KR')])
    expect(relatedCountries(ev({ country: '' }))).toEqual([])
    const a = ev({ id: 'a', published: '2026-11-02T00:00:00Z', analysis: an({ cluster: 'c' }) })
    const b = ev({ id: 'b', published: '2026-11-01T00:00:00Z', analysis: an({ cluster: 'c' }) })
    const c = ev({ id: 'c', category: 'fx', country: 'KR' })
    expect(clusterFlow([a, b, c], a).map((e) => e.id)).toEqual(['b', 'a'])
    expect(clusterFlow([a, c], a)).toEqual([])
    expect(markerEvents([a, c], 'KR').map((e) => e.id)).toEqual(['c'])
  })
  it('과거 반응: 첫 시차의 점추정·90% 구간, 0 포함은 weak(값은 그대로), 없는 지표는 null, n은 범위', () => {
    const band = (m: number, lo: number, hi: number, n: number) => ({ mean: [m, 9], se: [], lo68: [], hi68: [], lo90: [lo, 9], hi90: [hi, 9], n: [n, n], r2: [] })
    const t = { available: true, label: 'x', category: null, main: { kr_fx: band(0.424, 0.1, 0.74, 50), kr_kospi: band(-0.1, -0.5, 0.3, 48), kr_rate3: band(0.02, 0.01, 0.03, 50) } }
    const outs = { kr_fx: { label: '원·달러', unit: 'percent' }, kr_kospi: { label: 'KOSPI', unit: 'percent' }, kr_rate3: { label: '국고채 3년', unit: 'percentage points' }, kr_rate10: { label: '국고채 10년', unit: 'percentage points' } }
    const r = reaction(t, outs)
    expect(r.rows.map((x) => [x.id, x.value, x.band, x.weak])).toEqual([
      ['kr_fx', '+0.42%', '[+0.10, +0.74]', false],
      ['kr_kospi', `${MINUS}0.10%`, `[${MINUS}0.50, +0.30]`, true],
      ['kr_rate3', '+0.0200%p', '[+0.0100, +0.0300]', false], // 작은 값은 넷째 자리까지
      ['kr_rate10', null, null, false],
    ])
    expect(r.n).toBe('48~50')
    expect(reaction({ available: true, label: 'x', category: null }, outs).n).toBe(null)
  })
  it('작은 반응은 0으로 보이지 않게 넷째 자리, 부호 유지', () => {
    const t = { available: true, label: 'x', category: null, main: { a: { mean: [-0.00276], se: [], lo68: [], hi68: [], lo90: [-0.00404], hi90: [-0.00148], n: [9], r2: [] } } }
    const [x] = reaction(t, { a: { label: 'A', unit: 'percentage points' } }).rows
    expect([x.value, x.band, x.weak]).toEqual([`${MINUS}0.0028%p`, `[${MINUS}0.0040, ${MINUS}0.0015]`, false])
  })
  it('창 규칙과 표본 문구', () => {
    expect(windowText('next_day', 1)).toBe('다음 영업일 창: 발표일 종가 → 1영업일 뒤 종가')
    expect(windowText('same_day', 1)).toBe('당일 창: 전 영업일 종가 → 발표일 종가')
    const t = { available: true, label: 'x', category: null, sample: { start: '2000-01', end: '2020-12' }, n_events: { main: 40, all: 50 } }
    expect(sampleText(t)).toBe('2000-01 ~ 2020-12, 사건 40건')
    expect(sampleText({ ...t, method: 'daily' as const })).toBe('2000-01 ~ 2020-12, 40일')
  })
})

describe('지도 보기 주소', () => {
  it('배율/경도/위도 왕복, 소수 둘째 자리, 기본 보기는 생략', () => {
    const q = serializeState({ ...parseState('?tab=issues'), map: { zoom: 2, center: [127.5, 36.2] } })
    expect(q).toBe('?shock_bp=25&view=change&tab=issues&map=2/127.5/36.2')
    expect(parseState(q).map).toEqual({ zoom: 2, center: [127.5, 36.2] })
    expect(fmtMap({ zoom: 1.2345, center: [127.5555, -36.004] })).toBe('1.23/127.56/-36')
    expect(roundView({ zoom: 3.456, center: null })).toEqual({ zoom: 3.46, center: null })
    expect(parseMap('3')).toEqual({ zoom: 3, center: null })
    expect(serializeState({ ...parseState('?tab=issues'), map: DEFAULT_VIEW })).toBe('?shock_bp=25&view=change&tab=issues')
    expect('map' in parseState('?tab=issues')).toBe(false)
  })
  it('범위 밖·모양이 틀린 값은 기본 보기', () => {
    for (const x of ['9/0/0', '0.1/0/0', '2/200/0', '2/0/91', '2/0', 'a/1/2', '2/1/2/3', '2/1e1/2', '', '1']) expect(parseMap(x), x).toBe(null)
    expect('map' in parseState('?map=2/200/0')).toBe(false)
  })
})

describe('타일 그래프·이전 다음 이슈', () => {
  it('시작일: 일별은 90일 전, 월간은 36개월', () => {
    expect(tileStart('2026-11-24')).toBe('2026-08-26')
    expect(tileStart('2026-10')).toBe('2023-11')
  })
  it('낭독 요약', () => {
    expect(seriesSummary('환율', [], '원')).toBe('환율: 표시할 관측이 없다.')
    expect(seriesSummary('금리', [{ period: '2026-11-01', value: 3 }, { period: '2026-11-02', value: 4 }], '%')).toBe(
      '금리 최근 관측 2개: 2026-11-01 3.00%에서 2026-11-02 4.00%까지, 최저 3.00%, 최고 4.00%.')
  })
  it('이전·다음: 양 끝은 null, 목록에 없으면 null', () => {
    const o = [{ id: 'a' }, { id: 'b' }, { id: 'c' }]
    expect(neighbors(o, 'b')).toEqual({ prev: { id: 'a' }, next: { id: 'c' } })
    expect(neighbors(o, 'a')).toEqual({ prev: null, next: { id: 'b' } })
    expect(neighbors(o, 'c')?.next).toBe(null)
    expect(neighbors(o, 'z')).toBe(null)
  })
  it('시간순(오래된 것부터)은 원본을 바꾸지 않는다', () => {
    const e = (id: string, published: string) => ({ id, published }) as IssueEvent
    const xs = [e('b', '2026-11-02T00:00:00Z'), e('a', '2026-11-01T00:00:00Z')]
    expect(chronological(xs).map((x) => x.id)).toEqual(['a', 'b'])
    expect(xs[0].id).toBe('b')
  })
})

describe('일정 cal 키·타일 계열·목록 순서', () => {
  it('cal: calendar 탭에서만 쓰고, 왕복·정규식 거절', () => {
    const s = parseState('?tab=calendar&cal=fed-2026-12')
    expect(s.cal).toBe('fed-2026-12')
    expect(serializeState(s)).toBe('?shock_bp=25&view=change&tab=calendar&cal=fed-2026-12')
    expect(parseState('?tab=calendar&cal=a/b').cal).toBe(null)
    expect(parseState('?tab=calendar&cal=<x>').cal).toBe(null)
    expect(parseState('?tab=issues').cal).toBe(null)
    expect(serializeState({ ...s, tab: 'issues' })).not.toContain('cal=')
  })
  it('타일 계열: 일별 관측이 없으면 월간, 둘 다 없으면 null', () => {
    const x = (last_period: string | null) => ({ last_period })
    expect(tileSeries({ a_d: x('2026-11-25'), a: x('2026-10') }, 'a_d', 'a')).toBe('a_d')
    expect(tileSeries({ a_d: x(null), a: x('2026-10') }, 'a_d', 'a')).toBe('a')
    expect(tileSeries({ a_d: x(null), a: x(null) }, 'a_d', 'a')).toBe(null)
    expect(tileSeries({ a_d: x(null) }, 'a_d', null)).toBe(null)
    expect(tileSeries(undefined, 'a_d', 'a')).toBe(null)
  })
  it('이전·다음 순서: 묶음은 오래된 것부터, 혼자인 것은 그대로', () => {
    const e = (id: string, published: string) => ({ id, published }) as IssueEvent
    const folds = [
      { head: e('h', '2026-11-03T00:00:00Z'), rest: [e('r2', '2026-11-02T00:00:00Z'), e('r1', '2026-11-01T00:00:00Z')] },
      { head: e('solo', '2026-11-00T00:00:00Z'), rest: [] },
    ]
    expect(displayOrder(folds).map((x) => x.id)).toEqual(['r1', 'r2', 'h', 'solo'])
  })
})
