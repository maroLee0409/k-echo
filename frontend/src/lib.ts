// 순수 함수: 단위 변환, 숫자 형식, URL 상태, 구간 판정, 기준모형 비율, 이슈 묶기
import type { Bench, CollectResult, IssueEvent, Status, TargetScore } from './api'

export const MINUS = '−'

// 화면 상태 중 URL에 담는 것
export type View = 'change' | 'level'
export type Tab = 'scenario' | 'validation' | 'issues'
export type Kind = 'all' | 'decision'
export const STATUSES = ['auto', 'approved', 'rejected'] as const
/** 지도 표식으로 좁힌 범위: 범주 하나 + 그 위치의 출처들 */
export interface Pick { category: string; sources: string[] }
export const COMPARISONS = ['recursive', 'with_crisis', 'pre2020'] as const
export type Cmp = (typeof COMPARISONS)[number]
export const CMP_LABEL: Record<Cmp, string> = { recursive: '재귀 식별', with_crisis: '위기 구간 포함', pre2020: '2019년까지 표본' }

// 시나리오 탭 차트·표의 변수(순서 그대로)와 상단 지표 타일
export const GRID = ['kr_fx', 'kr_rate', 'kr_cpi', 'kr_cons', 'kr_inv', 'us_rate']
export const TILES = ['us_ffr', 'us_rate', 'kr_base', 'kr_fx']
export interface UrlState {
  shock: number
  v: string | null
  view: View
  tab: Tab
  cmp: Cmp[]
  cat: string[] // 이슈 범주 필터(비면 전체)
  kind: Kind // 기본 = 정책 결정만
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
  const [pc, ps] = (q.get('pick') ?? '').split(':')
  const sources = ids(ps)
  return {
    shock: raw === null || raw.trim() === '' ? DEFAULT_SHOCK : snapShock(Number(raw)),
    v: v?.trim() || null, // 형식 검사는 API가 한다(틀리면 422를 화면에 보여 준다)
    view: q.get('view') === 'level' ? 'level' : 'change',
    tab: tab === 'validation' || tab === 'issues' ? tab : 'scenario',
    cmp: COMPARISONS.filter((c) => cmp.includes(c)),
    cat: ids(q.get('cat')),
    kind: q.get('kind') === 'all' ? 'all' : 'decision',
    pick: ID.test(pc) && sources.length ? { category: pc, sources } : null,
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
  if (s.kind === 'all') parts.push('kind=all')
  if (s.pick) parts.push(`pick=${s.pick.category}:${s.pick.sources.join(',')}`)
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

export interface Day<T> { date: string; dow: string; items: T[] } // date '' = 시각을 읽지 못한 건

/** 한국 날짜별 묶음, 최신 먼저(날짜 안에서도 최신 먼저). 시각을 읽지 못한 건은 맨 뒤 */
export function groupByKstDate<T extends { published: string }>(evs: T[]): Day<T>[] {
  const t = (e: T) => Date.parse(e.published) || 0
  const out: Day<T>[] = []
  for (const e of [...evs].sort((a, b) => t(b) - t(a))) {
    const k = kst(e.published)
    const last = out[out.length - 1]
    if (last && last.date === (k?.date ?? '')) last.items.push(e)
    else out.push({ date: k?.date ?? '', dow: k?.dow ?? '', items: [e] })
  }
  return out
}

/** 필터: 준 조건만 본다(칩 건수 = kind만, 지도 = kind+status+cat, 목록 = 전부) */
export function matches(e: IssueEvent, f: { kind?: Kind; status?: Status | 'all'; cat?: string[]; pick?: Pick | null }): boolean {
  return (f.kind !== 'decision' || e.kind === 'decision') &&
    (!f.status || f.status === 'all' || e.status === f.status) &&
    (!f.cat?.length || f.cat.includes(e.category)) &&
    (!f.pick || (e.category === f.pick.category && f.pick.sources.includes(e.source)))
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
}
// ponytail: 모르는 범주는 회색 원 하나로 묶는다. 범주가 늘면 SHAPES와 styles.css --cat-*에 추가
export const shapeOf = (cat: string) => SHAPES[cat] ?? { d: CIRCLE, k: 1 }

export interface Marker {
  key: string
  category: string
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
 * (출처 위치, 범주)마다 표식 하나. 위치 = 위·경도 소수 둘째 자리(연준·에너지정보청·연방관보는 같은 워싱턴).
 * 크기 = 최소 + 나머지 × √(건수/최대) → 넓이가 건수를 따라간다. 같은 위치의 표식은 범주 순서대로 가로 한 줄에 가운데 맞춰 놓는다.
 * 위·경도가 없는 건은 지도에 없다(목록에는 있다).
 */
export function markers(evs: IssueEvent[], order: string[]): Marker[] {
  const by = new Map<string, Marker & { loc: string; src: Map<string, number> }>()
  for (const e of evs) {
    if (!Number.isFinite(e.lat) || !Number.isFinite(e.lon)) continue
    const loc = `${e.lat.toFixed(2)},${e.lon.toFixed(2)}`
    const key = `${loc}|${e.category}`
    let m = by.get(key)
    if (!m) by.set(key, (m = { key, loc, category: e.category, lat: e.lat, lon: e.lon, count: 0, sources: [], size: 0, offset: [0, 0], src: new Map() }))
    m.count++
    m.src.set(e.source, (m.src.get(e.source) ?? 0) + 1)
  }
  const rank = (c: string) => (order.includes(c) ? order.indexOf(c) : order.length)
  const ms = [...by.values()].sort((a, b) => a.loc.localeCompare(b.loc) || rank(a.category) - rank(b.category) || a.category.localeCompare(b.category))
  const max = Math.max(...ms.map((m) => m.count))
  for (const m of ms) {
    m.size = (MARKER_MIN + (MARKER_MAX - MARKER_MIN) * Math.sqrt(m.count / max)) * shapeOf(m.category).k
    m.sources = [...m.src].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
  }
  // 같은 위치끼리 가로로 나란히(정렬돼 있어 이웃한다)
  for (let i = 0; i < ms.length; ) {
    let j = i
    while (j < ms.length && ms[j].loc === ms[i].loc) j++
    const g = ms.slice(i, j)
    let x = -(g.reduce((w, m) => w + m.size, 0) + MARKER_GAP * (g.length - 1)) / 2
    for (const m of g) {
      m.offset = [x + m.size / 2, 0]
      x += m.size + MARKER_GAP
    }
    i = j
  }
  return ms.map(({ loc: _l, src: _s, ...m }) => m)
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
