import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, fetchMeta, type Indicator, type IssueEvent, type OosCell, type StabCell, type TargetScore } from './api'
import {
  MINUS, addMonths, autoLine, countExcl, dayAge, excludesZero, fmtBand, fmtChange, fmtLevel, fmtShock, fmtSigned,
  byGroup, indicatorRow, responseUnit, sparkPoints, outcomeExtra, reaction, relatedCountries, sampleText, typeOfIssue, variantCell, windowText,
  countryName, kst, newIssues, newestDaily, parseState, pollDue, relTime, reviewSummary, safeUrl, serializeState, since, isStale,
  neighbors, seriesSummary, tileSeries, tileStart,
  sourceName, lpMark, preTMax, lpCounts,
  benchCells, benchCounts, cwSig, oosCounts, oosStar, oosSummary, span, stabCounts, stabSig, tSig,
  snapShock, sourceList, statusActions, statusName, summarizeCollect, toLevel, typeForCategory, withStatus,
  echoCell, echoCheckLine, echoFeat, echoH, echoPick, echoSize, echoSummary, echoWhen, echoX, parseSize, pct, bigSkill, tMark, ppDiff, plainDiffLine,
} from './lib'

const ISSUE_DEFAULTS = {
  type: null, issue: null, cal: null, esCrisis: false, echoType: null, echoDate: null, echoSize: null, echoK: 10, echoBasis: 'num' as const,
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
    expect(fmtLevel(0.664, '%p')).toBe('0.66%p')
    expect(fmtLevel(120.73, '지수')).toBe('120.7')
    expect(fmtLevel(6_250_000_000, '천달러')).toBe('62,500.0억 달러')
    expect(fmtLevel(2_500_000, '십억원')).toBe('2,500.0조 원')
    expect(responseUnit('percent')).toBe('%')
    expect(responseUnit('points')).toBe('p')
    expect(responseUnit('percentage points')).toBe('%p')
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
  it('지표 탭 주소', () => {
    expect(parseState('?tab=indicators').tab).toBe('indicators')
    expect(serializeState(parseState('?tab=indicators'))).toBe('?shock_bp=25&view=change&tab=indicators')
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

describe('기준 전망 RMSE 비율과 DM 표시', () => {
  const score = {
    ratio: { rw: [1.27, 0.9, 1.1, 2], rw_drift: [1.2, 0.95, 1.3, 1], ar1: [1.3, 0.8, 1.0, 1.5], var: [0.5, 2, 1, 1] },
    dm: { rw: [2, -2, null, 0.1], rw_drift: [1, 3, 1.96, -1], ar1: [1.96, 0, -3, 1.645], var: [-2.5, null, 5, 1.95] },
  } as unknown as TargetScore
  it('best = var을 뺀 세 비율 중 가장 큰 것, dm도 그 모형의 값', () => {
    expect(benchCells(score, 'best')).toEqual([
      { ratio: 1.3, dm: 1.96 }, { ratio: 0.95, dm: 3 }, { ratio: 1.3, dm: 1.96 }, { ratio: 2, dm: 0.1 },
    ])
  })
  it('고른 모형 하나(var 포함)는 그 모형의 비율과 dm, null은 null 그대로', () => {
    expect(benchCells(score, 'ar1').map((x) => x.ratio)).toEqual([1.3, 0.8, 1.0, 1.5])
    expect(benchCells(score, 'var')).toEqual([{ ratio: 0.5, dm: -2.5 }, { ratio: 2, dm: null }, { ratio: 1, dm: 5 }, { ratio: 1, dm: 1.95 }])
  })
  it('best에서 비율이 같으면 앞 모형(rw → rw_drift → ar1)의 dm', () => {
    const tie = {
      ratio: { rw: [1.1, 1.2], rw_drift: [1.1, 1.2], ar1: [1.1, 1.0], var: [1, 1] },
      dm: { rw: [1, 2], rw_drift: [3, 4], ar1: [5, 6], var: [0, 0] },
    } as unknown as TargetScore
    expect(benchCells(tie, 'best')).toEqual([{ ratio: 1.1, dm: 1 }, { ratio: 1.2, dm: 2 }])
  })
  it('dm 배열이 비율보다 짧으면 null', () => {
    const short = {
      ratio: { rw: [1.1, 1.2], rw_drift: [1, 1], ar1: [1, 1], var: [1, 1] },
      dm: { rw: [2], rw_drift: [], ar1: [], var: [] },
    } as unknown as TargetScore
    expect(benchCells(short, 'rw')).toEqual([{ ratio: 1.1, dm: 2 }, { ratio: 1.2, dm: null }])
    expect(benchCells(short, 'best')[1]).toEqual({ ratio: 1.2, dm: null })
  })
  it('조합 수: 정확히 1은 지는 조합도 이기는 조합도 아니고, null dm은 *가 아니다', () => {
    expect(benchCounts(benchCells(score, 'var'))).toEqual({ lose: 1, loseStar: 0, win: 1, winStar: 1, total: 4 })
    expect(benchCounts(benchCells(score, 'best'))).toEqual({ lose: 3, loseStar: 2, win: 1, winStar: 1, total: 4 })
    expect(benchCounts([])).toEqual({ lose: 0, loseStar: 0, win: 0, winStar: 0, total: 0 })
  })
  it('|t| ≥ 1.96에서 *', () => {
    expect(tSig(1.96)).toBe(true)
    expect(tSig(-1.96)).toBe(true)
    expect(tSig(1.9599)).toBe(false)
    expect(tSig(null)).toBe(false)
  })
})

describe('사건 반응의 표본 외 검증·기간별 안정성', () => {
  const cell = (o: Partial<OosCell>) => ({ n: [], ratio: [], cw: [], sign: [], cover68: [], cover90: [], ...o }) as OosCell
  const oos = {
    a: cell({ ratio: [0.9, 1, null, 0.5], cw: [2, 5, 3, 1.645], sign: [0.6, null, 0.5, 0.8], cover68: [0.7, 0.6, null, 0.8], cover90: [0.9, null, null, 1] }),
    b: cell({ ratio: [1.2], cw: [1.7], sign: [0.4], cover68: [0.5], cover90: [0.8] }),
  }
  it('cw는 정확히 1.645면 *가 아니다', () => {
    expect(cwSig(1.645)).toBe(false)
    expect(cwSig(1.6451)).toBe(true)
    expect(cwSig(null)).toBe(false)
  })
  it('oosStar: 비율 < 1이고 cw > 1.645일 때만', () => {
    expect(oosStar(1.001, 2.0)).toBe(false)
    expect(oosStar(1, 5)).toBe(false)
    expect(oosStar(0.99, 1.645)).toBe(false)
    expect(oosStar(0.99, 1.646)).toBe(true)
    expect(oosStar(null, 5)).toBe(false)
    expect(oosStar(0.5, null)).toBe(false)
  })
  it('oosCounts: 비율 < 1인 조합, 그중 *, 계산된 조합(비율 null 제외)', () => {
    expect(oosCounts(oos)).toEqual({ better: 2, star: 1, total: 4 })
    expect(oosCounts({})).toEqual({ better: 0, star: 0, total: 0 })
  })
  it('oosSummary: 중앙값(짝수는 가운데 두 값의 평균), 평균, null 제외, 빈 입력은 null', () => {
    const s = oosSummary(oos)
    expect(s.sign).toBeCloseTo(0.55, 12)
    expect(s.cover68).toBeCloseTo(0.65, 12)
    expect(s.cover90).toBeCloseTo(0.9, 12)
    expect(oosSummary({ a: cell({ sign: [0.9, 0.3, 0.5] }) }).sign).toBe(0.5)
    expect(oosSummary({})).toEqual({ sign: null, cover68: null, cover90: null })
    expect(oosSummary({ a: cell({ sign: [null] }) }).sign).toBeNull()
  })
  const stab = (diff: (number | null)[], se: (number | null)[]) => ({ n_before: [], n_after: [], before: [], after: [], diff, se }) as StabCell
  it('stabSig: |diff/se| ≥ 1.96이 *, se가 0이거나 값이 없으면 아니다', () => {
    expect(stabSig(1.96, 1)).toBe(true)
    expect(stabSig(-1.96, 1)).toBe(true)
    expect(stabSig(1.95, 1)).toBe(false)
    expect(stabSig(1, 0)).toBe(false)
    expect(stabSig(null, 1)).toBe(false)
    expect(stabSig(1, null)).toBe(false)
  })
  it('stabCounts: * 조합과 계산된 조합(diff·se가 모두 있는 조합), 빈 입력', () => {
    expect(stabCounts({ a: stab([1.96, -1.96, 0.5, null, 1, 2], [1, 1, 1, 1, 0, null]), b: stab([3], [1]) })).toEqual({ star: 3, total: 5 })
    expect(stabCounts({})).toEqual({ star: 0, total: 0 })
  })
  it('span: 범위, 같으면 하나, null 제외, 비면 null', () => {
    expect(span([88, 118, null, 100])).toBe('88~118')
    expect(span([5, 5])).toBe('5')
    expect(span([null])).toBeNull()
    expect(span([])).toBeNull()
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
  it('type·issue·es_cmp 왕복, 기본값은 URL에 쓰지 않는다', () => {
    const s = { ...parseState(''), tab: 'issues' as const, type: 'energy', issue: '0123456789abcdef', esCrisis: true }
    const q = serializeState(s)
    expect(q).toBe('?shock_bp=25&view=change&tab=issues&type=energy&issue=0123456789abcdef&es_cmp=with_crisis')
    expect(parseState(q)).toEqual(s)
    expect(serializeState(parseState('?tab=issues'))).toBe('?shock_bp=25&view=change&tab=issues')
  })
  it('id 모양이 아닌 값은 버리고, 옛 링크의 필터·pick·map 키는 무시되어 주소에서 사라진다', () => {
    const s = parseState('?type=<b>&issue=<i>&es_cmp=1')
    expect([s.type, s.issue, s.esCrisis]).toEqual([null, null, false])
    const old = parseState('?tab=issues&cat=us_mp&kind=decision&src=news&kr=1&sort=imp&status=approved&pick=us_mp:US&map=2/127/37')
    for (const k of ['cat', 'kind', 'src', 'kr', 'sort', 'status', 'pick', 'map']) expect(k in old, k).toBe(false)
    expect(serializeState(old)).toBe('?shock_bp=25&view=change&tab=issues')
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
  categories: [], countries: [], direction: null, direction_label: null, tone: null, korea: 0, importance: 0, matched: [], ...o,
})

describe('새 이슈', () => {
  it('보이는 목록에 없는 id만', () => {
    const evs = ['1', '2', '3', '4'].map((id) => ev({ id }))
    expect(newIssues(evs.slice(0, 2), evs).map((e) => e.id)).toEqual(['3', '4'])
    expect(newIssues(evs, evs)).toEqual([])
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
  it('간격·마지막(얼마 전)·다음·시장 데이터, 꺼져 있거나 없으면 null', () => {
    const a = { enabled: true, interval_min: 10, last: '2026-11-25T07:32:00Z', next: '2026-11-25T07:42:00Z' }
    expect(autoLine(a, now)).toBe('자동 수집 10분마다 · 마지막 16:32 (3분 전) · 다음 16:42')
    expect(autoLine({ ...a, market_last: '2026-11-25T07:00:00Z' }, now)).toBe('자동 수집 10분마다 · 마지막 16:32 (3분 전) · 다음 16:42 · 시장 데이터 16:00')
    expect(autoLine({ ...a, last: null, next: null }, now)).toBe('자동 수집 10분마다 · 마지막 기록 없음')
    expect(autoLine({ ...a, enabled: false }, now)).toBe(null)
    expect(autoLine(undefined, now)).toBe(null)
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
  it('90% 구간이 0을 벗어난 조합만 센다, 조합을 고를 수 있다', () => {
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
    expect(r.lines.map((l) => `${l.label}: ${l.text}`)).toEqual(['미 연준: 새 2건(정책 결정 1건) · 수집 20건', '유럽중앙은행: 오류: timeout', 'boj: 새 0건 · 수집 0건'])
    expect(summarizeCollect({ ok: false, sources: [] }, String).head).toBe('새 이슈 0건 (수집기가 실패를 알렸다)')
  })
})

describe('검토 반영 요약', () => {
  it('셋 다 비거나 키가 없으면 null', () => {
    expect(reviewSummary(undefined)).toBe(null)
    expect(reviewSummary({ excluded: [], added: [], unmatched: [] })).toBe(null)
    expect(reviewSummary({ excluded: ['2025-04-02'], unmatched: ['2025-01-29', '2025-03-19'] })).toBe('검토 반영: 제외 1건, 추가 0건, 크기 데이터가 없어 반영하지 못한 승인 2건')
  })
  it('상태 이름은 API labels.status 우선', () => {
    expect(statusName({ auto: '자동 분류' }, 'auto')).toBe('자동 분류')
    expect(statusName(undefined, 'rejected')).toBe('기각')
    expect(statusName({}, 'odd')).toBe('odd')
  })
})

describe('출처 이름', () => {
  it('API 이름, 없으면 id', () => {
    expect(sourceName({ fed: '미 연준' }, 'fed')).toBe('미 연준')
    expect(sourceName({ fed: '미 연준' }, 'ecb')).toBe('ecb')
    expect(sourceName(null, 'ecb')).toBe('ecb')
    expect(sourceName(undefined, 'ecb')).toBe('ecb')
  })
})

describe('탭 URL', () => {
  it('옛 링크 tab=llm은 기본 탭으로 열리고 주소에서 바뀐다', () => {
    expect(parseState('?tab=llm').tab).toBe('scenario')
    expect(serializeState(parseState('?tab=llm'))).toBe('?shock_bp=25&view=change&tab=scenario')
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
  it('관련 국가: analysis.countries, 없으면 country, 빈 값이면 없음', () => {
    expect(relatedCountries(ev({ country: 'KR', analysis: an({ countries: ['US', 'JP'] }) }))).toEqual([countryName('US'), countryName('JP')])
    expect(relatedCountries(ev({ country: 'KR' }))).toEqual([countryName('KR')])
    expect(relatedCountries(ev({ country: '' }))).toEqual([])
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
  it('경제주체별 분류: groups 순서, 분류 안은 결과 순서, 모르는 분류는 이름 없는 마지막, groups가 없으면 하나', () => {
    const o = (group?: string) => ({ label: 'L', unit: 'percent', group })
    const outs = { a: o('firm'), b: o('household'), c: o('firm'), d: o('?'), e: o() }
    const groups = { household: { label: '가계', note: 'n1' }, firm: { label: '기업', note: 'n2' }, people: { label: '국민', note: '' } }
    expect(byGroup(outs, groups).map((g) => [g.key, g.label, g.ids])).toEqual([['household', '가계', ['b']], ['firm', '기업', ['a', 'c']], ['', '', ['d', 'e']]])
    expect(byGroup(outs, groups, ['c', 'a']).map((g) => g.ids)).toEqual([['c', 'a']])
    expect(byGroup(outs, undefined).map((g) => g.ids)).toEqual([['a', 'b', 'c', 'd', 'e']])
  })
  it('과거 반응 분류: 경제주체별 행, 없는 지표는 데이터 없음, 작은 값은 넷째 자리', () => {
    const band = (m: number, lo: number, hi: number) => ({ mean: [m], se: [], lo68: [], hi68: [], lo90: [lo], hi90: [hi], n: [90], r2: [] })
    const outs = {
      cd: { label: 'CD', unit: 'percentage points', group: 'household' }, fx: { label: '원/달러', unit: 'percent', group: 'market' },
      cny: { label: '원/위안', unit: 'percent', group: 'market' }, flow: { label: '순매수', unit: 'percent', group: 'market' },
    }
    const groups = { household: { label: '가계', note: '' }, firm: { label: '기업', note: '' }, market: { label: '시장', note: '' } }
    const t = { available: true, label: 'x', category: null, main: { cd: band(0.5, 0.2, 0.8), fx: band(0.3, 0.1, 0.5), flow: band(0.02, 0.01, 0.03) } }
    const r = reaction(t, outs, groups)
    expect(r.groups.map((g) => [g.label, g.rows.map((x) => [x.id, x.value])])).toEqual([
      ['가계', [['cd', '+0.50%p']]],
      ['시장', [['fx', '+0.30%'], ['cny', null], ['flow', '+0.0200%']]],
    ])
    expect(reaction(t, outs).groups.length).toBe(1)
  })
  it('결과 이름 밑 글: 표본보다 늦게 시작할 때만 시작월, 그리고 note', () => {
    expect(outcomeExtra({ label: 'x', unit: 'percent', start: '2014-12-01', note: '환율' }, '2000-01')).toBe('2014-12부터 · 환율')
    expect(outcomeExtra({ label: 'x', unit: 'percent', start: '2000-01-03', note: '' }, '2000-01')).toBe('')
    expect(outcomeExtra({ label: 'x', unit: 'percent' }, '2000-01')).toBe('')
  })
  it('from이 날짜여도 월로 비교', () => {
    expect(outcomeExtra({ label: 'x', unit: 'percent', start: '2000-01-01' }, '2000-01-04')).toBe('')
    expect(outcomeExtra({ label: 'x', unit: 'percent', start: '2000-02-01' }, '2000-01-04')).toBe('2000-02부터')
  })
  it('윈도우 규칙과 표본 문구', () => {
    expect(windowText('next_day', 1)).toBe('다음 영업일 윈도우: 발표일 종가 → 1영업일 뒤 종가')
    expect(windowText('same_day', 1)).toBe('당일 윈도우: 전 영업일 종가 → 발표일 종가')
    const t = { available: true, label: 'x', category: null, sample: { start: '2000-01', end: '2020-12' }, n_events: { main: 40, all: 50 } }
    expect(sampleText(t)).toBe('2000-01 ~ 2020-12, 사건 40건')
    expect(sampleText({ ...t, method: 'daily' as const })).toBe('2000-01 ~ 2020-12, 40일')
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
})

describe('일정 cal 키·타일 계열', () => {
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
})

describe('계열 비교표 셀 variantCell', () => {
  const vb = { mean: [1.41, -0.05], se: [0.28, 0.02], lo68: [], hi68: [], lo90: [0.95, -0.09], hi90: [1.87, 0.01], n: [208, 208], r2: [0, 0] }
  it('계열 비교 셀: 양수, 2자리, 90% 구간이 0을 벗어나면 별표', () => {
    expect(variantCell(vb, 0, 'percent')).toEqual({ text: '+1.41% (0.28)', star: true })
  })
  it('계열 비교 셀: 작은 값은 4자리, 구간이 0을 포함하면 별표 없음, 음수 부호', () => {
    expect(variantCell(vb, 1, 'pp')).toEqual({ text: `${MINUS}0.0500%p (0.0200)`, star: false })
  })
  it('계열 비교 셀: band나 그 시차 값이 없으면 null', () => {
    expect(variantCell(undefined, 0, 'percent')).toBeNull()
    expect(variantCell(vb, 5, 'percent')).toBeNull()
  })
})

describe('월간 반응 표시', () => {
  it('lpMark: ** · * · 빈칸, target은 *까지, se 0·값 없음은 빈칸', () => {
    expect(lpMark(3.1, 1, 2.935)).toBe('**')
    expect(lpMark(2, 1, 2.935)).toBe('*')
    expect(lpMark(1.9, 1, 2.935)).toBe('')
    expect(lpMark(-3.5, 1, 2.935)).toBe('**')
    expect(lpMark(5, 1, 2.935, true)).toBe('*')
    expect(lpMark(5, 0, 2.935)).toBe('')
    expect(lpMark(undefined, 1, 2.935)).toBe('')
  })
  it('preTMax: 절댓값이 가장 큰 값(부호 유지), 비면 null', () => {
    expect(preTMax([2.3, -2.5, 1.9])).toBe(-2.5)
    expect(preTMax([])).toBeNull()
    expect(preTMax(undefined)).toBeNull()
  })
  it('lpCounts: target 제외, 표 시차 조합만, ** 와 * 따로', () => {
    const bands = {
      t: { mean: [9, 9], se: [1, 1] },
      a: { mean: [3, 2, 0.5], se: [1, 1, 1] },
      b: { mean: [4, 0, 2.1], se: [1, 0, 1] },
    }
    expect(lpCounts(bands, 't', [0, 1, 2], 2.935)).toEqual({ two: 2, one: 2 })
    expect(lpCounts(bands, 't', [1], 2.935)).toEqual({ two: 0, one: 1 })
  })
})

describe('지표 탭 표 도우미', () => {
  const ind = (p: Partial<Indicator>): Indicator => ({
    id: 'x', group: 'people', label: 'X', unit: '지수', transform: 'level', freq: 'M', source: 'ecos',
    start: null, end: null, n: 0, first_seen: null, release: null, recent: [], ...p,
  })
  const run = (n: number, f: (i: number) => number): [string, number][] => Array.from({ length: n }, (_, i) => [addMonths('2025-11', i), f(i)])
  it('수집 전이면 null', () => {
    expect(indicatorRow(ind({}))).toBe(null)
  })
  it('log 변환은 % 변화율, 월은 12칸 전과 비교', () => {
    const r = indicatorRow(ind({ transform: 'log', unit: '천달러', recent: run(13, (i) => 1e7 * (100 + i)) }))
    expect(r).toEqual({ period: '2026-11', value: '11,200.0억 달러', prev: '+0.90%', yoy: '+12.00%' })
  })
  it('level은 차이: %는 %p, 지수는 p. 12칸 전이 없으면 1년 전 대비 없음', () => {
    expect(indicatorRow(ind({ unit: '%', recent: [['2026-10', 3.5], ['2026-11', 3.25]] }))).toEqual({ period: '2026-11', value: '3.25%', prev: `${MINUS}0.25%p`, yoy: null })
    expect(indicatorRow(ind({ recent: [['2026-10', 90], ['2026-11', 90.5]] }))?.prev).toBe('+0.50p')
    expect(indicatorRow(ind({ unit: '%p', recent: [['2026-10', 0.5], ['2026-11', 0.7]] }))?.prev).toBe('+0.20%p')
  })
  it('분기는 4칸 전, 일별은 1년 전 대비 없음, 처음 값만 있으면 직전 대비 없음', () => {
    const q = indicatorRow(ind({ freq: 'Q', transform: 'log', unit: '십억원', recent: [['2025-Q3', 1e5], ['2025-Q4', 101e3], ['2026-Q1', 102e3], ['2026-Q2', 103e3], ['2026-Q3', 105e3]] }))
    expect(q).toEqual({ period: '2026-Q3', value: '105.0조 원', prev: '+1.94%', yoy: '+5.00%' })
    const d = indicatorRow(ind({ freq: 'D', recent: run(300, (i) => i + 1) }))
    expect(d?.yoy).toBe(null)
    expect(indicatorRow(ind({ recent: [['2026-11', 5]] }))).toMatchObject({ prev: null, yoy: null })
  })
  it('log인데 값이 0 이하면 변화율 없음', () => {
    expect(indicatorRow(ind({ transform: 'log', recent: [['2026-10', 0], ['2026-11', 5]] }))?.prev).toBe(null)
  })
  it('스파크라인 점: 위가 큰 값, 점이 둘보다 적으면 빈 글자, 변화가 없으면 가운데 가로선', () => {
    expect(sparkPoints([1, 3, 2], 100, 20)).toBe('0.0,20.0 50.0,0.0 100.0,10.0')
    expect(sparkPoints([5], 100, 20)).toBe('')
    expect(sparkPoints([], 100, 20)).toBe('')
    expect(sparkPoints([4, 4, 4], 100, 20)).toBe('0.0,10.0 50.0,10.0 100.0,10.0')
  })
})

describe('유사 사건 탭 URL 상태', () => {
  it('et·ed·es·ek 왕복, 기본값은 주소에서 뺀다', () => {
    const s = { ...parseState(''), tab: 'echo' as const, echoType: 'energy', echoDate: 'now', echoSize: -2.5, echoK: 20, echoBasis: 'text' as const }
    const q = serializeState(s)
    expect(q).toBe('?shock_bp=25&view=change&tab=echo&et=energy&ed=now&es=-2.5&ek=20&eb=text')
    expect(parseState(q)).toEqual(s)
    expect(serializeState(parseState('?tab=echo&et=us_mp&ek=10'))).toBe('?shock_bp=25&view=change&tab=echo')
  })
  it('잘못된 값은 기본값으로, 크기는 ±1000으로 맞춘다', () => {
    expect(parseState('?eb=Text').echoBasis).toBe('num')
    const s = parseState('?tab=echo&et=<b>&ed=어제&es=abc&ek=7')
    expect([s.echoType, s.echoDate, s.echoSize, s.echoK]).toEqual([null, null, null, 10])
    expect(parseState('?es=5000').echoSize).toBe(1000)
    expect(parseState('?es=').echoSize).toBe(null)
    expect(parseState('?ed=2026-09-16').echoDate).toBe('2026-09-16')
  })
  it('다른 탭 주소에는 유사 사건 값을 쓰지 않는다', () => {
    expect(serializeState({ ...parseState(''), tab: 'issues', echoType: 'energy' })).toBe('?shock_bp=25&view=change&tab=issues')
  })
  it('크기는 날짜가 now일 때만 주소에 쓴다', () => {
    const s = { ...parseState(''), tab: 'echo' as const, echoSize: 2, echoDate: '2020-03-03' }
    expect(serializeState(s)).toBe('?shock_bp=25&view=change&tab=echo&ed=2020-03-03')
  })
  it('크기 입력: 비면 null, 범위 밖은 끝값, -0은 0', () => {
    expect([parseSize(''), parseSize(' '), parseSize('x'), parseSize('0.05'), parseSize('-9999')]).toEqual([null, null, null, 0.05, -1000])
    expect(Object.is(parseSize('-0'), -0)).toBe(false)
  })
})

describe('유사 사건 화면 값', () => {
  const types = { us_mp: { events: [{ date: '2019-07-31' }, { date: '2020-03-03' }] }, trade: { events: [] as { date: string }[] } }
  it('유형·날짜가 없거나 meta에 없으면 기본값(us_mp, 그 유형의 가장 최근 사건)', () => {
    expect(echoPick(types, null, null)).toEqual({ type: 'us_mp', date: '2020-03-03' })
    expect(echoPick(types, 'zzz', '2019-07-31')).toEqual({ type: 'us_mp', date: '2019-07-31' })
    expect(echoPick(types, 'us_mp', '1999-01-01').date).toBe('2020-03-03')
    expect(echoPick(types, 'us_mp', 'now').date).toBe('now')
    expect(echoPick(types, 'trade', null)).toEqual({ type: 'trade', date: 'now' }) // 사건이 없으면 지금 기준
  })
  it('x축: 시작점을 앞에 붙이고 음수는 진짜 빼기 기호', () => {
    expect(echoX([1, 2, 5], 0)).toEqual(['0', '1', '2', '5'])
    expect(echoX([0, 1, 3], -1)).toEqual([MINUS + '1', '0', '1', '3'])
  })
  it('시계 이름', () => {
    expect([echoH('daily', 5), echoH('monthly', 0), echoH('monthly', 6), echoH('quarterly', 0), echoH('quarterly', 4)]).toEqual(['5영업일', '당월', '6개월', '당분기', '4분기'])
  })
  it('크기·국면 값 서식', () => {
    expect(echoSize(0.03, '%p')).toBe('+0.0300%p')
    expect(echoSize(-1.5, '%')).toBe(MINUS + '1.50%')
    expect(echoSize(null, '%p')).toBe('—')
    expect(echoSize(0.5, null)).toBe('—')
    expect(echoFeat(-1.234, '%')).toBe(MINUS + '1.23%')
    expect(echoFeat(3.5, '%')).toBe('3.50%')
    expect(echoFeat(null, '%')).toBe('—')
    expect(echoFeat(-0.001, '%')).toBe('0.00%') // −0.00 금지
    expect(echoSize(0.5, '%p', 4)).toBe('+0.5000%p')
    expect([echoWhen('monthly', 0), echoWhen('monthly', 3), echoWhen('quarterly', 0), echoWhen('daily', 1)]).toEqual(['당월', '3개월 뒤', '당분기', '1영업일 뒤'])
  })
  const sum = { n: [10, 0], median: [0.1234, null], min: [-0.5, null], max: [0.9, null], up: [6, 0] }
  it('요약 표 셀과 차트 낭독 문장', () => {
    expect(echoCell(sum, 0, '%')).toEqual({ est: '+0.12%', band: `[${MINUS}0.50, +0.90]`, up: '오른 사건 6/10' })
    expect(echoCell(sum, 1, '%')).toBe(null)
    expect(echoSummary('원/달러 환율', '%', '1영업일 뒤', sum, 0)).toBe('원/달러 환율: 값이 있는 유사 사건 10개 가운데 1영업일 뒤까지 오른 사건 6개, 중앙값 +0.12%.')
    expect(echoSummary('원/달러 환율', '%', '20영업일 뒤', sum, 1)).toBe('원/달러 환율: 20영업일 뒤에 값이 있는 유사 사건이 없다.')
  })
  it('표본 외 검증 결과 문장: 조합이 없으면 null, 값이 없으면 —', () => {
    expect(echoCheckLine('KOSPI', 1, undefined)).toBe(null)
    expect(echoCheckLine('KOSPI', 1, { n: 190, ratio_zero: 1.024, ratio_all: 0.99, cover: 0.8, rank: 0.2 }))
      .toBe("KOSPI 1영업일: 유사 사건 최소~최대 범위 안에 실현값이 든 비율 80%, 유사 사건 평균의 제곱오차는 무변화 예측의 1.02배(과거 사건 190건).")
    expect(echoCheckLine('KOSPI', 1, { n: 190, ratio_zero: 1, ratio_all: 1, cover: 0.8, cover_exp: 0.82, rank: null })).toContain('비율 80%(유사 사건과 같은 분포라면 약 82%), ')
    expect(echoCheckLine('KOSPI', 1, { n: 5, ratio_zero: null, ratio_all: null, cover: null, rank: null })).toContain('비율 —, 유사 사건 평균의 제곱오차는 무변화 예측의 —(')
  })
})

describe('큰 폭 변동 수치', () => {
  it('퍼센트와 브라이어 점수 감소율: 값이 없거나 기준이 0이면 없음', () => {
    expect(pct(0.256)).toBe('26%')
    expect(pct(null)).toBe('—')
    expect(bigSkill(0.18, 0.2)).toBeCloseTo(0.1, 10)
    expect(bigSkill(0.18, 0)).toBe(null)
    expect(bigSkill(null, 0.2)).toBe(null)
  })
})

describe('전체 관측일 대비 표시', () => {
  it('t에 별표: 한쪽은 t ≤ −t*, 양쪽은 |t| ≥ t*', () => {
    expect(tMark(-2.5, 1.96)).toBe(`${MINUS}2.50*`)
    expect(tMark(2.5, 1.96)).toBe('+2.50')
    expect(tMark(2.5, 1.96, true)).toBe('+2.50*')
    expect(tMark(-1.0, 1.96, true)).toBe(`${MINUS}1.00`)
    expect(tMark(null, 1.96)).toBe('—')
  })
  it('비율 차이는 %p, 없으면 —', () => {
    expect(ppDiff(0.032)).toBe('+3.2%p')
    expect(ppDiff(-0.05)).toBe(`${MINUS}5.0%p`)
    expect(ppDiff(undefined)).toBe('—')
  })
  it('사건 후가 달랐다는 말은 ev_diff가 참일 때만', () => {
    expect(plainDiffLine(true)).toBe('이 유형은 과거에 사건 후가 전체 관측일과 유의하게 달랐다')
    expect(plainDiffLine(false)).toBe('')
    expect(plainDiffLine(undefined)).toBe('')
  })
})
