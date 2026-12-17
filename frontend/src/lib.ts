// 순수 함수: 단위 변환, 숫자 형식, URL 상태, 구간 판정, 기준모형 비율, 이슈 묶기
import type { Auto, Bench, CollectResult, EchoCell, EchoSummary, Freq, Groups, Indicator, IssueEvent, OosCell, Outcome, StabCell, Status, TargetScore, TypeBand, TypeStudy } from './api'

export const MINUS = '−'
export const UVICORN = 'cd backend && .venv/bin/uvicorn kecho.api:app --port 8000'

// 화면 상태 중 URL에 담는 것
export type View = 'change' | 'level'
export type Tab = 'scenario' | 'validation' | 'issues' | 'calendar' | 'indicators' | 'echo'
export const COMPARISONS = ['recursive', 'with_crisis', 'pre2020'] as const
export type Cmp = (typeof COMPARISONS)[number]
export const CMP_LABEL: Record<Cmp, string> = { recursive: '재귀 식별', with_crisis: '위기 구간 포함', pre2020: '2019년까지 표본' }

// 시나리오 탭 차트·표의 변수(순서 그대로)
export const GRID = ['kr_fx', 'kr_rate', 'kr_cpi', 'kr_cons', 'kr_inv', 'us_rate']
/** 상단 지표 타일: [이름, 일별 id, 일별이 없을 때 쓰는 월간 id] */
export const TILES: [string, string, string | null][] = [
  ['미국 연방기금 실효금리', 'us_ffr_d', 'us_ffr'],
  ['미국 국채 2년', 'us_rate_d', 'us_rate'],
  ['한국은행 기준금리', 'kr_base_d', 'kr_base'],
  ['원·달러 환율', 'kr_fx_d', 'kr_fx'],
  ['국고채 3년', 'kr_rate3_d', 'kr_rate'],
  ['KOSPI', 'kr_kospi_d', null],
]
export interface UrlState {
  shock: number
  v: string | null
  view: View
  tab: Tab
  cmp: Cmp[]
  type: string | null // 이슈 탭 '유형별 과거 반응'에서 고른 유형
  cal: string | null // 일정 탭에서 고른 일정 id
  issue: string | null // 이슈 탭 상세로 연 이슈 id(유형과 별개)
  esCrisis: boolean // 시나리오 탭 일별 사건 연구에 위기 구간 포함 추정 겹치기
  // 유사 사건 탭(et·ed·es·ek·eb). null = 기본값(유형 us_mp, 그 유형의 가장 최근 사건, 크기 없음), 주소에서 뺀다
  echoType: string | null
  echoDate: string | null // 'now' 또는 'YYYY-MM-DD'
  echoSize: number | null // 날짜가 now일 때만 쓴다
  echoK: number // 5·10·20
  echoBasis: 'num' | 'text' // eb. 검색 기준: 수치(크기·국면) 또는 텍스트(공식 발표문). 기본 num은 주소에서 뺀다
}

export const ECHO_TYPES = ['us_mp', 'eu_mp', 'jp_mp', 'kr_mp', 'energy', 'trade']
export const ECHO_K = 10
const ECHO_DATE = /^(now|\d{4}-\d{2}-\d{2})$/
const SIZE_MAX = 1000 // API가 받는 크기 범위

/** 크기 입력 글자 → 수. 비었거나 숫자가 아니면 null(국면만으로 찾는다), 범위 밖은 끝값으로 */
export function parseSize(text: string): number | null {
  const x = text.trim() === '' ? NaN : Number(text)
  return Number.isFinite(x) ? Math.min(SIZE_MAX, Math.max(-SIZE_MAX, x)) || 0 : null // || 0: -0 제거
}

export const SHOCK_MIN = -100
export const SHOCK_MAX = 100
export const SHOCK_STEP = 5
export const DEFAULT_SHOCK = 25

/** 슬라이더가 표현할 수 있는 값으로: 범위 안, 5bp 단위. 숫자가 아니면 기본값 */
export function snapShock(x: number): number {
  if (!Number.isFinite(x)) return DEFAULT_SHOCK
  const c = Math.min(SHOCK_MAX, Math.max(SHOCK_MIN, x))
  return Math.round(c / SHOCK_STEP) * SHOCK_STEP || 0 // -0 제거
}

export function parseState(search: string): UrlState {
  const q = new URLSearchParams(search)
  const raw = q.get('shock_bp')
  const v = q.get('v')
  const cmp = (q.get('cmp') ?? '').split(',')
  const tab = q.get('tab')
  return {
    shock: raw === null || raw.trim() === '' ? DEFAULT_SHOCK : snapShock(Number(raw)),
    v: v?.trim() || null, // 형식 검사는 API가 한다(틀리면 422를 화면에 보여 준다)
    view: q.get('view') === 'level' ? 'level' : 'change',
    tab: tab === 'validation' || tab === 'issues' || tab === 'calendar' || tab === 'indicators' || tab === 'echo' ? tab : 'scenario',
    cmp: COMPARISONS.filter((c) => cmp.includes(c)),
    type: ID.test(q.get('type') ?? '') ? q.get('type') : null,
    issue: ID.test(q.get('issue') ?? '') ? q.get('issue') : null,
    cal: ID.test(q.get('cal') ?? '') ? q.get('cal') : null,
    esCrisis: q.get('es_cmp') === 'with_crisis',
    echoType: ID.test(q.get('et') ?? '') && q.get('et') !== 'us_mp' ? q.get('et') : null,
    echoDate: ECHO_DATE.test(q.get('ed') ?? '') ? q.get('ed') : null,
    echoSize: parseSize(q.get('es') ?? ''),
    echoK: [5, 20].includes(Number(q.get('ek'))) ? Number(q.get('ek')) : ECHO_K,
    echoBasis: q.get('eb') === 'text' ? 'text' : 'num',
  }
}

// 유형·이슈 id는 API가 정한다. URL에는 이 모양만 받는다(인코딩 없이 그대로 쓸 수 있는 글자)
const ID = /^[\w-]{1,40}$/

/** 직접 이어 붙인다(쉼표가 %2C로 바뀌지 않게). 자유 입력은 v뿐이라 v만 인코딩 */
export function serializeState(s: UrlState): string {
  const parts = [`shock_bp=${s.shock}`]
  if (s.v) parts.push(`v=${encodeURIComponent(s.v)}`)
  parts.push(`view=${s.view}`, `tab=${s.tab}`)
  if (s.cmp.length) parts.push(`cmp=${s.cmp.join(',')}`)
  if (s.type) parts.push(`type=${s.type}`)
  if (s.issue) parts.push(`issue=${s.issue}`)
  if (s.cal && s.tab === 'calendar') parts.push(`cal=${s.cal}`)
  if (s.esCrisis) parts.push('es_cmp=with_crisis')
  if (s.tab === 'echo') {
    if (s.echoType) parts.push(`et=${s.echoType}`)
    if (s.echoDate) parts.push(`ed=${s.echoDate}`)
    if (s.echoSize !== null && s.echoDate === 'now') parts.push(`es=${s.echoSize}`)
    if (s.echoK !== ECHO_K) parts.push(`ek=${s.echoK}`)
    if (s.echoBasis === 'text') parts.push('eb=text')
  }
  return '?' + parts.join('&')
}

/** 모형 단위 → 원자료 단위. log 변수는 100·ln(수준)으로 저장돼 있다 */
export function toLevel(x: number, transform: 'log' | 'level'): number {
  return transform === 'log' ? Math.exp(x / 100) : x
}

/** 부호 붙인 소수 둘째 자리. 반올림해서 0이면 부호 없이 0.00 */
export function fmtSigned(x: number, digits = 2): string {
  const r = Number(x.toFixed(digits))
  if (r === 0) return (0).toFixed(digits)
  return (r > 0 ? '+' : MINUS) + Math.abs(r).toFixed(digits)
}

export const fmtBand = (lo: number, hi: number, d = 2) => `[${fmtSigned(lo, d)}, ${fmtSigned(hi, d)}]`
export const fmtShock = (bp: number) => (bp === 0 ? '0' : fmtSigned(bp, 0)) + 'bp'
export const responseUnit = (unit: string) => (unit === 'percent' ? '%' : unit === 'points' ? 'p' : '%p')

const nf = (d: number) => new Intl.NumberFormat('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d })
const NF = [nf(0), nf(1), nf(2)]

/** 원자료 값 형식(시리즈 단위별): 금리 2자리 %, 환율 천 단위 구분 2자리 원, 지수 1자리, 천달러는 억 달러, 십억원은 조 원 */
export function fmtLevel(x: number, unit: string): string {
  if (unit === '%') return NF[2].format(x) + '%'
  if (unit === '%p') return NF[2].format(x) + '%p'
  if (unit === '원') return NF[2].format(x) + '원'
  if (unit === '지수') return NF[1].format(x)
  if (unit === '천달러') return NF[1].format(x / 1e5) + '억 달러'
  if (unit === '십억원') return NF[1].format(x / 1e3) + '조 원'
  return NF[2].format(x)
}

export const fmtNum = (x: number, d: number) => NF[d]?.format(x) ?? x.toFixed(d)

/** 직전 관측 대비 변화: 금리(%)는 %p 차이, 그 밖(환율·지수)은 % 변화율. text = 화면, sr = 낭독용 말. 값이 없으면 null */
export function fmtChange(last: number | null | undefined, prev: number | null | undefined, unit: string): { text: string; sr: string } | null {
  if (last == null || prev == null || !Number.isFinite(last) || !Number.isFinite(prev)) return null
  const pp = unit === '%'
  if (!pp && prev === 0) return null
  const d = pp ? last - prev : (last / prev - 1) * 100
  const u = pp ? '%p' : '%'
  const r = Number(d.toFixed(2))
  return { text: fmtSigned(d) + u, sr: r === 0 ? '변동 없음' : `${Math.abs(r).toFixed(2)}${u} ${r > 0 ? '상승' : '하락'}` }
}

/** 지표 변화 한 셀: log 변환은 % 변화율, level은 차이(단위 %는 %p, 지수는 p, 그 밖은 단위 그대로). 비교 값이 없거나 log인데 0 이하면 null */
function indChange(x: Indicator, last: number, base: number | undefined): string | null {
  if (base === undefined || (x.transform === 'log' && (base <= 0 || last <= 0))) return null
  if (x.transform === 'log') return fmtSigned((last / base - 1) * 100) + '%'
  return fmtSigned(last - base) + (x.unit === '%' ? '%p' : x.unit === '지수' ? 'p' : x.unit)
}

/** 지표 표의 한 줄: 최근 값과 그 기간, 직전 대비, 1년 전 대비(월 12칸·분기 4칸 전, 일별은 없음). 관측이 없으면 null */
export function indicatorRow(x: Indicator) {
  const r = x.recent
  if (!r.length) return null
  const [period, last] = r[r.length - 1]
  const ago = (k: number) => r[r.length - 1 - k]?.[1]
  const year = x.freq === 'M' ? 12 : x.freq === 'Q' ? 4 : 0
  return { period, value: fmtLevel(last, x.unit), prev: indChange(x, last, ago(1)), yoy: year ? indChange(x, last, ago(year)) : null }
}

/** 스파크라인 polyline의 points(0~w, 0~h 상자, 위가 큰 값). 점이 둘보다 적으면 빈 글자, 변화가 없으면 가운데 가로선 */
export function sparkPoints(vs: number[], w: number, h: number): string {
  if (vs.length < 2) return ''
  const lo = Math.min(...vs), range = Math.max(...vs) - lo
  return vs.map((v, i) => `${((i / (vs.length - 1)) * w).toFixed(1)},${(range ? h - ((v - lo) / range) * h : h / 2).toFixed(1)}`).join(' ')
}

/** 타일들의 일별 관측 중 가장 최근 날짜('YYYY-MM-DD'). 없으면 null */
export const newestDaily = (series: Record<string, { last_period: string | null }> | undefined) =>
  TILES.map(([, d]) => series?.[d]?.last_period ?? '').filter((p) => p.length === 10).sort().pop() ?? null

/** 관측일('YYYY-MM-DD')이 한국 날짜로 오늘에서 얼마나 지났나: 오늘, 어제, n일 전. 읽지 못하면 null */
export function dayAge(period: string, now: number): string | null {
  const t = period.length === 10 ? Date.parse(period + 'T00:00:00Z') : NaN
  const today = kst(new Date(now).toISOString())
  if (Number.isNaN(t) || !today) return null
  const n = Math.round((Date.parse(today.date + 'T00:00:00Z') - t) / 864e5)
  return n <= 0 ? '오늘' : n === 1 ? '어제' : `${n}일 전`
}

/** 90% 구간이 0을 포함하지 않는가 */
export const excludesZero = (lo90: number, hi90: number) => lo90 > 0 || hi90 < 0

/** 'YYYY-MM'에서 n개월 이동 */
export function addMonths(period: string, n: number): string {
  const [y, m] = period.split('-').map(Number)
  const t = y * 12 + (m - 1) + n
  return `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, '0')}`
}

export const horizonLabel = (h: number) => (h === 0 ? '당월' : `${h}개월`)

export type BenchChoice = Bench | 'var' | 'best'
export const BENCHES: Bench[] = ['rw', 'rw_drift', 'ar1']

/** t-통계량의 절댓값이 crit 이상인가(null이면 아니다). Diebold–Mariano·기간 차이 모두 1.96 */
export const tSig = (t: number | null | undefined, crit = 1.96) => t != null && Math.abs(t) >= crit

/** BVAR RMSE ÷ 비교 모형 RMSE와 DM t-통계량(시차별). best = 단순 모형 셋(var 제외) 가운데 비율이 가장 큰 것, dm도 그 모형의 값 */
export function benchCells(score: TargetScore, bench: BenchChoice): { ratio: number; dm: number | null }[] {
  return score.ratio.rw.map((_, i) => {
    const m = bench === 'best' ? BENCHES.reduce((a, b) => (score.ratio[b][i] > score.ratio[a][i] ? b : a)) : bench
    return { ratio: score.ratio[m][i], dm: score.dm[m][i] ?? null }
  })
}

/** 비율 표의 조합 수: 지는 조합(>1)과 그중 DM *, 이기는 조합(<1)과 그중 *, 전체. 비율이 정확히 1이면 어느 쪽도 아니다 */
export function benchCounts(cells: { ratio: number; dm: number | null }[]) {
  const c = { lose: 0, loseStar: 0, win: 0, winStar: 0, total: cells.length }
  for (const x of cells) {
    const star = tSig(x.dm)
    if (x.ratio > 1) { c.lose++; if (star) c.loseStar++ }
    else if (x.ratio < 1) { c.win++; if (star) c.winStar++ }
  }
  return c
}

/** 표본 외 검증의 * : Clark–West t > 1.645(단측 5%, 정확히 1.645는 아니다) */
export const cwSig = (cw: number | null | undefined) => cw != null && cw > 1.645

/** 표본 외 검증의 * : 비율 < 1(정확히 1은 아니다)이고 cw > 1.645. CW t는 비율이 1 이상인 조합에서도 클 수 있어 비율 조건을 함께 건다 */
export const oosStar = (ratio: number | null | undefined, cw: number | null | undefined) => ratio != null && ratio < 1 && cwSig(cw)

/** 표본 외 검증 조합 수: 비율 < 1인 조합, 그중 * 조합, 계산된 조합(비율이 null이 아닌 조합) */
export function oosCounts(cells: Record<string, OosCell>) {
  const c = { better: 0, star: 0, total: 0 }
  for (const o of Object.values(cells)) {
    o.ratio.forEach((r, i) => {
      if (r == null) return
      c.total++
      if (r < 1) c.better++
      if (oosStar(r, o.cw[i])) c.star++
    })
  }
  return c
}

/** 표본 외 검증 요약: 부호 적중률 중앙값, 68%·90% 구간 포함률 평균(null 제외, 모두 0~1). 값이 없으면 null */
export function oosSummary(cells: Record<string, OosCell>) {
  const pick = (k: 'sign' | 'cover68' | 'cover90') => Object.values(cells).flatMap((o) => o[k].filter((x): x is number => x != null))
  const mean = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null)
  const median = (xs: number[]) => {
    const s = [...xs].sort((a, b) => a - b), m = s.length >> 1
    return s.length ? (s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2) : null
  }
  return { sign: median(pick('sign')), cover68: mean(pick('cover68')), cover90: mean(pick('cover90')) }
}

/** 기간 차이의 * : |diff/se| ≥ 1.96. se가 없거나 0이면 아니다 */
export const stabSig = (diff: number | null | undefined, se: number | null | undefined) => diff != null && !!se && tSig(diff / se)

/** 기간별 안정성: * 조합 수와 계산된 조합 수(diff와 se가 모두 null이 아닌 조합) */
export function stabCounts(cells: Record<string, StabCell>) {
  const c = { star: 0, total: 0 }
  for (const o of Object.values(cells)) {
    o.diff.forEach((d, i) => { if (d != null && o.se[i] != null) { c.total++; if (stabSig(d, o.se[i])) c.star++ } })
  }
  return c
}

/** 숫자들의 범위 글자('88~118', 하나면 '88'). null 제외, 비면 null */
export function span(xs: (number | null)[]): string | null {
  const v = xs.filter((x): x is number => x != null)
  if (!v.length) return null
  const [lo, hi] = [Math.min(...v), Math.max(...v)]
  return lo === hi ? String(lo) : `${lo}~${hi}`
}

// ── 이슈 탭 ──

/** 링크는 http(s)만(javascript: 같은 것은 글자로만 보인다) */
export function safeUrl(u: string): string | null {
  try {
    const x = new URL(u)
    return x.protocol === 'https:' || x.protocol === 'http:' ? x.href : null
  } catch {
    return null
  }
}

const DOW = '일월화수목금토'
const p2 = (n: number) => String(n).padStart(2, '0')

/** ISO 시각 → 한국시간(UTC+9, 서머타임 없음) 날짜·시각·요일. 읽지 못하면 null */
export function kst(iso: string): { date: string; time: string; dow: string } | null {
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return null
  const d = new Date(t + 9 * 3600e3)
  return { date: `${d.getUTCFullYear()}-${p2(d.getUTCMonth() + 1)}-${p2(d.getUTCDate())}`, time: `${p2(d.getUTCHours())}:${p2(d.getUTCMinutes())}`, dow: DOW[d.getUTCDay()] }
}

/** 피드의 시각: 하루 안은 '방금'·'n분 전'·'n시간 전', 그보다 오래면 KST 날짜와 시각 */
export function relTime(iso: string, now: number): string {
  const a = since(iso, now)
  const k = kst(iso)
  if (!a || !k) return '—'
  return a.days < 1 ? a.text : `${k.date} ${k.time}`
}

/** 지금 보이는 목록에 없는 새 이슈 */
export function newIssues(cur: IssueEvent[], next: IssueEvent[]): IssueEvent[] {
  const have = new Set(cur.map((e) => e.id))
  return next.filter((e) => !have.has(e.id))
}

/** 주기 갱신: 탭이 보일 때만, 마지막 갱신에서 every ms 지났으면 */
export const pollDue = (hidden: boolean, last: number, now: number, every: number) => !hidden && now - last >= every

/** 자동 수집 한 줄. 꺼져 있거나 API가 알려 주지 않으면 null */
export function autoLine(a: Auto | null | undefined, now: number): string | null {
  if (!a?.enabled) return null
  const hm = (iso: string | null | undefined) => (iso ? kst(iso)?.time : undefined)
  const last = hm(a.last)
  return [
    `자동 수집 ${a.interval_min ? `${a.interval_min}분마다` : '켜짐'}`,
    last ? `마지막 ${last} (${since(a.last, now)?.text})` : '마지막 기록 없음',
    hm(a.next) && `다음 ${hm(a.next)}`,
    hm(a.market_last) && `시장 데이터 ${hm(a.market_last)}`,
  ].filter(Boolean).join(' · ')
}

export const TONE: Record<string, string> = { hawkish: '매파적', dovish: '비둘기파적' }

const REGION = new Intl.DisplayNames(['ko'], { type: 'region' })
/** 국가 코드 → 한국어 이름(모르면 코드 그대로) */
export function countryName(code: string): string {
  try {
    return REGION.of(code) ?? code
  } catch {
    return code
  }
}

// 범주 표식 모양(색과 함께 쓰는 두 번째 구분). 0~100 상자의 SVG 경로를 목록 카드·상세가 쓴다.
const CIRCLE = 'M50 0C77.6 0 100 22.4 100 50C100 77.6 77.6 100 50 100C22.4 100 0 77.6 0 50C0 22.4 22.4 0 50 0Z'
export const SHAPES: Record<string, { d: string }> = {
  us_mp: { d: CIRCLE }, // 원
  eu_mp: { d: 'M50 0L100 50L50 100L0 50Z' }, // 마름모
  jp_mp: { d: 'M4 4H96V96H4Z' }, // 사각형
  kr_mp: { d: 'M50 0L93.3 25V75L50 100L6.7 75V25Z' }, // 육각형
  energy: { d: 'M50 0C66 22 92 38 92 60C92 83 73 100 50 100C27 100 8 83 8 60C8 38 34 22 50 0Z' }, // 물방울
  trade: { d: 'M6 2H94V52C94 76 74 92 50 100C26 92 6 76 6 52Z' }, // 방패
  fx: { d: 'M30 18H70C87.7 18 100 32.3 100 50C100 67.7 87.7 82 70 82H30C12.3 82 0 67.7 0 50C0 32.3 12.3 18 30 18Z' }, // 알약
  china: { d: 'M50 0L100 38L81 100H19L0 38Z' }, // 오각형
  geo: { d: 'M25 10H100L75 90H0Z' }, // 평행사변형
  kr_econ: { d: 'M22 12H78L100 88H0Z' }, // 사다리꼴
  markets: { d: 'M22 0H78V22H100V78H78V100H22V78H0V22H22Z' }, // 굵은 십자
  general: { d: 'M0 100V50C0 22.4 22.4 0 50 0C77.6 0 100 22.4 100 50V100Z' }, // 아치
}
// ponytail: 모르는 범주는 회색 원 하나로 묶는다. 범주가 늘면 SHAPES와 styles.css --cat-*에 추가
export const shapeOf = (cat: string) => SHAPES[cat] ?? { d: CIRCLE }

/** 상단 타일 그래프의 시작일: 일별은 약 90일 전, 월간은 36개월 전('YYYY-MM') */
export const tileStart = (period: string) =>
  period.length === 10 ? new Date(Date.parse(period + 'T00:00:00Z') - 90 * 864e5).toISOString().slice(0, 10) : addMonths(period, -35)

/** 타일이 보일 계열: 일별에 관측이 있으면 일별, 없으면 월간, 그것도 없으면 null */
export const tileSeries = (ser: Record<string, { last_period: string | null }> | undefined, d: string, m: string | null) =>
  ser?.[d]?.last_period ? d : m && ser?.[m]?.last_period ? m : null

/** 그래프 낭독용 요약: 처음·마지막 관측과 최저·최고 */
export function seriesSummary(label: string, obs: { period: string; value: number }[], unit: string): string {
  if (!obs.length) return `${label}: 표시할 관측이 없다.`
  const vs = obs.map((o) => o.value)
  const f = (v: number) => fmtLevel(v, unit)
  return `${label} 최근 관측 ${obs.length}개: ${obs[0].period} ${f(obs[0].value)}에서 ${obs[obs.length - 1].period} ${f(obs[obs.length - 1].value)}까지, 최저 ${f(Math.min(...vs))}, 최고 ${f(Math.max(...vs))}.`
}

/** 목록 순서에서 이 이슈의 이전·다음. 목록에 없으면 null */
export function neighbors<T extends { id: string }>(order: T[], id: string): { prev: T | null; next: T | null } | null {
  const i = order.findIndex((e) => e.id === id)
  return i < 0 ? null : { prev: order[i - 1] ?? null, next: order[i + 1] ?? null }
}

/** 90% 구간이 0을 벗어난 조합 수(일별·월간 표의 * 표시와 같은 판정) */
export const countExcl = (bands: { lo90: number[]; hi90: number[] }[], idx?: number[]) =>
  bands.reduce((n, b) => n + (idx ?? b.lo90.map((_, i) => i)).filter((i) => excludesZero(b.lo90[i], b.hi90[i])).length, 0)

// FOMC 서프라이즈의 표준편차(2년물 기준). API가 주지 않아 DESIGN.md §10의 값을 쓴다
export const TYPICAL_SURPRISE_BP = 4

/** 이 이슈의 유형: type 키가 있으면 그것(null = 연결된 연구 없음), 없는 예전 API는 범주로 찾는다. 연구 목록을 불러오지 못했으면 알 수 없어 undefined */
export function typeOfIssue(e: IssueEvent, types: Record<string, { category: string | null }> | undefined): string | null | undefined {
  return e.type !== undefined ? e.type : types ? typeForCategory(types, e.category) : undefined
}

/** 이슈가 언급한 국가 이름들: analysis.countries, 없으면 country(빈 값이면 없음) */
export function relatedCountries(e: IssueEvent): string[] {
  const cs = e.analysis?.countries?.length ? e.analysis.countries : e.country ? [e.country] : []
  return cs.map(countryName)
}

/** API 오류 한 줄: 'HTTP 404 · 사유', 연결이 안 되면 '연결 실패 · 사유' */
export const apiLine = (e: { status: number; detail: string }) => `${e.status ? `HTTP ${e.status}` : '연결 실패'} · ${e.detail}`

/** 한 셀 안에서 자릿수를 맞춘다. 가장 큰 값이 0.1보다 작으면 둘째 자리 반올림에 0으로 보이므로 넷째 자리까지 */
export const fmtDigits = (...xs: number[]) => (Math.max(...xs.map(Math.abs)) < 0.1 ? 4 : 2)
const bandDigits = (b: TypeBand, i: number) => fmtDigits(b.mean[i], b.lo90[i], b.hi90[i])

/** 결과를 경제주체별로 분류한다: groups 키 순서, 분류 안은 outcomes 순서. 분류가 없거나 모르는 결과는 이름 없는 마지막 분류(groups가 없으면 하나) */
export function byGroup(outcomes: Record<string, Outcome>, groups: Groups | undefined, ids: string[] = Object.keys(outcomes)) {
  const g = groups ?? {}
  const out = Object.keys(g).map((key) => ({ key, label: g[key].label, note: g[key].note, ids: ids.filter((o) => outcomes[o]?.group === key) }))
  out.push({ key: '', label: '', note: '', ids: ids.filter((o) => !g[outcomes[o]?.group ?? '']) })
  return out.filter((x) => x.ids.length)
}

/** 결과 이름 밑에 붙일 작은 글: 데이터가 표본보다 늦게 시작하면 '2014-12부터', 그리고 note */
export const outcomeExtra = (o: Outcome, from?: string) =>
  [o.start && from && o.start.slice(0, 7) > from.slice(0, 7) ? `${o.start.slice(0, 7)}부터` : '', o.note].filter(Boolean).join(' · ')

/** 계열 비교표의 한 셀: '+1.41% (0.28)'. 90% 구간이 0을 포함하지 않으면 star. 값이 없으면 null */
export function variantCell(b: TypeBand | undefined, i: number, unit: string): { text: string; star: boolean } | null {
  if (!b || b.mean[i] === undefined) return null
  const d = bandDigits(b, i)
  return { text: `${fmtSigned(b.mean[i], d)}${responseUnit(unit)} (${b.se[i].toFixed(d)})`, star: excludesZero(b.lo90[i], b.hi90[i]) }
}

/** 같은 유형의 과거 반응 한 줄씩: 주 결과의 첫 시차, 90% 구간. 구간이 0을 포함하면 weak(값은 그대로). 결과에 없는 지표는 value가 null */
export function reaction(t: TypeStudy, outcomes: Record<string, Outcome>, groups?: Groups) {
  const rows = Object.keys(outcomes).map((id) => {
    const b = t.main?.[id]
    const u = responseUnit(outcomes[id].unit)
    if (!b || b.mean[0] === undefined) return { id, label: outcomes[id].label, value: null, band: null, weak: false }
    // 한 줄 안에서 자릿수를 맞춘다. 가장 큰 값이 0.1보다 작으면 둘째 자리 반올림에 0으로 보이므로 넷째 자리까지
    const d = bandDigits(b, 0)
    return {
      id, label: outcomes[id].label, value: fmtSigned(b.mean[0], d) + u, band: `[${fmtSigned(b.lo90[0], d)}, ${fmtSigned(b.hi90[0], d)}]`,
      weak: !excludesZero(b.lo90[0], b.hi90[0]),
    }
  })
  const ns = Object.keys(outcomes).flatMap((id) => t.main?.[id]?.n[0] ?? [])
  const n = ns.length ? (Math.min(...ns) === Math.max(...ns) ? String(ns[0]) : `${Math.min(...ns)}~${Math.max(...ns)}`) : null
  return { rows, n, groups: byGroup(outcomes, groups).map((g) => ({ ...g, rows: g.ids.map((id) => rows.find((r) => r.id === id)!) })) }
}

/** 윈도우 규칙 한 줄(h = 첫 시차). 모르는 규칙은 API 글자 그대로 */
export const windowText = (rule: string | undefined, h: number) =>
  rule === 'next_day' ? `다음 영업일 윈도우: 발표일 종가 → ${h}영업일 뒤 종가`
    : rule === 'same_day' ? `당일 윈도우: 전 영업일 종가 → ${h === 1 ? '발표일' : `발표일부터 ${h}번째 영업일`} 종가`
    : rule ?? '—'

/** 표본 기간과 수: 일별 회귀는 'N일', 그 밖은 '사건 N건' */
export const sampleText = (t: TypeStudy) =>
  `${t.sample ? `${t.sample.start} ~ ${t.sample.end}` : '—'}${t.n_events ? `, ${t.method === 'daily' ? `${t.n_events.main}일` : `사건 ${t.n_events.main}건`}` : ''}`

/** 이슈 범주 → 유형별 사건 연구의 유형 id(없으면 null) */
export function typeForCategory(types: Record<string, { category: string | null }>, cat: string): string | null {
  return Object.keys(types).find((t) => types[t].category === cat) ?? null
}

export const STATUS_LABEL: Record<Status, string> = { auto: '자동', approved: '승인', rejected: '기각' }
/** 지금 상태에서 누를 수 있는 검토 버튼. 'auto' = 검토 전으로 되돌리기 */
export const statusActions = (s: Status): Status[] => (['approved', 'rejected', 'auto'] as const).filter((x) => x !== s)
/** 낙관적 갱신과 되돌리기: id 한 건의 상태만 바꾼 새 배열 */
export const withStatus = <T extends { id: string; status: Status }>(evs: T[], id: string, status: Status): T[] =>
  evs.map((e) => (e.id === id ? { ...e, status } : e))

/** 소개 문구의 출처 목록: API labels.source 순서 그대로 */
export const sourceList = (labels: Record<string, string>) => [...new Set(Object.values(labels).filter(Boolean))].join('·')

/** 상태 이름: API labels.status가 있으면 그것, 없으면 기본 이름 */
export const statusName = (labels: Record<string, string> | undefined, s: string) => labels?.[s] ?? STATUS_LABEL[s as Status] ?? s

// 유럽중앙은행·일본은행 피드는 최근 3~4주만 담는다. 이보다 오래 수집하지 않으면 그 사이 결정을 놓친다
export const STALE_DAYS = 14

/** 마지막 수집에서 지난 시간(일 수와 '3시간 전' 같은 글). 시각이 없거나 읽지 못하면 null. 미래 시각은 '방금' */
export function since(iso: string | null | undefined, now: number): { days: number; text: string } | null {
  const t = iso ? Date.parse(iso) : NaN
  if (Number.isNaN(t)) return null
  const m = Math.max(0, (now - t) / 60000)
  const text = m < 1 ? '방금' : m < 60 ? `${Math.floor(m)}분 전` : m < 1440 ? `${Math.floor(m / 60)}시간 전` : `${Math.floor(m / 1440)}일 전`
  return { days: m / 1440, text }
}
/** 수집 기록이 없거나 STALE_DAYS일보다 오래됐다 */
export const isStale = (iso: string | null | undefined, now: number) => (since(iso, now)?.days ?? Infinity) > STALE_DAYS

/** 수집 실행 결과 요약: 새 이슈 합계, 실패한 출처 수, 출처별 한 줄(새 건수 또는 오류 문장) */
export function summarizeCollect(r: CollectResult, label: (source: string) => string) {
  const lines = (r.sources ?? []).map((x) => ({
    source: x.source,
    label: label(x.source),
    error: !!x.error,
    text: x.error
      ? `오류: ${x.error}`
      : `새 ${x.new ?? 0}건${x.decisions ? `(정책 결정 ${x.decisions}건)` : ''} · 수집 ${x.fetched ?? 0}건${x.skipped ? ` · 건너뜀 ${x.skipped}건` : ''}`,
  }))
  const added = (r.sources ?? []).reduce((n, x) => n + (x.error ? 0 : x.new ?? 0), 0)
  const failed = lines.filter((l) => l.error).length
  const head = `새 이슈 ${added}건` + (failed ? `, 실패한 출처 ${failed}곳` : '') + (!r.ok && !failed ? ' (수집기가 실패를 알렸다)' : '')
  return { added, failed, head, lines }
}

/** 유형별 사건 목록에 반영된 검토. 키가 없거나 셋 다 비면 null */
export function reviewSummary(r: { excluded?: string[]; added?: string[]; unmatched?: string[] } | null | undefined): string | null {
  const [e, a, u] = [r?.excluded?.length ?? 0, r?.added?.length ?? 0, r?.unmatched?.length ?? 0]
  return e + a + u ? `검토 반영: 제외 ${e}건, 추가 ${a}건, 크기 데이터가 없어 반영하지 못한 승인 ${u}건` : null
}

/** 출처 id → 이름: API labels.source, 없으면 id */
export const sourceName = (labels: Record<string, string> | null | undefined, id: string) => labels?.[id] ?? id

/** 월간 반응 셀의 표시: |t| ≥ crit → '**'(target 행은 '*'까지만), |t| ≥ 1.96 → '*'. se가 0이거나 값이 없으면 '' */
export function lpMark(mean: number | undefined, se: number | undefined, crit: number, isTarget = false): '' | '*' | '**' {
  if (mean === undefined || !se || !Number.isFinite(mean) || !Number.isFinite(se)) return ''
  const t = Math.abs(mean / se)
  return !isTarget && t >= crit ? '**' : t >= 1.96 ? '*' : ''
}

/** 사전 추세 t 가운데 절댓값이 가장 큰 값. 비었으면 null */
export const preTMax = (pre: number[] | undefined): number | null =>
  pre?.length ? pre.reduce((a, b) => (Math.abs(b) > Math.abs(a) ? b : a)) : null

/** target을 뺀 결과변수의 표 시차 조합에서 ** 조합 수와 * 조합 수(**는 *에 세지 않는다) */
export function lpCounts(bands: Record<string, { mean: number[]; se: number[] }>, target: string | undefined, idx: number[], crit: number) {
  let two = 0, one = 0
  for (const [o, b] of Object.entries(bands)) {
    if (o === target) continue
    for (const i of idx) {
      const m = lpMark(b.mean[i], b.se[i], crit)
      if (m === '**') two++
      else if (m === '*') one++
    }
  }
  return { two, one }
}

// ── 유사 사건 탭 ──

/** URL의 유형·날짜를 meta에 맞춘다: 없거나 모르는 유형은 us_mp(없으면 첫 유형), 날짜는 now이거나 그 유형의 사건이어야 하고 아니면 가장 최근 사건(사건이 없으면 now) */
export function echoPick(types: Record<string, { events: { date: string }[] }>, et: string | null, ed: string | null) {
  const type = et && types[et] ? et : types.us_mp ? 'us_mp' : Object.keys(types)[0]
  const ev = types[type]?.events ?? []
  const ok = ed === 'now' || ev.some((e) => e.date === ed)
  return { type, date: ok && ed ? ed : ev.length ? ev[ev.length - 1].date : 'now' }
}

/** 경로 차트의 x축 글자: 시작점(값 0)을 앞에 붙인다. 음수는 진짜 빼기 기호 */
export const echoX = (hs: number[], start: number) => [start, ...hs].map((x) => (x < 0 ? MINUS + -x : String(x)))

/** 시계 이름: 일별은 n영업일, 월간은 당월·n개월, 분기는 당분기·n분기 */
export const echoH = (f: Freq, h: number) => (f === 'daily' ? `${h}영업일` : f === 'monthly' ? horizonLabel(h) : h === 0 ? '당분기' : `${h}분기`)

/** 말풍선·낭독의 때: 0(당월·당분기)은 그대로, 나머지는 '뒤' */
export const echoWhen = (f: Freq, h: number) => echoH(f, h) + (h === 0 ? '' : ' 뒤')

/** 크기: 단위가 없거나 값이 없으면 '—'. d = 소수 자릿수(한 열 안에서 맞출 때), 없으면 값에 맞춘다 */
export const echoSize = (x: number | null | undefined, unit: string | null | undefined, d?: number) =>
  x == null || !unit ? '—' : fmtSigned(x, d ?? fmtDigits(x)) + unit

/** 국면 특징 한 값: 부호 없는 수준 값도 있어 + 기호는 붙이지 않는다. 반올림해서 0이면 부호 없이 */
export function echoFeat(x: number | null | undefined, unit: string): string {
  if (x == null) return '—'
  const r = Number(x.toFixed(2))
  return (r === 0 ? fmtNum(0, 2) : fmtNum(r, 2).replace('-', MINUS)) + unit
}

/** 요약 표의 한 셀(시계 i): 유사 사건 중앙값, [최소, 최대], 오른 사건 수/값이 있는 유사 사건 수. 값이 있는 유사 사건이 없으면 null */
export function echoCell(s: EchoSummary, i: number, u: string) {
  const [n, med, lo, hi] = [s.n[i], s.median[i], s.min[i], s.max[i]]
  if (!n || med == null || lo == null || hi == null) return null
  const d = fmtDigits(med, lo, hi)
  return { est: fmtSigned(med, d) + u, band: fmtBand(lo, hi, d), up: `오른 사건 ${s.up[i]}/${n}` }
}

/** 차트 낭독용 한 문장(시계 i) */
export function echoSummary(label: string, u: string, when: string, s: EchoSummary, i: number): string {
  const c = echoCell(s, i, u)
  return c ? `${label}: 값이 있는 유사 사건 ${s.n[i]}개 가운데 ${when}까지 오른 사건 ${s.up[i]}개, 중앙값 ${c.est}.` : `${label}: ${when}에 값이 있는 유사 사건이 없다.`
}

/** 표본 외 검증 결과 한 줄(과거 같은 방법의 백테스트 조합). 조합이 없으면 null */
export function echoCheckLine(label: string, h: number, c: EchoCell | undefined): string | null {
  if (!c) return null
  const pct = (c.cover == null ? "—" : `${Math.round(c.cover * 100)}%`) + (c.cover_exp == null ? "" : `(유사 사건과 같은 분포라면 약 ${Math.round(c.cover_exp * 100)}%)`)
  const ratio = c.ratio_zero == null ? '—' : `${fmtNum(c.ratio_zero, 2)}배`
  return `${label} ${h}영업일: 유사 사건 최소~최대 범위 안에 실현값이 든 비율 ${pct}, 유사 사건 평균의 제곱오차는 무변화 예측의 ${ratio}(과거 사건 ${c.n}건).`
}

/** 비율 → 정수 퍼센트. 없으면 '—' */
export const pct = (x: number | null | undefined) => (x == null ? '—' : `${Math.round(x * 100)}%`)

/** 브라이어 점수 감소율 = 1 − 모형/기준. 기준이 0이거나 값이 없으면 null */
export const bigSkill = (model: number | null | undefined, base: number | null | undefined) => (model == null || base == null || base === 0 ? null : 1 - model / base)

/** t 표시: 부호 있게 2자리. 한쪽이면 t ≤ −t*, 양쪽이면 |t| ≥ t*에 *을 붙인다. 값이 없으면 — */
export const tMark = (t: number | null | undefined, tStar: number, twoSided = false) =>
  t == null ? '—' : fmtSigned(t, 2) + ((twoSided ? Math.abs(t) >= tStar : t <= -tStar) ? '*' : '')

/** 비율 차이(0.032 → +3.2%p). 값이 없으면 — */
export const ppDiff = (x: number | null | undefined) => (x == null ? '—' : `${fmtSigned(x * 100, 1)}%p`)

/** 큰 폭 변동 표의 '전체 관측일 기준' 셀 둘째 줄: 유형 × 조합 단위의 표본 외 검증을 통과한 조합에만. 이 사건 하나에 대한 말이 아니다. 방향은 말하지 않는다 */
export const plainDiffLine = (diff: boolean | null | undefined) => (diff ? '이 유형은 과거에 사건 후가 전체 관측일과 유의하게 달랐다' : '')
