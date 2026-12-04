import { useEffect, useRef } from 'react'
import type { ApiError, EventStudies, Events, IssueEvent } from './api'
import { Glyph } from './IssueMap'
import type { Review } from './IssuesTab'
import { TONE, apiLine, kst, relatedCountries, reaction, safeUrl, sampleText, since, sourceName, sourceText, statusActions, statusName, windowText } from './lib'

const HANGUL = /[가-힣]/
/** 한글이 없는 제목은 영어로 읽히게 */
export const titleLang = (s: string) => (HANGUL.test(s) ? undefined : 'en')

/** LLM 제안 한 줄(타임라인 카드와 상세가 같이 쓴다) */
export function LlmNote({ e, L }: { e: IssueEvent; L: Events['labels'] }) {
  const n = e.note
  if (!n) return null
  return (
    <p className="llm">
      <span className="llm-tag">LLM 제안 · 미검토 · {n.model}</span> {n.title_ko}
      {n.category !== e.category && <> · 제안 범주: {L.category[n.category] ?? n.category}</>}
      {n.kind !== e.kind && <> · 제안 종류: {L.kind[n.kind] ?? n.kind}</>}
    </p>
  )
}

/**
 * 같은 유형의 과거 한국 시장 반응(주 결과의 첫 시차, 90% 구간). 이슈가 아니라 유형 id와 연구 자료만 받아서 일정 화면도 쓸 수 있다.
 * type: null = 연결된 연구 없음, undefined = 연구 목록을 받기 전이라 모름
 */
export function ReactionSummary({ type, data, error, onRetry }: {
  type: string | null | undefined; data: EventStudies | null; error: ApiError | null; onRetry: () => void
}) {
  const t = type && data ? data.types[type] : undefined
  const h = data?.horizons[0] ?? 1
  const r = t?.available && data ? reaction(t, data.outcomes) : null
  return (
    <section aria-labelledby="rx-h">
      <h3 id="rx-h" tabIndex={-1}>같은 유형의 과거 한국 시장 반응</h3>
      {type === null || (data && !t) ? (
        <p className="dim" role="status">연결된 사건 연구 없음</p>
      ) : error?.status === 404 ? (
        <p className="dim" role="status">아직 준비되지 않았다. API에 유형별 사건 연구(/api/event-studies)가 아직 없다.</p>
      ) : error ? (
        <div role="status">
          <p className="dim">과거 반응을 불러오지 못했다: {apiLine(error)}</p>
          <button type="button" className="btn" onClick={() => { onRetry(); document.getElementById('rx-h')?.focus() }}>다시 시도</button>
        </div>
      ) : !data || !t ? (
        <p className="dim" role="status">불러오는 중…</p>
      ) : !r ? (
        <p className="dim" role="status">{t.label}: {t.reason ?? '아직 결과가 없다.'}</p>
      ) : (
        <>
          <p className="small"><strong>{t.label}</strong> · 시차 {h}영업일(첫 시차), 평균 반응과 90% 구간</p>
          <ul className="rx">
            {r.rows.map((x) => (
              <li key={x.id}>
                <span className="rx-name">{x.label}</span>
                {x.value === null ? <span className="dim">자료 없음</span> : (
                  <>
                    <b className="num est">{x.value}</b>
                    <span className="dim">90% 구간 {x.band}</span>
                    {x.weak && <span className="tag">0과 구별 어려움</span>}
                  </>
                )}
              </li>
            ))}
          </ul>
          <dl className="facts">
            <dt>충격 1단위</dt><dd>{t.unit ?? '—'}</dd>
            <dt>창</dt><dd>{windowText(t.rule, h)}</dd>
            <dt>표본</dt><dd>{sampleText(t)}, 회귀 관측 n = {r.n ?? '—'}</dd>
          </dl>
          <p className="note small">같은 유형의 과거 사건에서 나타난 평균 반응이다. 이번 사건의 크기·방향을 넣은 예측이 아니다.</p>
        </>
      )}
    </section>
  )
}

/** 같은 묶음의 시간순 전개: 시각(KST) · 출처 · 제목(그 이슈 상세를 여는 버튼). 상세와 타임라인이 같이 쓴다. current = 지금 보는 이슈(버튼이 아닌 글자) */
export function Flow({ items, L, current, onOpen, idPrefix }: {
  items: IssueEvent[]; L: Events['labels']; current?: string; onOpen: (id: string) => void; idPrefix?: string
}) {
  return (
    <ol className="flow">
      {items.map((x) => {
        const kx = kst(x.published)
        return (
          <li key={x.id} aria-current={x.id === current ? 'true' : undefined}>
            <time dateTime={x.published}>{kx ? `${kx.date} ${kx.time}` : '—'}</time>
            <span>{sourceText(sourceName(L.source, x.source), x.analysis?.publisher)}{x.kind !== 'news' && <> <span className="badge">공식 발표</span></>}</span>
            {x.id === current ? <span lang={titleLang(x.title)}>{x.title} <span className="tag">지금 보는 이슈</span></span>
              : <button id={idPrefix && idPrefix + x.id} type="button" className="link" lang={titleLang(x.title)} onClick={() => onOpen(x.id)}>{x.title}</button>}
          </li>
        )
      })}
    </ol>
  )
}

interface Props {
  id: string
  e: IssueEvent | undefined // 목록·가져온 이슈. 없으면 miss로 이유를 보인다
  miss: ApiError | null // 이슈 조회 실패(null이면 찾는 중)
  L: Events['labels']
  now: number
  flow: IssueEvent[] // 같은 묶음, 오래된 것부터
  nav: { prev: IssueEvent | null; next: IssueEvent | null } | null // 지금 목록에서의 이웃(목록에 없으면 null)
  type: string | null | undefined
  studies: EventStudies | null
  studiesErr: ApiError | null
  review: Review
  onBack: () => void
  onOpen: (id: string) => void
  onAll: (type: string) => void
  onRetry: () => void
  toScenario: () => void
  autoFocus: boolean // 사용자가 연 경우만 제목으로 초점(탭을 옮겨 오며 처음 그려질 때는 아니다)
}

/** 이슈 상세: 읽는 순서대로(메타 → 과거 반응 → 분석 보기 → 분류 근거 → 관련 보도 → 검토) */
export function IssueDetail({ id, e, miss, L, now, flow, nav, type, studies, studiesErr, review, onBack, onOpen, onAll, onRetry, toScenario, autoFocus }: Props) {
  const head = useRef<HTMLHeadingElement>(null)
  const rv = useRef<HTMLHeadingElement>(null)
  useEffect(() => { if (autoFocus) head.current?.focus() }, [id]) // 열릴 때, 다른 이슈로 바뀔 때
  const href = e ? safeUrl(e.url) : null
  const a = e?.analysis
  const k = e ? kst(e.published) : null
  const cl = (c: string) => L.category[c] ?? c
  const countries = e ? relatedCountries(e) : []
  return (
    <section className="panel iss-list iss-detail" aria-labelledby="dt-h" tabIndex={0}>
      <div className="ev-actions">
        <button type="button" className="btn" onClick={onBack}>← 목록으로</button>
        {nav && (
          <>
            <button type="button" className="btn" disabled={!nav.prev} onClick={() => nav.prev && onOpen(nav.prev.id)}>이전 이슈</button>
            <button type="button" className="btn" disabled={!nav.next} onClick={() => nav.next && onOpen(nav.next.id)}>다음 이슈</button>
          </>
        )}
      </div>
      <h2 id="dt-h" ref={head} tabIndex={-1} lang={e ? titleLang(e.title) : undefined}>{e?.title ?? '이슈 상세'}</h2>
      {!e ? (
        <p className="dim" role="status">
          {!miss ? '이슈를 찾는 중…'
            : miss.status === 404 && miss.detail !== 'Not Found' ? '이 이슈를 찾을 수 없다.'
            : <>최근 목록에서 찾을 수 없음 <span className="small">(이슈를 id로 찾지 못했다: {apiLine(miss)})</span></>}
        </p>
      ) : (
        <>
          <div className="ev-meta">
            <span className="badge">{e.kind === 'news' ? '뉴스' : '공식 발표'}</span>
            <span>{sourceText(sourceName(L.source, e.source), a?.publisher)}</span>
            <time dateTime={e.published}>{k ? `${k.date} ${k.time} KST (${since(e.published, now)?.text})` : '—'}</time>
            <span className="ev-cat"><Glyph cat={e.category} />{cl(e.category)}</span>
            {countries.length > 0 && <span>관련 국가: {countries.join(', ')}</span>}
            {e.kind === 'decision' && <span className="badge">정책 결정</span>}
            {a?.direction_label && <span className="tag">{a.direction_label}</span>}
            {a?.tone && <span className="tag">{TONE[a.tone] ?? a.tone}</span>}
          </div>
          <p>
            {href ? (
              <a href={href} target="_blank" rel="noopener noreferrer">원문 열기 (새 탭)</a>
            ) : (
              <span className="dim small">원문 링크를 열 수 없다. 주소: {e.url}</span>
            )}
          </p>
          <LlmNote e={e} L={L} />

          <ReactionSummary type={type} data={studies} error={studiesErr} onRetry={onRetry} />
          <div className="ev-actions">
            {type && <button type="button" className="btn" onClick={() => onAll(type)}>전체 분석 보기</button>}
            {e.category === 'us_mp' && e.kind === 'decision' && <button type="button" className="btn" onClick={toScenario}>시나리오에서 보기</button>}
          </div>

          <section aria-labelledby="why-h">
            <h3 id="why-h">분류 근거</h3>
            {a ? (
              <dl className="facts">
                <dt>규칙 기반 중요도</dt><dd>{a.importance}/100 <span className="dim small">(키워드 규칙의 점수다. 시장 영향의 크기나 확률이 아니다)</span></dd>
                <dt>걸린 낱말</dt><dd>{a.matched.length ? a.matched.join(', ') : '없음'}</dd>
                <dt>범주 점수</dt><dd>{a.categories.length ? a.categories.map((c) => `${cl(c.id)} ${c.score}`).join(', ') : '없음'}</dd>
                {a.direction_label && <><dt>방향</dt><dd>{a.direction_label}</dd></>}
                {a.tone && <><dt>어조</dt><dd>{TONE[a.tone] ?? a.tone}</dd></>}
                {!!a.gdelt_themes?.length && <><dt>GDELT 주제</dt><dd>{a.gdelt_themes.join(', ')}</dd></>}
                <dt>한국 관련도</dt><dd>{a.korea}/2</dd>
              </dl>
            ) : (
              <p className="dim">이 이슈에는 규칙 분석 기록이 없다.</p>
            )}
          </section>

          {flow.length > 0 && (
            <section aria-labelledby="flow-h">
              <h3 id="flow-h">관련 보도 전개 <span className="dim small">오래된 것부터 · KST</span></h3>
              <Flow items={flow} L={L} current={id} onOpen={onOpen} />
            </section>
          )}

          <section aria-labelledby="rv-h" className={`st-${e.status}`}>
            <h3 id="rv-h" ref={rv} tabIndex={-1}>검토 <span className="status" role="status">{statusName(L.status, e.status)}</span></h3>
            <div className="ev-actions">
              {statusActions(e.status).map((to) => (
                <button key={to} type="button" className="btn btn-sm" disabled={review.busy[e.id]} onClick={() => { review.run(e, to); rv.current?.focus() }}>
                  {to === 'auto' ? '검토 전으로 되돌리기' : statusName(L.status, to)}
                </button>
              ))}
            </div>
            {review.errs[e.id] && <p className="review-err" role="alert">{review.errs[e.id]}</p>}
          </section>
        </>
      )}
    </section>
  )
}
