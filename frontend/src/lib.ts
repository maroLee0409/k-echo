// 순수 함수: 단위 변환, 숫자 형식, URL 상태, 구간 판정, 기준모형 비율, 이슈 묶기
import type { Auto, Bench, CollectResult, IssueEvent, LlmItem, LlmScore, LlmStatus, Status, TargetScore } from './api'

export const MINUS = '−'
export const UVICORN = 'cd backend && .venv/bin/uvicorn kedt.api:app --port 8000'

// 화면 상태 중 URL에 담는 것
export type View = 'change' | 'level'
export type Tab = 'scenario' | 'validation' | 'issues' | 'llm'
export type Kind = 'all' | 'decision'
export type Src = 'all' | 'official' | 'news' // 공식 발표 = kind가 news가 아닌 것
export type Sort = 'new' | 'imp'
export const STATUSES = ['auto', 'approved', 'rejected'] as const
/** 지도 표식으로 좁힌 범위: 범주 하나 + 국가(place) 하나 */
export interface Pick { category: string; country: string }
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
  cat: string[] // 이슈 범주 필터(비면 전체)
  kind: Kind // 기본 = 전체
  src: Src // 기본 = 전체
  kr: boolean // 한국 관련(korea ≥ 1)만
  sort: Sort // 기본 = 최신
  pick: Pick | null
  status: Status | 'all' // 검토 상태 필터
  type: string | null // 이슈 탭 '유형별 과거 반응'에서 고른 유형
  esCrisis: boolean // 시나리오 탭 일별 사건 연구에 위기 구간 포함 추정 겹치기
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
  const src = q.get('src')
  const [pc, pk = ''] = (q.get('pick') ?? '').split(':')
  return {
    shock: raw === null || raw.trim() === '' ? DEFAULT_SHOCK : snapShock(Number(raw)),
    v: v?.trim() || null, // 형식 검사는 API가 한다(틀리면 422를 화면에 보여 준다)
    view: q.get('view') === 'level' ? 'level' : 'change',
    tab: tab === 'validation' || tab === 'issues' || tab === 'llm' ? tab : 'scenario',
    cmp: COMPARISONS.filter((c) => cmp.includes(c)),
    cat: ids(q.get('cat')),
    kind: q.get('kind') === 'decision' ? 'decision' : 'all',
    src: src === 'official' || src === 'news' ? src : 'all',
    kr: q.get('kr') === '1',
    sort: q.get('sort') === 'imp' ? 'imp' : 'new',
    pick: ID.test(pc) && ID.test(pk) ? { category: pc, country: pk } : null, // 예전 형식(범주:출처,출처)은 쉼표 때문에 버려진다
    status: STATUSES.find((x) => x === q.get('status')) ?? 'all',
    type: ID.test(q.get('type') ?? '') ? q.get('type') : null,
    esCrisis: q.get('es_cmp') === 'with_crisis',
  }
}

// 범주·출처 id는 API가 정한다. URL에는 이 모양만 받는다(인코딩 없이 그대로 쓸 수 있는 글자)
const ID = /^[\w-]{1,40}$/
const ids = (x: string | null | undefined) => [...new Set((x ?? '').split(','))].filter((c) => ID.test(c))

/** 직접 이어 붙인다(쉼표가 %2C로 바뀌지 않게). 자유 입력은 v뿐이라 v만 인코딩 */
export function serializeState(s: UrlState): string {
  const parts = [`shock_bp=${s.shock}`]
  if (s.v) parts.push(`v=${encodeURIComponent(s.v)}`)
  parts.push(`view=${s.view}`, `tab=${s.tab}`)
  if (s.cmp.length) parts.push(`cmp=${s.cmp.join(',')}`)
  if (s.cat.length) parts.push(`cat=${s.cat.join(',')}`)
  if (s.kind === 'decision') parts.push('kind=decision')
  if (s.src !== 'all') parts.push(`src=${s.src}`)
  if (s.kr) parts.push('kr=1')
  if (s.sort === 'imp') parts.push('sort=imp')
  if (s.pick) parts.push(`pick=${s.pick.category}:${s.pick.country}`)
  if (s.status !== 'all') parts.push(`status=${s.status}`)
  if (s.type) parts.push(`type=${s.type}`)
  if (s.esCrisis) parts.push('es_cmp=with_crisis')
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

export const fmtBand = (lo: number, hi: number) => `[${fmtSigned(lo)}, ${fmtSigned(hi)}]`
export const fmtShock = (bp: number) => (bp === 0 ? '0' : fmtSigned(bp, 0)) + 'bp'
export const responseUnit = (unit: string) => (unit === 'percent' ? '%' : '%p')

const nf = (d: number) => new Intl.NumberFormat('ko-KR', { minimumFractionDigits: d, maximumFractionDigits: d })
const NF = [nf(0), nf(1), nf(2)]

/** 원자료 값 형식(시리즈 단위별): 금리 2자리 %, 환율 천 단위 구분 2자리 원, 지수 1자리 */
export function fmtLevel(x: number, unit: string): string {
  if (unit === '%') return NF[2].format(x) + '%'
  if (unit === '원') return NF[2].format(x) + '원'
  if (unit === '지수') return NF[1].format(x)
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

export type BenchChoice = Bench | 'best'
export const BENCHES: Bench[] = ['rw', 'rw_drift', 'ar1']

/** VAR RMSE ÷ 기준 RMSE (시차별). best = 세 비율 중 가장 큰 값 = 가장 좋은 단순 모형과의 비교 */
export function ratios(score: TargetScore, bench: BenchChoice): number[] {
  if (bench !== 'best') return score.ratio[bench]
  return score.ratio.rw.map((_, i) => Math.max(...BENCHES.map((b) => score.ratio[b][i])))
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

/** 지도 위치 = 국가 코드(없으면 위·경도 소수 둘째 자리) */
export const place = (e: IssueEvent) => e.country || `${e.lat.toFixed(2)},${e.lon.toFixed(2)}`
/** 한국 관련도 0~2. 분석이 없는 예전 이슈는 한국 출처면 2로 본다 */
export const korea = (e: IssueEvent) => e.analysis?.korea ?? (e.country === 'KR' ? 2 : 0)

export interface Filter { kind?: Kind; src?: Src; kr?: boolean; status?: Status | 'all'; cat?: string[]; pick?: Pick | null }
export const filterOf = (s: UrlState): Filter => ({ kind: s.kind, src: s.src, kr: s.kr, status: s.status, cat: s.cat, pick: s.pick })

/** 필터: 준 조건만 본다(검토 건수 = 종류·출처·한국, 범주 칩 = + 검토, 지도 = + 범주, 목록 = 전부) */
export function matches(e: IssueEvent, f: Filter): boolean {
  return (f.kind !== 'decision' || e.kind === 'decision') &&
    (!f.src || f.src === 'all' || (e.kind === 'news') === (f.src === 'news')) &&
    (!f.kr || korea(e) >= 1) &&
    (!f.status || f.status === 'all' || e.status === f.status) &&
    (!f.cat?.length || f.cat.includes(e.category)) &&
    (!f.pick || (e.category === f.pick.category && place(e) === f.pick.country))
}

const ts = (e: { published: string }) => Date.parse(e.published) || 0
/** 최신 = 게재 시각 내림차순, 중요도 = importance 내림차순(같으면 최신). 시각을 읽지 못한 건은 맨 뒤 */
export function sortEvents(evs: IssueEvent[], by: Sort): IssueEvent[] {
  const imp = (e: IssueEvent) => e.analysis?.importance ?? 0
  return [...evs].sort((a, b) => (by === 'imp' ? imp(b) - imp(a) : 0) || ts(b) - ts(a))
}

export interface Fold { key: string; head: IssueEvent; rest: IssueEvent[] }
/** 같은 cluster를 한 줄로: 자리 = 정렬에서 처음 나온 자리, 대표 = 가장 최신, 나머지는 최신 순. cluster가 없으면 혼자 */
export function foldClusters(evs: IssueEvent[]): Fold[] {
  const by = new Map<string, IssueEvent[]>()
  for (const e of evs) {
    const k = e.analysis?.cluster ? `c:${e.analysis.cluster}` : `e:${e.id}`
    by.set(k, [...(by.get(k) ?? []), e])
  }
  return [...by].map(([key, g]) => {
    const [head, ...rest] = [...g].sort((a, b) => ts(b) - ts(a))
    return { key, head, rest }
  })
}

/** 지금 보이는 목록에 없고 지금 조건에 맞는 새 이슈 */
export function newIssues(cur: IssueEvent[], next: IssueEvent[], f: Filter): IssueEvent[] {
  const have = new Set(cur.map((e) => e.id))
  return next.filter((e) => !have.has(e.id) && matches(e, f))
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
    hm(a.market_last) && `시장 자료 ${hm(a.market_last)}`,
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

export function countBy(evs: IssueEvent[], key: 'category' | 'source' | 'status'): Record<string, number> {
  const m: Record<string, number> = {}
  for (const e of evs) m[e[key]] = (m[e[key]] ?? 0) + 1
  return m
}

// 범주 표식 모양(색과 함께 쓰는 두 번째 구분). 0~100 상자의 SVG 경로를 지도(ECharts path://)와 칩·목록이 같이 쓴다.
// k = 모양마다 상자 안 넓이가 달라서, 같은 건수면 원과 비슷한 넓이로 보이게 곱하는 값
const CIRCLE = 'M50 0C77.6 0 100 22.4 100 50C100 77.6 77.6 100 50 100C22.4 100 0 77.6 0 50C0 22.4 22.4 0 50 0Z'
export const SHAPES: Record<string, { d: string; k: number }> = {
  us_mp: { d: CIRCLE, k: 1 }, // 원
  eu_mp: { d: 'M50 0L100 50L50 100L0 50Z', k: 1.25 }, // 마름모
  jp_mp: { d: 'M4 4H96V96H4Z', k: 0.92 }, // 사각형
  kr_mp: { d: 'M50 0L93.3 25V75L50 100L6.7 75V25Z', k: 1.1 }, // 육각형
  energy: { d: 'M50 0C66 22 92 38 92 60C92 83 73 100 50 100C27 100 8 83 8 60C8 38 34 22 50 0Z', k: 1.15 }, // 물방울
  trade: { d: 'M6 2H94V52C94 76 74 92 50 100C26 92 6 76 6 52Z', k: 1.05 }, // 방패
  fx: { d: 'M30 18H70C87.7 18 100 32.3 100 50C100 67.7 87.7 82 70 82H30C12.3 82 0 67.7 0 50C0 32.3 12.3 18 30 18Z', k: 1.17 }, // 알약
  china: { d: 'M50 0L100 38L81 100H19L0 38Z', k: 1.07 }, // 오각형
  geo: { d: 'M25 10H100L75 90H0Z', k: 1.14 }, // 평행사변형
  kr_econ: { d: 'M22 12H78L100 88H0Z', k: 1.15 }, // 사다리꼴
  markets: { d: 'M22 0H78V22H100V78H78V100H22V78H0V22H22Z', k: 0.99 }, // 굵은 십자
  general: { d: 'M0 100V50C0 22.4 22.4 0 50 0C77.6 0 100 22.4 100 50V100Z', k: 0.94 }, // 아치
}
// ponytail: 모르는 범주는 회색 원 하나로 묶는다. 범주가 늘면 SHAPES와 styles.css --cat-*에 추가
export const shapeOf = (cat: string) => SHAPES[cat] ?? { d: CIRCLE, k: 1 }

export interface Marker {
  key: string
  category: string
  country: string // place(): 국가 코드
  lat: number
  lon: number
  count: number
  sources: [string, number][] // 출처별 건수, 많은 순
  size: number // px (모양 보정 포함)
  offset: [number, number] // px, 같은 위치 표식끼리 겹치지 않게
}
export const MARKER_MIN = 20 // 두 자리 숫자가 마름모 안에 들어가는 크기
export const MARKER_MAX = 34 // 서울·도쿄 표식(1280px에서 약 33px 떨어짐)이 크게 겹치지 않는 크기
export const MARKER_GAP = 4

/**
 * (국가, 범주)마다 표식 하나. 위치 = 이슈의 위·경도(API가 언급된 국가에 맞춘다), 국가의 첫 이슈 좌표.
 * 크기 = 최소 + 나머지 × √(건수/최대) → 넓이가 건수를 따라간다. 같은 국가의 표식은 범주 순서대로 가로 한 줄에 가운데 맞춰 놓는다.
 * 위·경도가 없는 건은 지도에 없다(목록에는 있다).
 */
export function markers(evs: IssueEvent[], order: string[]): Marker[] {
  const by = new Map<string, Marker & { src: Map<string, number> }>()
  for (const e of evs) {
    if (!Number.isFinite(e.lat) || !Number.isFinite(e.lon)) continue
    const country = place(e)
    const key = `${country}|${e.category}`
    let m = by.get(key)
    if (!m) by.set(key, (m = { key, country, category: e.category, lat: e.lat, lon: e.lon, count: 0, sources: [], size: 0, offset: [0, 0], src: new Map() }))
    m.count++
    m.src.set(e.source, (m.src.get(e.source) ?? 0) + 1)
  }
  const rank = (c: string) => (order.includes(c) ? order.indexOf(c) : order.length)
  const ms = [...by.values()].sort((a, b) => a.country.localeCompare(b.country) || rank(a.category) - rank(b.category) || a.category.localeCompare(b.category))
  const max = Math.max(...ms.map((m) => m.count))
  for (const m of ms) {
    m.size = (MARKER_MIN + (MARKER_MAX - MARKER_MIN) * Math.sqrt(m.count / max)) * shapeOf(m.category).k
    m.sources = [...m.src].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }
  // 같은 위치끼리 가로로 나란히(정렬돼 있어 이웃한다)
  for (let i = 0; i < ms.length; ) {
    let j = i
    while (j < ms.length && ms[j].country === ms[i].country) j++
    const g = ms.slice(i, j)
    let x = -(g.reduce((w, m) => w + m.size, 0) + MARKER_GAP * (g.length - 1)) / 2
    for (const m of g) {
      m.offset = [x + m.size / 2, 0]
      x += m.size + MARKER_GAP
    }
    i = j
  }
  return ms.map(({ src: _s, ...m }) => m)
}

// 이슈 지도 확대: 1 = 기본 보기(북미 서해안 ~ 일본). 0.5면 좁은 지도에서도 남반구까지 세계 전체, 8이면 서울·도쿄 표식이 확실히 떨어진다
export const ZOOM_MIN = 0.5
export const ZOOM_MAX = 8
export const ZOOM_STEP = 2 // 버튼 한 번. 1에서 시작하면 0.5·2·4·8에 정확히 닿는다
export interface MapView { zoom: number; center: number[] | null } // center = 경도·위도, null = 기본 보기의 가운데
export const DEFAULT_VIEW: MapView = { zoom: 1, center: null }
export const clampZoom = (z: number) => (Number.isFinite(z) ? Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, z)) : 1)
/** 확대(+1)·축소(−1) 버튼 한 번 */
export const stepZoom = (z: number, dir: 1 | -1) => clampZoom(z * ZOOM_STEP ** dir)
/** 확대·이동 뒤 차트 옵션(geo)에서 읽은 보기. 이상한 값은 기본값으로 */
export function readView(geo: { zoom?: number; center?: (number | string)[] } | undefined): MapView {
  const c = geo?.center
  return { zoom: clampZoom(geo?.zoom ?? 1), center: c?.length === 2 && c.every((x) => typeof x === 'number' && Number.isFinite(x)) ? (c as number[]) : null }
}

/** 90% 구간이 0을 벗어난 칸 수(일별·월간 표의 * 표시와 같은 판정) */
export const countExcl = (bands: { lo90: number[]; hi90: number[] }[], idx?: number[]) =>
  bands.reduce((n, b) => n + (idx ?? b.lo90.map((_, i) => i)).filter((i) => excludesZero(b.lo90[i], b.hi90[i])).length, 0)

// FOMC 서프라이즈의 표준편차(2년물 기준). API가 주지 않아 DESIGN.md §10의 값을 쓴다
export const TYPICAL_SURPRISE_BP = 4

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
      : `새 ${x.new ?? 0}건${x.decisions ? `(정책 결정 ${x.decisions}건)` : ''} · 받음 ${x.fetched ?? 0}건${x.skipped ? ` · 건너뜀 ${x.skipped}건` : ''}`,
  }))
  const added = (r.sources ?? []).reduce((n, x) => n + (x.error ? 0 : x.new ?? 0), 0)
  const failed = lines.filter((l) => l.error).length
  const head = `새 이슈 ${added}건` + (failed ? `, 실패한 출처 ${failed}곳` : '') + (!r.ok && !failed ? ' (수집기가 실패를 알렸다)' : '')
  return { added, failed, head, lines }
}

/** 유형별 사건 목록에 반영된 검토. 키가 없거나 셋 다 비면 null */
export function reviewSummary(r: { excluded?: string[]; added?: string[]; unmatched?: string[] } | null | undefined): string | null {
  const [e, a, u] = [r?.excluded?.length ?? 0, r?.added?.length ?? 0, r?.unmatched?.length ?? 0]
  return e + a + u ? `검토 반영: 제외 ${e}건, 추가 ${a}건, 크기 자료가 없어 반영하지 못한 승인 ${u}건` : null
}

/** API가 더는 이름을 주지 않는(수집을 멈춘) 출처의 이름 */
const RETIRED_SOURCES: Record<string, string> = { yna: '연합뉴스 (수집 중단)' }
/** 출처 id → 이름: API labels.source, 없으면 수집 중단 출처 이름, 그것도 없으면 id */
export const sourceName = (labels: Record<string, string> | null | undefined, id: string) => labels?.[id] ?? RETIRED_SOURCES[id] ?? id

/** 피드의 출처 표시: GDELT처럼 언론사(publisher)가 있으면 'GDELT · koreaherald.com'(출처 이름의 괄호 설명과 www.는 뺀다) */
export function sourceText(label: string, publisher?: string | null): string {
  const p = publisher?.trim().replace(/^www\./i, '')
  return p ? `${label.replace(/\s*\(.*\)$/, '')} · ${p}` : label
}

// ── Qwen 실험 ──

/** 연결 카드 상태. errStatus = /api/llm/status 요청 실패(0 = 연결 실패, 404 = 엔드포인트 없음) */
export type LlmConn = 'loading' | 'missing' | 'unconfigured' | 'unreachable' | 'unchecked' | 'ok'
export function llmConn(st: LlmStatus | null, errStatus: number | null): { kind: LlmConn; title: string } {
  if (errStatus !== null) {
    return { kind: 'missing', title: errStatus === 404 ? 'API에 아직 Qwen 연결 정보가 없다' : errStatus === 0 ? 'API 서버에 연결할 수 없다' : 'API가 Qwen 연결 정보를 주지 못했다' }
  }
  if (!st) return { kind: 'loading', title: '연결 상태를 확인하는 중…' }
  if (!st.configured) return { kind: 'unconfigured', title: '설정 안 됨: 연결할 모델 서버가 정해지지 않았다' }
  if (st.reachable === false) return { kind: 'unreachable', title: '연결 안 됨: 모델 서버가 응답하지 않는다' }
  if (st.reachable === null) return { kind: 'unchecked', title: '설정됨, 아직 연결을 확인하지 않았다' }
  return { kind: 'ok', title: '연결됨' }
}

/** 이보다 적은 채점 건수는 우연의 영향이 커서 거의 의미가 없다 */
export const FEW_SCORED = 30
/** Qwen RMSE ÷ 무변화 RMSE. API 값이 없으면 두 RMSE로 계산, 그것도 안 되면 null */
const ratioOf = (sc: LlmScore | undefined) => sc?.ratio ?? (sc?.rmse != null && sc.rmse_rw ? sc.rmse / sc.rmse_rw : null)
/** Qwen이 무변화보다 부정확한가(비율 > 1). 계산할 수 없으면 false */
export const losesToRw = (sc: LlmScore | undefined) => (ratioOf(sc) ?? 0) > 1
/** 채점 표 한 줄의 글자. 값이 없으면 '—' */
export function fmtScore(sc: LlmScore | undefined) {
  const v = (x: number | null | undefined, d = 2) => (x == null || !Number.isFinite(x) ? '—' : fmtNum(x, d))
  const pct = (x: number | null | undefined) => (x == null || !Number.isFinite(x) ? '—' : `${fmtNum(x * 100, 0)}%`)
  return {
    n: sc?.n ?? 0, few: (sc?.n ?? 0) < FEW_SCORED, lose: losesToRw(sc),
    rmse: v(sc?.rmse), rmse_rw: v(sc?.rmse_rw), ratio: v(ratioOf(sc)),
    cover68: pct(sc?.cover68), cover90: pct(sc?.cover90), hit: pct(sc?.hit),
  }
}

export interface IntervalPoint { i: number; k: number; point: number; lo68: number; hi68: number; lo90: number; hi90: number }
/**
 * 예측 차트 자료: 기준일(origin)까지의 관측 n개 + 그 뒤 1..K번째 영업일 칸.
 * 뒤 칸의 이름 = 그 k의 예측 대상일, 없으면 기준일 뒤 관측일, 그것도 없으면 '+k영업일'. 관측은 칸의 날짜에 있을 때만.
 * rw = 무변화 수준(기준일부터 끝까지 이어 그린다). 기준일 이전 관측이 없으면 기준일 칸 없이 예측만.
 */
export function intervalChart(obs: { period: string; value: number }[], origin: string, items: LlmItem[], n = 30) {
  const day = origin.slice(0, 10)
  const before = obs.filter((o) => o.period <= day).slice(-n)
  const after = obs.filter((o) => o.period > day)
  const byDate = new Map(obs.map((o) => [o.period, o.value]))
  const K = Math.max(0, ...items.map((x) => x.k))
  const slots = Array.from({ length: K }, (_, j) => items.find((x) => x.k === j + 1)?.target_date ?? after[j]?.period ?? null)
  const cats = [...before.map((o) => o.period), ...slots.map((d, j) => d ?? `+${j + 1}영업일`)]
  const observed = [...before.map((o) => o.value), ...slots.map((d) => (d ? byDate.get(d) ?? null : null))]
  const rw = items[0]?.rw ?? before[before.length - 1]?.value ?? null
  const at = before.length - 1 // 기준일 칸(없으면 −1)
  const rwLine = cats.map((_, i) => (rw !== null && i >= Math.max(at, 0) ? rw : null))
  const points: IntervalPoint[] = items.filter((x) => x.k >= 1).map((x) => ({
    i: before.length + x.k - 1, k: x.k, point: x.point, lo68: x.lo68, hi68: x.hi68, lo90: x.lo90, hi90: x.hi90,
  }))
  return { cats, observed, rw, rwLine, points, originIdx: at }
}
