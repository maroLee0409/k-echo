import { useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactNode } from 'react'
import { ApiError, asError, fetchEvent, fetchEventStudies, fetchEvents, postCollect, postStatus, type EventStudies, type Events, type IssueEvent, type Status } from './api'
import { Flow, IssueDetail, LlmNote, titleLang } from './IssueDetail'
import { Glyph, IssueMap } from './IssueMap'
import {
  DEFAULT_VIEW, STALE_DAYS, STATUSES, TONE, autoLine, chronological, clusterFlow, countBy, countryName, displayOrder, filterOf, foldClusters, isStale, kst, MAP_HOURS, byCount, markerEvents, markers, matches, neighbors, newIssues, pollDue,
  apiLine, relTime, relatedCountries, since, sortEvents, sourceList, sourceName, sourceText, statusName, summarizeCollect, typeForCategory, typeOfIssue, withStatus, withinHours, type Marker, type UrlState,
} from './lib'
import { TypeStudies } from './TypeStudies'

const LIMIT = 300 // 최근 300건(계약)
const EVENTS_POLL_MS = 60e3
const PHONE = '(max-width: 600px)' // 지도를 기본으로 접는 폭. 한 열 배치 경계(1100px)와는 다르다
const watchPhone = (cb: () => void) => { const m = matchMedia(PHONE); m.addEventListener('change', cb); return () => m.removeEventListener('change', cb) }
const usePhone = () => useSyncExternalStore(watchPhone, () => matchMedia(PHONE).matches)
// 404 = 엔드포인트가 아직 없음, 0·5xx = API 꺼짐(개발 서버 프록시는 500)
const isOff = (e: ApiError) => e.status === 404 || e.status === 0 || e.status >= 500
// 내용이 같으면 이전 객체를 그대로 쓴다(매분 갱신에 지도·목록이 다시 그려지지 않게)
const same = <T,>(a: T | undefined, b: T): T => (a !== undefined && JSON.stringify(a) === JSON.stringify(b) ? a : b)
// GDELT 이용 조건: 자료를 쓰는 곳에 GDELT Project 인용과 누리집 링크를 반드시 단다
const GdeltCredit = () => (
  <p className="small credit">
    해외 언론 항목: <a href="https://www.gdeltproject.org/" target="_blank" rel="noopener noreferrer">The GDELT Project (gdeltproject.org)<span className="sr-only"> (새 탭)</span></a>
  </p>
)
const hasGdelt = (d: Events | null) => !!d?.events.some((e) => e.source === 'gdelt')

/** every ms마다 fn. 탭이 숨겨져 있으면 쉬고, 다시 보이면 밀린 갱신을 바로 한 번 한다(pollDue) */
export function usePoll(fn: () => void, every: number) {
  const ref = useRef(fn)
  useEffect(() => { ref.current = fn })
  useEffect(() => {
    let last = Date.now()
    const tick = () => {
      if (!pollDue(document.hidden, last, Date.now(), every)) return
      last = Date.now()
      ref.current()
    }
    const id = setInterval(tick, 5e3)
    document.addEventListener('visibilitychange', tick)
    return () => {
      clearInterval(id)
      document.removeEventListener('visibilitychange', tick)
    }
  }, [every])
}

interface Props {
  s: UrlState
  update: (p: Partial<UrlState>) => void
  toScenario: () => void
  closeIssue: () => void
  jump: boolean // 일정 탭에서 왔다: 자료가 그려지면 유형별 과거 반응으로 이동하고 신호를 지운다
  onJumped: () => void
}

/** 상세가 가리키는 이슈를 id로 따로 받은 결과(성공이면 event, 실패면 err) */
type Pulled = { id: string; event?: IssueEvent; labels?: Events['labels']; err?: ApiError }

export interface Review {
  run: (e: IssueEvent, to: Status) => void
  busy: Record<string, boolean>
  errs: Record<string, string>
}

/** 이슈 탭: 불러오기, 매분 갱신, 연결 안 됨, 검토(낙관적 갱신). 불러온 뒤의 화면은 IssuesView */
export function IssuesTab({ s, update, toScenario, closeIssue, jump, onJumped }: Props) {
  const [data, setData] = useState<Events | null>(null) // 화면의 목록
  const [latest, setLatest] = useState<Events | null>(null) // 마지막으로 받은 목록(보일 새 이슈가 있으면 data보다 앞선다)
  const [pollErr, setPollErr] = useState<ApiError | null>(null)
  const [now, setNow] = useState(Date.now)
  const [error, setError] = useState<ApiError | null>(null)
  const [studies, setStudies] = useState<EventStudies | null>(null)
  const [studiesErr, setStudiesErr] = useState<ApiError | null>(null)
  const [retry, setRetry] = useState(0) // 처음·지금 수집 뒤·연결 복구: 이슈와 연구를 다시 받는다
  const [sRetry, setSRetry] = useState(0) // 연구만 다시 받는다(과거 반응의 다시 시도)
  const [busy, setBusy] = useState<Record<string, boolean>>({})
  const [errs, setErrs] = useState<Record<string, string>>({})
  const [pulled, setPulled] = useState<Pulled | null>(null) // id로 따로 받은 이슈

  // 처음, 다시 시도, '지금 수집' 뒤: 바로 반영
  useEffect(() => {
    const ctl = new AbortController()
    const fail = (set: (e: ApiError) => void) => (e: unknown) => { if ((e as Error).name !== 'AbortError') set(asError(e)) }
    fetchEvents(LIMIT, ctl.signal).then((r) => { setData(r); setLatest(r); setPollErr(null) }, fail(setError))
    return () => ctl.abort()
  }, [retry])
  useEffect(() => {
    const ctl = new AbortController()
    fetchEventStudies(ctl.signal).then(setStudies, (e) => { if ((e as Error).name !== 'AbortError') setStudiesErr(asError(e)) })
    return () => ctl.abort()
  }, [retry, sRetry])

  // 매분: 받아 두기만 한다. 실패해도 화면은 그대로 두고 수집 칸에 알린다. 처음부터 못 받았으면 API가 돌아왔는지만 본다
  usePoll(() => {
    setNow(Date.now())
    if (!data) {
      if (error) fetchEvents(1).then(() => { setError(null); setStudiesErr(null); setRetry((n) => n + 1) }, () => {})
      return
    }
    fetchEvents(LIMIT).then(
      (r) => { setPollErr(null); setLatest((l) => ({ ...r, events: same(l?.events, r.events), labels: same(l?.labels, r.labels) })) },
      (e) => setPollErr(asError(e)),
    )
  }, EVENTS_POLL_MS)

  // 지금 조건에 보일 새 이슈가 없으면 조용히 반영(상태·수집 시각 등). 있으면 '새 이슈 n건' 버튼을 누를 때까지 목록을 그대로 둔다
  const fresh = data && latest && latest !== data ? newIssues(data.events, latest.events, filterOf(s)).length : 0
  useEffect(() => {
    if (data && latest && latest !== data && !fresh) setData(latest)
  }, [data, latest, fresh])

  // 상세가 가리키는 이슈가 받은 목록에 없으면(공유 링크·최근 목록 밖) id로 찾는다
  const listed = (d: Events | null) => !!s.issue && !!d?.events.some((e) => e.id === s.issue)
  const lookup = !!s.issue && !!data && !listed(data) && !listed(latest)
  useEffect(() => {
    if (!lookup || !s.issue) return
    const ctl = new AbortController()
    const id = s.issue
    fetchEvent(id, ctl.signal).then((r) => setPulled({ id, event: r.event, labels: r.labels }), (err) => { if ((err as Error).name !== 'AbortError') setPulled({ id, err: asError(err) }) })
    return () => ctl.abort()
  }, [lookup, s.issue, retry])

  // 검토: 먼저 화면을 바꾸고, 실패하면 되돌리고 그 자리에 알린다. 한 건씩(진행 중엔 버튼을 잠근다)
  const setEv = (id: string, st: Status) => {
    const f = (d: Events | null) => d && { ...d, events: withStatus(d.events, id, st) }
    setData(f)
    setLatest(f)
    setPulled((p) => (p?.event?.id === id ? { ...p, event: { ...p.event, status: st } } : p))
  }
  const without = (m: Record<string, unknown>, id: string) => Object.fromEntries(Object.entries(m).filter(([k]) => k !== id))
  const review: Review = {
    busy, errs,
    run: (e, to) => {
      const from = e.status
      setEv(e.id, to)
      setBusy((b) => ({ ...b, [e.id]: true }))
      setErrs((x) => without(x, e.id) as Record<string, string>)
      postStatus(e.id, to)
        .then((r) => setEv(e.id, r.status), (err) => {
          const a = asError(err)
          setEv(e.id, from)
          const why = a.status === 404 && a.detail === 'Not Found' ? '검토 API(POST /api/events/{id}/status)가 아직 연결되지 않았다.'
            : apiLine(a)
          const name = (x: Status) => statusName(data?.labels.status, x)
          setErrs((x) => ({ ...x, [e.id]: `상태 변경(${name(from)} → ${name(to)})에 실패해 ${name(from)} 상태로 되돌렸다. ${why}` }))
        })
        .finally(() => setBusy((b) => without(b, e.id) as Record<string, boolean>))
    },
  }

  const off = error && isOff(error)
  const noNotes = data && !data.events.some((e) => e.note)
  return (
    <div className={s.issue && data && !error ? 'iss has-detail' : 'iss'}>
      <p className="note">
        공식 출처와 뉴스({data ? sourceList(data.labels.source) : '중앙은행·정부 공보'})에서 제목과 링크만 모은다. 범주·국가·방향·중요도와 관련 기사 묶음은
        규칙(키워드)으로 자동 분류했고, 승인·기각은 아래에서 사람이 한다.
        검토는 다음 모형 실행 때 유형별 과거 반응 추정에 반영된다: 기각한 이슈의 날짜는 그 유형의 사건에서 빠진다. 승인한 이슈의 날짜는 날짜만 있으면 되는 관세·무역 유형에만 더해지고,
        크기 자료가 필요한 유형에는 더할 수 없다.
      </p>
      {data?.labels.source_note && Object.keys(data.labels.source_note).length > 0 && (
        <details className="small">
          <summary>출처별 이용 조건</summary>
          <ul className="plain">
            {Object.entries(data.labels.source_note).map(([x, n]) => <li key={x}>{sourceName(data.labels.source, x)}: {n}</li>)}
          </ul>
        </details>
      )}
      {hasGdelt(data) && <GdeltCredit />}
      {noNotes && (
        <p className="dim small">
          LLM 단계(한국어 제목, 범주·종류 제안)는 아직 실행하지 않았다. 호출마다 비용이 들어 화면이 아니라 명령줄에서 실행한다: <code>python -m kedt.annotate</code>
        </p>
      )}
      {error ? (
        <section className="panel" role="status" aria-labelledby="iss-off-h">
          <h2 id="iss-off-h">{off ? '이슈 피드가 아직 연결되지 않았다' : 'API가 이슈 요청을 거절했다'}</h2>
          <p className="lede">
            {off ? 'API에 이슈 목록(/api/events)이 아직 없거나 API 서버에 연결할 수 없다. ' : ''}시나리오와 검증·한계 탭은 이와 상관없이 쓸 수 있다.
          </p>
          <p className="dim small">응답: {apiLine(error)} · API가 돌아오면 1분 안에 저절로 다시 불러온다.</p>
          <button type="button" className="btn" onClick={() => { setError(null); setData(null); setLatest(null); setStudiesErr(null); setRetry((n) => n + 1) }}>다시 시도</button>
        </section>
      ) : !data ? (
        <p className="dim" role="status">이슈를 불러오는 중…</p>
      ) : (
        <>
          <CollectBar data={latest ?? data} now={now} pollErr={pollErr} onDone={() => { setStudiesErr(null); setRetry((n) => n + 1) }} />
          <IssuesView
            data={data} latest={latest} pulled={pulled} s={s} update={update} toScenario={toScenario} closeIssue={closeIssue} jump={jump} onJumped={onJumped} review={review}
            studies={studies} studiesErr={studiesErr} onRetry={() => { setStudiesErr(null); setSRetry((n) => n + 1) }}
            now={now} fresh={fresh} onFresh={() => latest && setData(latest)}
          />
        </>
      )}
    </div>
  )
}

/** 자동 수집 상태, 마지막 수집 시각(KST, 얼마 전), '지금 수집' 버튼, 실행 결과(출처별), 오래된 수집 안내 */
export function CollectBar({ data, now, pollErr, onDone }: { data: Events; now: number; pollErr: ApiError | null; onDone: () => void }) {
  const [busy, setBusy] = useState(false)
  const [res, setRes] = useState<ReturnType<typeof summarizeCollect> | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const col = data.collected
  const sl = (x: string) => sourceName(data.labels.source, x)
  const when = (iso: string | null | undefined) => {
    const k = iso ? kst(iso) : null
    return k ? `${k.date} ${k.time} KST (${since(iso, now)?.text})` : '기록 없음'
  }
  const run = () => {
    setBusy(true)
    setErr(null)
    setRes(null)
    postCollect()
      .then((r) => { setRes(summarizeCollect(r, sl)); onDone() }, (e) => {
        const a = asError(e)
        setErr(a.status === 409 ? '이미 수집이 진행 중이다. 잠시 뒤에 다시 누른다.'
          : a.status === 404 && a.detail === 'Not Found' ? '수집 API(POST /api/events/collect)가 아직 연결되지 않았다.'
          : `수집하지 못했다: ${apiLine(a)}`)
      })
      .finally(() => setBusy(false))
  }
  const age = since(col?.latest, now)
  const auto = autoLine(col?.auto, now)
  return (
    <section className="panel collect" aria-labelledby="col-h">
      <div className="panel-head">
        <h2 id="col-h">수집 <span className="dim small">마지막 수집: {col ? when(col.latest) : 'API가 아직 알려 주지 않는다'}</span></h2>
        <button type="button" className="btn" onClick={run} disabled={busy} aria-busy={busy}>{busy ? '수집 중…' : '지금 수집'}</button>
      </div>
      <p className="small auto-line">
        {auto ?? '자동 수집 꺼짐: 새 이슈는 \'지금 수집\'을 눌러야 들어온다.'}
        {pollErr && <span className="dim"> · 목록 자동 갱신 실패({apiLine(pollErr)}), 1분 뒤 다시 시도</span>}
      </p>
      {col && isStale(col.latest, now) && (
        <p className="note">
          {age ? `마지막 수집이 ${Math.floor(age.days)}일 전이다.` : '수집 기록이 없다.'} 유럽중앙은행과 일본은행 피드는 최근 3~4주 치만 담고 있어,
          적어도 {STALE_DAYS}일에 한 번은 수집해야 그 사이의 결정을 놓치지 않는다.
        </p>
      )}
      {col?.by_source && Object.keys(col.by_source).length > 0 && (
        <details className="small">
          <summary>출처별 마지막 수집</summary>
          <ul className="plain">{Object.entries(col.by_source).map(([x, t]) => <li key={x}>{sl(x)}: {when(t)}</li>)}</ul>
        </details>
      )}
      <div role="status">
        {err && <p className="review-err">{err}</p>}
        {res && (
          <>
            <p className="small">방금 수집: {res.head}. 목록을 다시 불러왔다.</p>
            <ul className="plain small">
              {res.lines.map((l) => <li key={l.source} className={l.error ? 'review-err' : undefined}>{l.label}: {l.text}</li>)}
            </ul>
          </>
        )}
      </div>
    </section>
  )
}

/** 분절 토글(네이티브 라디오) */
function Seg<T extends string>({ name, legend, hideLegend, value, opts, onChange }: {
  name: string; legend: string; hideLegend?: boolean; value: T; opts: [T, ReactNode][]; onChange: (v: T) => void
}) {
  return (
    <fieldset className="seg">
      <legend className={hideLegend ? 'sr-only' : undefined}>{legend}</legend>
      {opts.map(([k, label]) => (
        <label key={k}>
          <input type="radio" name={name} value={k} checked={value === k} onChange={() => onChange(k)} />
          <span>{label}</span>
        </label>
      ))}
    </fieldset>
  )
}

export function IssuesView({ data, latest, pulled, s, update, toScenario, closeIssue, jump, onJumped, review, studies, studiesErr, onRetry, now, fresh, onFresh }: Props & {
  data: Events; latest: Events | null; pulled: Pulled | null; review: Review; studies: EventStudies | null; studiesErr: ApiError | null
  onRetry: () => void; now: number; fresh: number; onFresh: () => void
}) {
  const L = data.labels
  const evs = data.events
  const { cats, chipN, statusN, onMap, shown } = useMemo(() => {
    // 범주 순서 = API labels 순서, 거기 없는 범주는 뒤에
    const cats = [...new Set([...Object.keys(L.category), ...evs.map((e) => e.category)])]
    // 건수: 검토 상태 = 종류·출처·한국, 범주 칩 = + 검토 상태
    const base = evs.filter((e) => matches(e, { kind: s.kind, src: s.src, kr: s.kr }))
    const byStatus = base.filter((e) => matches(e, { status: s.status }))
    const onMap = byStatus.filter((e) => matches(e, { cat: s.cat }))
    const shown = onMap.filter((e) => matches(e, { pick: s.pick }))
    return { cats, chipN: countBy(byStatus, 'category'), statusN: countBy(base, 'status'), onMap, shown }
  }, [evs, L, s.kind, s.src, s.kr, s.status, s.cat, s.pick])
  // 지도는 최근 24시간만 센다. now가 매분 바뀌어도 표식 내용이 같으면 이전 배열을 그대로 써서 지도를 다시 그리지 않는다
  const win = useMemo(() => withinHours(onMap, now, MAP_HOURS), [onMap, now])
  const msRef = useRef<Marker[]>([])
  msRef.current = same(msRef.current, useMemo(() => markers(win), [win]))
  const ms = msRef.current
  const folds = useMemo(() => foldClusters(sortEvents(shown, s.sort)), [shown, s.sort])
  const order = useMemo(() => displayOrder(folds), [folds]) // 이전·다음 이슈의 순서(화면에 보이는 순서)

  // 좁은 화면: 지도는 접어 두고 버튼으로 연다(접혀 있으면 차트를 그리지 않는다)
  const narrow = usePhone()
  const [mapOpen, setMapOpen] = useState(false)
  const showMap = !narrow || mapOpen

  // 표식 → 이슈 목록 창(필터를 걸지 않는다). 열면 창 제목으로, 닫으면 그 표식의 글 버튼으로 초점
  const [mk, setMk] = useState<string | null>(null)
  const mkHead = useRef<HTMLHeadingElement>(null)
  const m = ms.find((x) => x.key === mk)
  useEffect(() => { if (mk) mkHead.current?.focus() }, [mk])
  const closeMk = () => {
    setMk(null)
    document.getElementById(`mk-btn-${mk}`)?.focus()
  }
  // 열린 창의 국가가 표식에서 빠지면(24시간 밖) mk를 지운다. 초점이 창 안에 있었으면 지도 제목으로(DOM이 바뀌기 전 렌더에서 확인)
  const gone = !!mk && !m
  const hadFocus = useRef(false)
  if (gone) hadFocus.current = !!document.getElementById('mk-win')?.contains(document.activeElement)
  useLayoutEffect(() => {
    if (!gone) return
    setMk(null)
    if (hadFocus.current) document.getElementById('map-h')?.focus()
  }, [gone])
  const toggleMk = (x: Marker) => (mk === x.key ? closeMk() : setMk(x.key))

  // 새 이슈 보이기: 목록을 맨 위로, 초점은 목록 제목(버튼은 사라진다)
  const listRef = useRef<HTMLElement>(null)
  const headRef = useRef<HTMLHeadingElement>(null)
  const showFresh = () => {
    onFresh()
    listRef.current?.scrollTo({ top: 0 })
    headRef.current?.focus({ preventScroll: true })
    headRef.current?.scrollIntoView({ block: 'nearest' })
  }

  // 목록에서 상세를 열 때 스크롤 위치와 연 버튼을 기억했다가, 목록으로 돌아오면(버튼·뒤로 가기) 되돌린다
  const pos = useRef<{ y: number; top: number; back: string[] } | null>(null)
  const open = (id: string, back: string[]) => {
    if (!s.issue) pos.current = { y: scrollY, top: listRef.current?.scrollTop ?? 0, back }
    update({ issue: id }) // 상세 안에서 다른 이슈로 가는 것은 기록을 늘리지 않는다(App)
  }
  const was = useRef(s.issue)
  const moved = useRef(false) // 이슈 탭을 열고 나서 issue가 바뀐 적이 있나(상세 제목 초점은 그때만)
  if (s.issue !== was.current) moved.current = true
  useLayoutEffect(() => {
    if (was.current && !s.issue) {
      const p = pos.current
      if (p) {
        scrollTo(0, p.y)
        if (listRef.current) listRef.current.scrollTop = p.top
      }
      const el = [...(p?.back ?? []), `ev-open-${was.current}`, 'list-h'].map((i) => document.getElementById(i)).find(Boolean)
      el?.focus({ preventScroll: !!p })
    }
    was.current = s.issue
  }, [s.issue])

  // 상세: 이슈 id로 찾는다(화면 목록 → 마지막으로 받은 목록 → id로 받은 것). 갱신으로 목록이 바뀌어도 id가 같으면 그대로
  const got = pulled?.id === s.issue ? pulled : null
  const cur = s.issue ? evs.find((e) => e.id === s.issue) ?? latest?.events.find((e) => e.id === s.issue) ?? got?.event : undefined
  useEffect(() => {
    if (!jump) return
    const el = document.getElementById('types-h')
    el?.scrollIntoView({ block: 'start' })
    el?.focus()
    onJumped()
  }, [jump])
  const toTypes = (type: string) => {
    update({ type })
    const el = document.getElementById('types-h')
    el?.scrollIntoView({ block: 'start' })
    el?.focus()
  }

  const total = evs.length
  const cl = (c: string) => L.category[c] ?? c
  const typeOf = (c: string) => (studies ? typeForCategory(studies.types, c) : null)
  const withType = (c: string) => { const t = typeOf(c); return t ? { type: t } : {} }
  const hasStudy = (e: IssueEvent) => { const t = typeOfIssue(e, studies?.types); return !!t && !!studies?.types[t]?.available }
  const filtered = s.cat.length > 0 || s.kind !== 'all' || s.src !== 'all' || s.kr || s.status !== 'all' || s.pick !== null
  const samePick = (x: Marker) => s.pick === x.country
  const pickOnly = (x: Marker) => update({ pick: samePick(x) ? null : x.country })

  return (
    <>
      <section className="panel iss-filters" aria-label="이슈 필터">
        <div role="group" aria-labelledby="cat-l" className="cat-group">
          <span id="cat-l" className="dim small">범주 <span className="sr-only">(여러 개 선택, 선택하지 않으면 전체)</span></span>
          {cats.map((c) => {
            const on = s.cat.includes(c)
            return (
              <button
                key={c}
                type="button"
                className="cat-chip"
                aria-pressed={on}
                onClick={() => update({ cat: cats.filter((x) => (x === c ? !on : s.cat.includes(x))), ...(on ? {} : withType(c)) })}
              >
                <Glyph cat={c} /> {cl(c)} <span className="n">{chipN[c] ?? 0}<span className="sr-only">건</span></span>
              </button>
            )
          })}
        </div>
        <div className="filter-row">
          <Seg name="src" legend="출처" value={s.src} onChange={(src) => update({ src })} opts={[['all', '전체'], ['official', '공식 발표'], ['news', '뉴스']]} />
          <Seg name="kind" legend="종류" hideLegend value={s.kind} onChange={(kind) => update({ kind })} opts={[['all', '전체'], ['decision', '정책 결정만']]} />
          <button type="button" className="cat-chip" aria-pressed={s.kr} onClick={() => update({ kr: !s.kr })}>한국 관련만</button>
          <Seg name="sort" legend="정렬" value={s.sort} onChange={(sort) => update({ sort })} opts={[['new', '최신'], ['imp', '규칙 기반 중요도']]} />
          <Seg
            name="status" legend="검토" value={s.status} onChange={(status) => update({ status })}
            opts={(['all', ...STATUSES] as const).map((k): [Status | 'all', ReactNode] => [k, <>
              {k === 'all' ? '전체' : statusName(L.status, k)} <span className="dim">{k === 'all' ? Object.values(statusN).reduce((a, b) => a + b, 0) : statusN[k] ?? 0}</span>
            </>])}
          />
        </div>
      </section>

      <div className="iss-layout">
        <section className="panel iss-map" aria-labelledby="map-h">
          <div className="panel-head">
            <h2 id="map-h" tabIndex={-1}>관련 국가 · 최근 24시간</h2>
            {narrow && (
              <button
                type="button" className="btn" aria-expanded={mapOpen} aria-controls={mapOpen ? 'map-body' : undefined}
                onClick={() => { setMapOpen(!mapOpen); setMk(null) }}
              >
                {mapOpen ? '지도 접기' : '지도 보기'}
              </button>
            )}
          </div>
          {showMap && (
            <div id="map-body">
              <p className="dim small">
                표식 = 최근 24시간 이슈의 국가다. 중앙은행은 그 은행이 있는 국가, 연방관보는 제목이 가리키는 상대국(하나일 때만, 아니면 미국), 뉴스는 제목이 언급한 국가다(사건이 일어난 곳이나 영향권이 아니다). 모양·색 = 그 국가에서 규칙 기반 중요도가 가장 높은 이슈의 범주다(키워드 규칙의 점수이지 시장 영향의 크기가 아니다). 숫자와 크기 = 건수.
                모양·색은 위 범주 칩과 같고, 칩으로 범주를 고르면 지도도 그 범주만 센다. 표식이나 아래 버튼을 누르면 그 이슈 목록이 지도 아래에 열린다. 타임라인은 <b>이 국가만 보기</b>를 눌러야 좁혀진다.
              </p>
              <IssueMap ms={ms} labels={L} pick={s.pick} onPick={toggleMk} view={s.map ?? DEFAULT_VIEW} onView={(map) => update({ map })} />
              <p className="dim small" role="status">{ms.length === 0 ? '최근 24시간 안에 지금 조건에 맞는 이슈가 없어 지도가 비어 있다.' : ''}</p>
              {m && (
                <section id="mk-win" className="mk-win" aria-labelledby="mk-h">
                  <h3 id="mk-h" ref={mkHead} tabIndex={-1}>{countryName(m.country)} · 최근 24시간 {m.count}건</h3>
                  <p className="dim small">지도는 최근 24시간만 센다. 타임라인은 불러온 전부를 보인다.</p>
                  <ul className="evs">
                    {sortEvents(markerEvents(win, m.country), 'imp').map((e) => (
                      <li key={e.id} className="mk-item">
                        <Glyph cat={e.category} />
                        <time dateTime={e.published}>{relTime(e.published, now)}</time>
                        <button
                          id={`mk-open-${e.id}`} type="button" className="link" lang={titleLang(e.title)}
                          onClick={() => open(e.id, [`mk-open-${e.id}`, `mk-btn-${m.key}`])}
                        >
                          {e.title}
                        </button>
                      </li>
                    ))}
                  </ul>
                  <div className="ev-actions">
                    <button type="button" className="btn btn-sm" onClick={() => pickOnly(m)}>{samePick(m) ? '필터 해제' : '이 국가만 보기'}</button>
                    <button type="button" className="btn btn-sm" onClick={closeMk}>닫기</button>
                  </div>
                </section>
              )}
              {ms.length > 0 && <ul className="marker-list" aria-label="지도 표식">
                {byCount(ms).map((x) => (
                  <li key={x.key}>
                    <button
                      id={`mk-btn-${x.key}`} type="button" className="cat-chip" aria-expanded={mk === x.key} aria-controls={mk === x.key ? 'mk-win' : undefined}
                      onClick={() => toggleMk(x)}
                    >
                      <Glyph cat={x.category} /> {countryName(x.country)} <span className="n">{x.count}<span className="sr-only">건</span></span>
                    </button>
                  </li>
                ))}
              </ul>}
            </div>
          )}
        </section>

        {s.issue && (
          <IssueDetail
            id={s.issue} e={cur} miss={got?.err ?? null} L={cur && !evs.includes(cur) && got?.labels ? got.labels : L} now={now}
            flow={cur ? clusterFlow(evs, cur) : []} nav={cur ? neighbors(order, cur.id) : null} type={cur ? typeOfIssue(cur, studies?.types) : null} studies={studies} studiesErr={studiesErr}
            review={review} autoFocus={moved.current} onBack={closeIssue} onOpen={(id) => update({ issue: id })} onAll={toTypes} onRetry={onRetry} toScenario={toScenario}
          />
        )}
        {/* 상세가 열린 동안은 숨기기만 한다(관련 기사 펼침·DOM이 남아 초점을 돌려줄 수 있다) */}
        <section ref={listRef} hidden={!!s.issue} className="panel iss-list" aria-labelledby="list-h" tabIndex={0}>
          <div className="fresh-wrap" aria-live="polite">
            {fresh > 0 && (
              <button type="button" className="btn fresh" onClick={showFresh}>새 이슈 {fresh}건<span className="sr-only"> — 목록 맨 위에 보이기</span></button>
            )}
          </div>
          <div className="panel-head">
            <h2 id="list-h" ref={headRef} tabIndex={-1}>타임라인 <span className="dim small">{s.sort === 'imp' ? '규칙 기반 중요도 순' : '최신 순'} · 시각은 한국시간(KST)</span></h2>
          </div>
          <p className="dim small" role="status">
            불러온 이슈 {total}건 중 {shown.length}건 표시{folds.length < shown.length ? `(관련 기사 묶음 ${folds.length}줄)` : ''}
            {total >= LIMIT ? ` · 최근 ${LIMIT}건까지만 불러온다` : ''}
          </p>
          {hasGdelt(data) && <GdeltCredit />}
          <p className="dim small">승인·기각은 제목을 눌러 연 상세에서 한다. 바로 저장되고, 유형별 추정에는 모형을 다시 만들 때(<code>python -m kedt.model</code>) 반영된다.</p>
          {s.pick && (
            <p className="pick">
              지도에서 고름: {countryName(s.pick)}{' '}
              <button type="button" className="btn" onClick={() => update({ pick: null })}>필터 해제</button>
            </p>
          )}
          {total === 0 ? (
            <p className="dim">아직 수집된 이슈가 없다.</p>
          ) : shown.length === 0 ? (
            <p className="dim">
              조건에 맞는 이슈가 없다.{' '}
              {filtered && <button type="button" className="link" onClick={() => update({ cat: [], kind: 'all', src: 'all', kr: false, status: 'all', pick: null })}>모든 필터 해제</button>}
            </p>
          ) : (
            <ol className="evs">
              {folds.map(({ key, head, rest }) => (
                <Item key={key} e={head} L={L} now={now} study={hasStudy(head)} onOpen={() => open(head.id, [`ev-open-${head.id}`])}>
                  {rest.length > 0 && (
                    <details className="related">
                      <summary>관련 기사 {rest.length}건 · 시간순 전개</summary>
                      <Flow items={chronological([head, ...rest])} L={L} onOpen={(id) => open(id, [`fl-open-${id}`])} idPrefix="fl-open-" />
                    </details>
                  )}
                </Item>
              ))}
            </ol>
          )}
        </section>

        <div className="iss-types">
          <TypeStudies data={studies} error={studiesErr} type={s.type} onType={(type) => update({ type })} />
        </div>
      </div>
    </>
  )
}

function Item({ e, L, now, study, onOpen, children }: {
  e: IssueEvent; L: Events['labels']; now: number; study: boolean; onOpen: () => void; children?: ReactNode
}) {
  const a = e.analysis
  const k = kst(e.published)
  const cs = relatedCountries(e)
  return (
    <li className={`ev st-${e.status}`}>
      <div className="ev-meta">
        <time dateTime={e.published} title={k ? `${k.date} ${k.time} KST` : undefined}>{relTime(e.published, now)}</time>
        <span>{sourceText(sourceName(L.source, e.source), a?.publisher)}</span>
        <span className="ev-cat"><Glyph cat={e.category} />{L.category[e.category] ?? e.category}</span>
        {cs.length > 0 && <span>관련 국가: {cs.join(', ')}</span>}
        {e.kind !== 'news' && <span className="badge">공식 발표</span>}
        {e.kind === 'decision' && <span className="badge">정책 결정</span>}
        {a?.direction_label && <span className="tag">{a.direction_label}</span>}
        {a?.tone && <span className="tag">{TONE[a.tone] ?? a.tone}</span>}
        {a?.korea === 2 && <span className="tag">한국 관련</span>}
        {study && <span className="tag">과거 반응 있음</span>}
        <span className="status">{statusName(L.status, e.status)}</span>
      </div>
      <button id={`ev-open-${e.id}`} type="button" className="ev-title" onClick={onOpen}>
        <span lang={titleLang(e.title)}>{e.title}</span>
      </button>
      <LlmNote e={e} L={L} />
      {children}
    </li>
  )
}
