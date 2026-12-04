import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { asError, fetchCalendar, fetchEventStudies, type ApiError, type Calendar, type CalendarEvent, type EventStudies } from './api'
import { dLabel, daysLeft, dowOf, isReleased, monthTitle, shortDate, splitEvents } from './calendar'
import { ReactionSummary } from './IssueDetail'
import { usePoll } from './IssuesTab'
import { UVICORN, apiLine, kst, safeUrl, type UrlState } from './lib'

const NOW_MS = 60e3

/** 일정 탭: 다가오는 통화정책 회의(왼쪽 목록, 오른쪽 상세). 날짜는 기관 현지 기준 */
export function CalendarTab({ s, update, toTypes }: { s: UrlState; update: (p: Partial<UrlState>) => void; toTypes: (type: string) => void }) {
  const [data, setData] = useState<Calendar | null>(null)
  const [err, setErr] = useState<ApiError | null>(null)
  const [studies, setStudies] = useState<EventStudies | null>(null)
  const [studiesErr, setStudiesErr] = useState<ApiError | null>(null)
  const [retry, setRetry] = useState(0)
  const [sRetry, setSRetry] = useState(0)
  const [now, setNow] = useState(() => Date.now())
  const picked = useRef(false) // 사용자가 목록에서 골랐을 때만 상세 제목으로 초점
  const head = useRef<HTMLHeadingElement>(null)
  const top = useRef<HTMLHeadingElement>(null) // 탭 제목(다시 시도 뒤 초점)
  const retried = useRef(false) // 다시 시도 뒤 목록이 나오면 제목으로 초점
  const [pastOpen, setPastOpen] = useState(false)
  const lostFocus = useRef(false) // 고른 줄이 지난 일정으로 옮겨 가는 그리기에서 초점이 그 줄에 있었다

  useEffect(() => {
    const ctl = new AbortController()
    fetchCalendar(ctl.signal).then(setData, (e) => { if ((e as Error).name !== 'AbortError') setErr(asError(e)) })
    return () => ctl.abort()
  }, [retry])
  useEffect(() => {
    const ctl = new AbortController()
    fetchEventStudies(ctl.signal).then(setStudies, (e) => { if ((e as Error).name !== 'AbortError') setStudiesErr(asError(e)) })
    return () => ctl.abort()
  }, [sRetry])
  usePoll(() => setNow(Date.now()), NOW_MS)

  const { months, next, past } = splitEvents(data?.events ?? [], now)
  const all = data?.events ?? []
  const cur = s.cal ? all.find((e) => e.id === s.cal) : next[0]
  useEffect(() => {
    if (!picked.current) return
    picked.current = false
    head.current?.focus()
  }, [cur?.id, s.cal])
  useEffect(() => { if (data && retried.current) { retried.current = false; top.current?.focus() } }, [data])
  const curDone = !!cur && isReleased(cur, now)
  useEffect(() => { if (curDone) setPastOpen(true) }, [cur?.id, curDone]) // 고른 일정이 지난 일정이면 접힌 목록을 연다
  const was = useRef(false)
  if (curDone && !was.current && (document.activeElement as HTMLElement | null)?.dataset?.cal === cur?.id) lostFocus.current = true // 그리기 전(옛 DOM)에 읽는다
  useLayoutEffect(() => { // 1분 갱신으로 고른 줄이 지난 일정으로 넘어가면 줄이 새로 그려져 초점이 사라진다 → 상세 제목으로
    if (lostFocus.current) head.current?.focus()
    lostFocus.current = false
    was.current = curDone
  }, [curDone, cur?.id])
  const pick = (id: string) => {
    if (id === s.cal) return head.current?.focus() // 이미 고른 줄: 상태가 안 바뀌니 바로 초점
    picked.current = true
    update({ cal: id })
  }

  if (!data) {
    const off = err && (err.status === 404 || err.status === 0 || err.status >= 500)
    return (
      <section className="panel" aria-labelledby="cal-h">
        <h2 id="cal-h" ref={top} tabIndex={-1}>일정</h2>
        {!err ? <p className="dim" role="status">일정을 불러오는 중…</p> : (
          <div role="alert">
            <p>{off ? <><strong>일정 API에 연결할 수 없다.</strong> {apiLine(err)}</> : <><strong>API가 일정 요청을 거절했다.</strong> {apiLine(err)}</>}</p>
            {off && <p>API 서버 실행: <code>{UVICORN}</code></p>}
            <button type="button" className="btn" onClick={() => { setErr(null); setRetry((n) => n + 1); retried.current = true; top.current?.focus() }}>다시 시도</button>
          </div>
        )}
      </section>
    )
  }

  const inst = (e: CalendarEvent) => data.labels.institution[e.institution] ?? e.institution
  const row = (e: CalendarEvent) => {
    const done = isReleased(e, now)
    const sel = cur?.id === e.id
    const k = e.at ? kst(e.at) : null
    return (
      <li key={e.id}>
        <button type="button" className={sel ? 'cal-row sel' : 'cal-row'} aria-current={sel ? 'true' : undefined} onClick={() => pick(e.id)}
          data-cal={e.id}>
          <span className="cal-date num">{shortDate(e.date)}</span>
          <span className="cal-main">{e.title}</span>
          <span className="cal-marks">
            <b className="num">{dLabel(daysLeft(e, now))}</b>
            <span className="tag">{done ? '발표됨' : '발표 전'}</span>
            {k ? <span className="num">KST {k.date.slice(5)} {k.time}</span> : <span className="tag">시간 미정</span>}
            {e.changed && <span className="tag">변경</span>}
          </span>
        </button>
      </li>
    )
  }

  return (
    <div className="cal">
      <section className="panel cal-list" aria-labelledby="cal-h">
        <h2 id="cal-h" ref={top} tabIndex={-1}>통화정책 회의 일정</h2>
        <p className="dim small">날짜는 각 기관의 현지 날짜다. 발표 시각이 공식 일정에 없는 일정은 한국시간 날짜가 다를 수 있다. 남은 날도 각 기관 현지의 오늘 기준이라, 같은 날짜라도 기관에 따라 하루 다를 수 있다.</p>
        {!all.length ? <p className="dim" role="status">등록된 일정이 없다.</p> : (
          <>
            {!months.length && <p className="dim" role="status">발표 전 일정이 없다.</p>}
            {months.map((m) => (
              <section key={m.month}>
                <h3>{monthTitle(m.month)}</h3>
                <ul className="cal-ul">{m.events.map(row)}</ul>
              </section>
            ))}
            {past.length > 0 && (
              <details open={pastOpen} onToggle={(ev) => setPastOpen(ev.currentTarget.open)}>
                <summary>지난 일정 {past.length}건</summary>
                <ul className="cal-ul">{past.map(row)}</ul>
              </details>
            )}
          </>
        )}
      </section>
      <Detail e={cur} missing={!!s.cal && !cur} data={data} now={now} head={head} studies={studies} studiesErr={studiesErr}
        onRetry={() => { setStudiesErr(null); setSRetry((n) => n + 1) }} onAll={toTypes} inst={cur ? inst(cur) : ''} />
    </div>
  )
}

function Detail({ e, missing, data, now, head, studies, studiesErr, onRetry, onAll, inst }: {
  e: CalendarEvent | undefined; missing: boolean; data: Calendar; now: number; head: React.RefObject<HTMLHeadingElement | null>
  studies: EventStudies | null; studiesErr: ApiError | null; onRetry: () => void; onAll: (type: string) => void; inst: string
}) {
  if (!e) {
    return (
      <section className="panel" aria-labelledby="cd-h">
        <h2 id="cd-h" ref={head} tabIndex={-1}>일정 상세</h2>
        <p className="dim" role="status">{missing ? '이 일정을 찾을 수 없다.' : '고를 일정이 없다.'}</p>
      </section>
    )
  }
  const done = isReleased(e, now)
  const n = daysLeft(e, now)
  const k = e.at ? kst(e.at) : null
  const href = safeUrl(e.source_url)
  const note = data.labels.source_note?.[e.institution]
  return (
    <section className="panel cal-detail" aria-labelledby="cd-h">
      <h2 id="cd-h" ref={head} tabIndex={-1}>{e.title}</h2>
      <dl className="facts">
        <dt>기관</dt><dd>{inst}</dd>
        <dt>날짜</dt><dd>{e.date} ({dowOf(e.date)}) 현지 · {e.tz}</dd>
        <dt>시각</dt>
        <dd>{k ? `현지 ${e.time} · KST ${k.date.slice(5)} ${k.time}` : '시간 미정 — 공식 일정에 발표 시각이 없다'}</dd>
        <dt>남은 날</dt><dd>{dLabel(n)}{n === 0 && !done && ' (당일, 발표 전)'}</dd>
        <dt>상태</dt><dd>{done ? '발표됨' : '발표 전'}</dd>
        <dt>변경 여부</dt><dd>{e.changed ? '변경됨 (내용과 시점은 메모)' : '변경 없음'}</dd>
        {e.note && <><dt>메모</dt><dd>{e.note}</dd></>}
      </dl>
      <p>
        출처: {inst} · {href ? <a href={href} target="_blank" rel="noopener noreferrer">공식 일정 페이지 (새 탭)</a> : <span className="dim small cal-wrap">링크를 열 수 없다. 주소: {e.source_url}</span>}
        <span className="dim small"> · 확인일 {e.checked}</span>
      </p>
      {note && <p className="dim small">이용 조건: {note}</p>}
      <p className="note small">{data.notice}</p>
      <ReactionSummary type={e.type} data={studies} error={studiesErr} onRetry={onRetry} />
      {studies?.types[e.type]?.available && (
        <>
          <p className="dim small">과거 표본은 위에 적힌 기간까지다. 이번 회의가 포함됐거나 이번 결과를 예측한다는 뜻이 아니다.</p>
          <div className="ev-actions"><button type="button" className="btn" onClick={() => onAll(e.type)}>전체 분석 보기</button></div>
        </>
      )}
    </section>
  )
}
