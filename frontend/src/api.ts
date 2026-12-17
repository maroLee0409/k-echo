// API 응답 형식과 호출. 응답은 서버가 계산한다(브라우저는 반응을 계산하지 않는다).

export type Range = [string, string]

export interface Identification {
  method: string
  instrument: string
  instrument_exclude: Range[]
  sample: { start: string; end: string }
  n: number
  n_nonzero: number
  first_stage: { r2: number; F: number; F_robust: number }
  bootstrap: { method: string; block: number; reps: number; seed: number }
  normalization: { method: string; kappa: number; period: string }
}

/** 카탈로그 시리즈의 최신 관측. 일별 id(*_d)는 기간이 'YYYY-MM-DD'. prev_* = 그 직전 관측(예전 API에는 없다) */
export interface SeriesInfo {
  label: string; unit: string; n_obs: number; last_period: string | null; last_value: number | null; vintage: string | null
  prev_period?: string | null; prev_value?: number | null
  source?: string // 'fred' | 'ecos' | 'frbsf'(예전 API에는 없다)
}

export interface Meta {
  version: string
  schema: number
  data_asof: string
  sample: { start: string; end: string }
  n_obs: number
  lag_order: number
  stable: boolean
  warnings: string[]
  variables: Record<string, { transform: 'log' | 'level'; unit: 'percent' | 'percentage points'; label: string }>
  imputed: [string, string][]
  periods: string[]
  spec: Record<string, unknown>
  assumptions: string[]
  identification: Identification
  with_crisis: { identification: Identification }
  pre2020: { sample: { start: string; end: string }; n_obs: number; lag_order: number; stable: boolean; identification: Identification }
  series: Record<string, SeriesInfo>
  event_study?: EventStudyMeta // 예전 모델에는 없다
}

export interface Band {
  response: number[]
  lo68: number[]
  hi68: number[]
  lo90: number[]
  hi90: number[]
}

export interface Simulation {
  version: string
  data_asof: string
  shock_bp: number
  periods: string[]
  variables: Record<string, Band & { baseline: { mean: number[]; lo68: number[]; hi68: number[]; lo90: number[]; hi90: number[] }; scenario: number[] }>
  comparisons: Record<'recursive' | 'with_crisis' | 'pre2020', Record<string, Band>>
  event_study?: { horizons: number[]; main: Record<string, StudyBand>; with_crisis: Record<string, StudyBand> } // 충격 크기에 맞춘 값. 예전 모델에는 없다
}

/** 일별 사건 연구 한 결과: 시차(영업일)별 반응과 구간, 관측 수 */
export interface StudyBand extends Band {
  n: number[]
  r2: number[]
}
export interface Outcome { label: string; unit: string; transform?: string; group?: string; start?: string; note?: string }
/** 분류(시장·가계·기업·정부·국민). 키 순서가 화면 순서다. 옛 데이터에는 없다 */
export type Groups = Record<string, { label: string; note: string }>
interface StudySample { start: string; end: string; n: number; exclude: Range[] }
export interface EventStudyMeta {
  method: string
  instrument: string
  window: string // 윈도우 규칙 문장
  horizons: number[]
  outcomes: Record<string, Outcome>
  groups?: Groups
  normalization: { kappa: number; shock_size: number }
  sample: StudySample
  sample_with_crisis: StudySample
  limits: string[]
  warnings: string[]
}

/** 유형별 사건 연구(/api/event-studies). 결과는 충격 1단위당 평균 반응 */
export interface TypeBand { mean: number[]; se: number[]; lo68: number[]; hi68: number[]; lo90: number[]; hi90: number[]; n: number[]; r2: number[] }
/** 서프라이즈 계열만 바꿔 다시 추정한 비교 결과(us_mp만, 옛 아티팩트에는 없음) */
export interface TypeVariant {
  id: string; label: string; note: string
  sample: { start: string; end: string }
  n_events: number
  main: Record<string, TypeBand>
}
/** 표본 외 검증 한 조합(결과변수 × 시계). 계산할 수 없는 조합은 null */
export interface OosCell { n: (number | null)[]; ratio: (number | null)[]; cw: (number | null)[]; sign: (number | null)[]; cover68: (number | null)[]; cover90: (number | null)[] }
/** 기간별 안정성 한 조합: 뒤 기간 반응 − 앞 기간 반응(충격 1단위당)과 표준오차 */
export interface StabCell { n_before: (number | null)[]; n_after: (number | null)[]; before: (number | null)[]; after: (number | null)[]; diff: (number | null)[]; se: (number | null)[] }
export interface TypeStudy {
  available: boolean
  label: string
  category: string | null
  reason?: string // available = false일 때
  unit?: string // 충격 1단위가 무엇인지(문장)
  method?: 'size' | 'dummy' | 'daily'
  rule?: 'next_day' | 'same_day'
  source?: { citation: string; url: string; licence: string } | null
  sample?: { start: string; end: string }
  exclude?: Range[]
  n_events?: { main: number; all: number } // 사건(또는 날) 수. 표의 n은 회귀 관측 수
  review?: { excluded?: string[]; added?: string[]; unmatched?: string[] } // 검토가 사건 목록에 반영된 날짜
  main?: Record<string, TypeBand>
  all?: Record<string, TypeBand>
  variants?: TypeVariant[]
  oos?: { min_train: number; note: string | null; cells: Record<string, OosCell> } // size 유형만
  stability?: { cut: string; cells: Record<string, StabCell> }
  limits?: string[]
}
export interface EventStudies {
  horizons: number[]
  outcomes: Record<string, Outcome>
  groups?: Groups
  types: Record<string, TypeStudy>
}

export interface Series {
  id: string
  label: string
  unit: string
  transform: string
  start: string
  observations: { period: string; value: number }[]
}

export type Bench = 'rw' | 'rw_drift' | 'ar1'

export interface TargetScore {
  n: number[]
  rmse: Record<'bvar' | 'var' | Bench, number[]>
  ratio: Record<Bench | 'var', number[]> // BVAR RMSE ÷ 그 모형 RMSE
  dm: Record<Bench | 'var', (number | null)[]> // Diebold–Mariano t (음수 = BVAR이 낫다)
  cover68: number[]
  cover90: number[]
}

export interface Validation {
  method: string
  origins: { first: string; last: string; n: number; skipped: string[] }
  targets: { first: string; last: string }
  horizons: number[]
  exclude_targets: Range
  imputed_targets: [string, string][]
  bvar: { lags: number; lambda: number; tau: number }
  benchmarks: Record<Bench | 'var', string>
  units: string
  lag_order: Record<string, number>
  unstable: number
  warnings: string[]
  all: Record<string, TargetScore>
  ex_covid: Record<string, TargetScore>
  limits: string[]
}

export type Status = 'auto' | 'approved' | 'rejected'
/** 규칙 기반 분석. 예전 이슈·API에는 없다 */
export interface Analysis {
  categories: { id: string; score: number }[]
  countries: string[] // ISO 코드
  direction: 'up' | 'down' | 'hold' | null
  direction_label: string | null
  tone: 'hawkish' | 'dovish' | null
  korea: 0 | 1 | 2
  importance: number // 0~100
  matched: string[]
}

/** 이슈 한 건: 공식 출처의 제목과 링크만(본문 없음). 분류는 규칙 기반, status = 'auto'(검토 전) */
export interface IssueEvent {
  id: string
  source: string
  category: string
  kind: 'decision' | 'other'
  published: string // ISO, UTC
  title: string
  url: string
  country: string
  lat: number // 언급된 국가 위치
  lon: number
  status: Status
  analysis?: Analysis | null
  type?: string | null // 유형별 사건 연구의 유형 id. 키가 없으면(예전 API) 범주로 찾는다
}

/** 서버 자동 수집. 시각은 ISO(UTC) */
export interface Auto { enabled: boolean; interval_min: number; last: string | null; next: string | null; market_last?: string | null }

export interface Events {
  events: IssueEvent[] // 최신 먼저
  labels: Record<'category' | 'source' | 'kind', Record<string, string>> & { status?: Record<string, string>; source_note?: Record<string, string> } // source_note = 출처별 이용 조건 한 문장
  collected?: { latest: string | null; by_source?: Record<string, string>; auto?: Auto } // 마지막 수집 시각(UTC). 예전 API에는 없다
}

/** status 0 = 연결 실패. detail = API가 준 메시지(문자열로 정리) */
export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail)
  }
}
export const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))

async function get<T>(path: string, params: Record<string, string | number | null>, signal?: AbortSignal): Promise<T> {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(params)) if (v !== null) q.set(k, String(v))
  return call<T>(`/api/${path}?${q}`, { signal })
}

async function call<T>(url: string, init: RequestInit): Promise<T> {
  let res: Response
  try {
    res = await fetch(url, init)
  } catch (e) {
    if ((e as Error).name === 'AbortError') throw e
    throw new ApiError(0, 'API 서버에 연결할 수 없다')
  }
  const body = await res.json().catch((e) => { if (init.signal?.aborted) throw e; return null }) // 본문을 읽다 취소되면 가짜 '본문 없음' 오류 대신 AbortError
  if (res.ok && body) return body as T
  // 422는 detail이 목록, 나머지는 문자열. 본문이 없으면(개발 서버 프록시의 500 = 백엔드 꺼짐) 상태만 알린다
  const d = body?.detail
  const detail = typeof d === 'string' ? d : Array.isArray(d) ? d.map((x: { msg?: string }) => x.msg).join('; ') : `HTTP ${res.status}: 응답 본문 없음 (API 서버가 꺼져 있을 수 있다)`
  throw new ApiError(res.status, detail)
}

export const fetchMeta = (version: string | null) => get<Meta>('meta', { version })
export const fetchValidation = (version: string) => get<Validation>('validation', { version })
export const fetchSeries = (id: string, start: string, version: string | null) => get<Series>(`series/${id}`, { start, version })
export const fetchSimulation = (shock_bp: number, version: string, signal: AbortSignal) =>
  get<Simulation>('simulate', { shock_bp, version }, signal)
// 최근 limit건을 한 번에 불러온다(화면은 목록 그대로 보인다)
export const fetchEvents = (limit: number, signal?: AbortSignal) => get<Events>('events', { limit }, signal)
/** 이슈 한 건. 404 = 모르는 id(한국어 detail) 또는 경로가 아직 없는 예전 API(detail 'Not Found') */
export const fetchEvent = (id: string, signal?: AbortSignal) =>
  call<{ event: IssueEvent; labels: Events['labels'] }>(`/api/events/${encodeURIComponent(id)}`, { signal })
export const fetchEventStudies = (signal: AbortSignal) => get<EventStudies>('event-studies', {}, signal)
export interface LpBand { mean: number[]; se: number[]; mde: number[]; n: number[]; lo: number[]; hi: number[]; pre_t: number[] }
export interface LpShock { series: string; label: string; start: string; end: string; nonzero: number; sd: number }
export interface LpVariant { id: string; label: string; note: string; shock: LpShock; main: Record<string, LpBand> }
export interface LpType {
  available: boolean; label: string; reason?: string
  unit?: string; shock?: LpShock; exclude?: Range[]; target?: string; cells?: number; crit?: number
  main?: Record<string, LpBand>; all?: Record<string, LpBand>; variants?: LpVariant[]; limits?: string[]
  agents?: { cells: number; crit: number; main: Record<string, LpBand>; note: string } // 경제주체별 대표 지표(주 표본만)
}
export interface MonthlyLp {
  horizons: number[]; table: number[]; lags: number; pre: number[]; mde_factor: number
  groups: Groups; outcomes: Record<string, Outcome>; types: Record<string, LpType>
}
export const fetchMonthlyLp = (signal: AbortSignal) => get<MonthlyLp>('monthly-lp', {}, signal)

/** 경제주체별 대표 지표 한 개. recent = 끝에서 일 260·월 120·분기 40개(오름차순, 변환 전 원자료). 아직 수집 전이면 n 0, 날짜 null, recent [] */
export interface Indicator {
  id: string; group: string; label: string; unit: string; transform: 'log' | 'level'; freq: 'D' | 'M' | 'Q'; source: string
  start: string | null; end: string | null; n: number; first_seen: string | null; release: string | null; recent: [string, number][]
}
export interface Indicators { groups: Groups; indicators: Indicator[] }
export const fetchIndicators = (version: string | null, signal: AbortSignal) => get<Indicators>('indicators', { version }, signal)
/** 검토: 승인·기각·자동으로 되돌리기. 404 = 모르는 id(또는 경로가 아직 없음), 422 = 잘못된 값 */
/** 수집기 한 번 실행 결과(출처별). 409 = 이미 실행 중 */
export interface CollectSource { source: string; fetched?: number; new?: number; decisions?: number; skipped?: number; latest?: string | null; error?: string | null }
export interface CollectResult { ok: boolean; sources: CollectSource[] }
export const postCollect = () =>
  call<CollectResult>('/api/events/collect', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' })
export const postStatus = (id: string, status: Status) =>
  call<{ id: string; status: Status }>(`/api/events/${encodeURIComponent(id)}/status`, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ status }),
  })

// ── 일정(손으로 관리하는 공식 일정) ──

/** date·time은 기관 현지 기준, tz는 IANA 시간대. time이 있을 때만 at(UTC ISO)이 있다. 예상치·실제치는 없다 */
export interface CalendarEvent {
  id: string; date: string; time: string | null; tz: string; at: string | null; institution: string; type: string
  title: string; changed: boolean; note: string | null; source_url: string; checked: string
}
export interface Calendar { events: CalendarEvent[]; labels: { institution: Record<string, string>; source_note?: Record<string, string> }; notice: string }
export const fetchCalendar = (signal: AbortSignal) => get<Calendar>('calendar', {}, signal)

// ── 유사 사건(/api/echo). 기록이지 예측이 아니다 ──

export type Freq = 'daily' | 'monthly' | 'quarterly'
/** 일별 결과는 단위(percent·percentage points), 월간·분기는 seasonal·release도 있다 */
export interface EchoOutcome extends Outcome { seasonal?: boolean; release?: string | null }
export interface EchoCell { n: number; ratio_zero: number | null; ratio_all: number | null; cover: number | null; cover_exp?: number | null; rank: number | null }
export type EchoCheck = { available: boolean; reason?: string; n?: number; cells?: Record<string, Record<string, EchoCell>> }
/** 발표문 한 건: 제목과 원문 주소만(본문은 수록하지 않는다) */
export interface EchoDoc { source: string; kind: string; title: string; url: string }
export interface EchoTextMeta {
  model: string; dim: number; max_tokens: number; masked: boolean; top: number; gap: number; created: string
  types: Record<string, { n: number; with_text: number; source: string | null }>
  sources: Record<string, { label: string; note: string }>
  limits: string[]
}
export interface EchoMeta {
  k: number; ks: number[]; w_size: number; look: number; vol: number; cpi_lag: number
  gap?: Record<Freq, number>; min_past?: number // 표본 외 검증 결과의 조건(예전 API에는 없을 수 있다)
  features: Record<string, { label: string; unit: string; note: string }>
  horizons: Record<Freq, number[]>
  outcomes: Record<Freq, Record<string, EchoOutcome>>
  groups: Groups
  types: Record<string, {
    label: string; category: string | null; series: string; rule: string; size: boolean; unit: string | null; meaning: string; note?: string | null
    n: number; skipped: number; size_sd: number | null; events: { date: string; size: number | null; text?: boolean }[]
  }>
  now?: { date: string; cpi_month: string; features: Record<string, number | null> } // 없으면 '지금 일어난다면'을 못 쓴다
  check: Record<string, EchoCheck>
  limits: string[]
  text?: EchoTextMeta | null // 8단계. 옛 아티팩트에는 없다
  big?: EchoBigMeta | null
}
/** 큰 폭 변동(임계값의 몇 배): 7단계. 옛 아티팩트에는 없다 */
export interface EchoBigScore {
  n: number; rate: number; groups: number
  brier: { m0: number; mc: number; e: number; m1: number; m2: number }
  auc: Record<'m0' | 'v' | 'e' | 'm1' | 'm2', number | null>
  t: Record<'m1_m0' | 'm2_m1' | 'm2_m0' | 'e_m0', number | null> & { m1_mc?: number | null } // m1_mc는 옛 산출물에 없다
}
export interface EchoBigCheck { all: EchoBigScore | null; types: Record<string, EchoBigScore | null>; verified: { vol: boolean; echo: boolean }; coef: { m1: number[]; m2: number[] } | null }
export interface EchoBigMeta {
  q: number; win: number; lam: number; hs: number[]; series: string[]; min_train: number; t_star: number; k: number
  crits?: string[] // regime·both·text(텍스트가 있을 때). 옛 아티팩트에는 없다
  now: Record<string, { date: string; thr: (number | null)[]; v: (number | null)[] } | null> | null
  check: Record<string, Record<string, Record<string, EchoBigCheck>>> // 기준 → 지표 → 영업일(문자열) → 조합
  limits: string[]
  plain?: { min_days: number; step: number; types: string[]; check: Record<string, Record<string, EchoPlainCheck>> } | null // 9단계. 옛 산출물에는 없다
}
/** 전체 관측일 모형과 비교한 검증: 9단계 */
export interface EchoPlainScore { n: number; rate: number; groups: number; brier: Record<string, number>; t: Record<string, number | null>; auc?: Record<string, number | null>; excess?: number; t_excess?: number | null }
export interface EchoPlainCheck {
  days: EchoPlainScore | null
  events: { all: EchoPlainScore | null; types: Record<string, EchoPlainScore | null> }
  m1: { all: EchoPlainScore | null; types: Record<string, EchoPlainScore | null> }
  verified: { plain: boolean; event: Record<string, boolean> }
  coef: { a: number[]; x: number[] } | null
}
export interface EchoBigCell { thr: number; ratio: number | null; base: [number, number]; nb: [number, number]; p_vol: number | null; p_echo: number | null; p_plain?: number | null; ev_diff?: boolean }
export interface EchoBig {
  hs: number[]; q: number; win: number
  cells: Record<string, (EchoBigCell | null)[]> // 지표 → hs마다
  neighbors: Record<string, Record<string, (number | null)[]>>
}
export type EchoPaths = Record<string, (number | null)[]>
export interface EchoSummary { n: number[]; median: (number | null)[]; min: (number | null)[]; max: (number | null)[]; up: number[] }
export interface EchoResult {
  type: string; k: number; criterion: string; n_candidates: number; gap_days?: number
  query: { date: string; now: boolean; size: number | null; features: Record<string, number | null>; doc?: EchoDoc[] | null; lead?: string | null } & Record<Freq, EchoPaths | null>
  scale: Record<string, number>
  neighbors: ({ date: string; size: number | null; distance: number | null; d_size: number | null; d_regime: number | null; features: Record<string, number | null>; sim?: number | null; doc?: EchoDoc[] | null; lead?: string | null } & Record<Freq, EchoPaths>)[]
  summary: Record<Freq, Record<string, EchoSummary>>
  big?: EchoBig | null
}
export const fetchEchoMeta = (version: string | null, signal: AbortSignal) => get<EchoMeta>('echo/meta', { version }, signal)
export const fetchEcho = (version: string | null, p: { type: string; date: string; size: number | null; k: number; criterion?: 'both' | 'text' }, signal: AbortSignal) =>
  get<EchoResult>('echo', { type: p.type, date: p.date, size: p.size, k: p.k, criterion: p.criterion === 'text' ? 'text' : null, version }, signal)
