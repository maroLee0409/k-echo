import { useEffect, useMemo, useState } from 'react'
import type { CustomSeriesRenderItemAPI, CustomSeriesRenderItemReturn } from 'echarts'
import {
  ApiError, fetchEvents, fetchLlmForecasts, fetchLlmStatus, fetchSeries, postLlmRun,
  type Events, type LlmForecasts, type LlmItem, type LlmStatus, type Series,
} from './api'
import { Chart, LineKey, palette, type Option, type Palette } from './Chart'
import { FEW_SCORED, UVICORN, fmtLevel, fmtNum, fmtScore, fmtSigned, intervalChart, kst, llmConn, since, sourceName } from './lib'

const SPAN_DAYS = 60 // 기준일 60일 전부터 받으면 관측(영업일) 30개쯤
const HISTORY_ROWS = 100
const asError = (e: unknown) => (e instanceof ApiError ? e : new ApiError(0, String(e)))
const esc = (x: string) => x.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const row = (k: string, v: string) => `<div class="tt-row"><span>${esc(k)}</span><b>${esc(v)}</b></div>`
const when = (iso: string | null | undefined, now: number) => {
  const k = iso ? kst(iso) : null
  return k ? `${k.date} ${k.time} KST (${since(iso, now)?.text})` : '—'
}
const resp = (e: ApiError) => `${e.status ? `HTTP ${e.status}` : '연결 실패'} · ${e.detail}`
const Exp = () => <span className="exp-tag" title="언어모형 출력(실험). 통계 모형 결과가 아니다">실험</span>

/** Qwen 실험 탭: 설명, 연결 상태와 실행, 최신 예측(차트·표), 채점과 기록 */
export function LlmTab() {
  const [st, setSt] = useState<LlmStatus | null>(null)
  const [stErr, setStErr] = useState<ApiError | null>(null)
  const [fc, setFc] = useState<LlmForecasts | null>(null)
  const [fcErr, setFcErr] = useState<ApiError | null>(null)
  const [labels, setLabels] = useState<Events['labels'] | null>(null)
  const [obs, setObs] = useState<Record<string, Series | null>>({})
  const [retry, setRetry] = useState(0)
  const reload = () => setRetry((n) => n + 1)

  useEffect(() => {
    let live = true
    setStErr(null)
    setFcErr(null)
    fetchLlmStatus().then((r) => live && setSt(r), (e) => live && setStErr(asError(e)))
    fetchLlmForecasts().then((r) => live && setFc(r), (e) => live && setFcErr(asError(e)))
    return () => { live = false }
  }, [retry])
  // 출처 이름·이용 조건(이슈 피드의 labels). 없으면 id 그대로
  useEffect(() => { fetchEvents(1).then((r) => setLabels(r.labels), () => {}) }, [])

  // 최신 예측 대상마다 기준일 무렵부터의 관측. 실패한 시리즈는 null(예측만 그린다)
  const origin = fc?.latest?.origin
  const ids = [...new Set(fc?.latest?.items.map((x) => x.target) ?? [])].join(',')
  useEffect(() => {
    if (!origin || !ids) return
    let live = true
    const t = Date.parse(origin.slice(0, 10) + 'T00:00:00Z')
    const start = new Date((Number.isNaN(t) ? Date.now() : t) - SPAN_DAYS * 864e5).toISOString().slice(0, 10)
    const list = ids.split(',')
    Promise.all(list.map((id) => fetchSeries(id, start, null).catch(() => null)))
      .then((ss) => live && setObs(Object.fromEntries(list.map((id, i) => [id, ss[i]]))))
    return () => { live = false }
  }, [origin, ids])

  return (
    <>
      <section className="panel exp-intro" aria-labelledby="exp-h">
        <h2 id="exp-h">Qwen 실험 <Exp /></h2>
        <p className="lede">
          이 탭은 실험이다. 사전학습된 언어모형(Qwen)에게 최근 시장 자료를 주고 며칠 뒤 환율·금리·KOSPI를 물어본 답을 그대로 보여 준다.
        </p>
        <ul>
          <li>
            언어모형은 학습할 때 과거 시장 자료를 이미 봤다. 그래서 과거 구간으로 시험하면 예측한 것인지 기억한 것인지 가릴 수 없다.
            이 탭의 점수는 <strong>지금부터 만든 예측</strong>만, 실제 값이 나온 뒤에 매긴다.
          </li>
          <li>비교 기준은 &lsquo;무변화&rsquo;다: 기준일의 마지막 관측이 그대로 유지된다는 예측. 이 단순한 기준을 이기지 못하면 쓸모가 없다고 본다.</li>
          <li>투자 조언이 아니다.</li>
          <li>시나리오 탭의 숫자는 통계 모형(VAR·사건 연구)에서 나온다. Qwen은 그 숫자를 만들지도 바꾸지도 않는다.</li>
        </ul>
        {fc && (fc.limits?.length ?? 0) > 0 && (
          <>
            <h3>한계</h3>
            <ul>{fc.limits.map((l) => <li key={l}>{l}</li>)}</ul>
          </>
        )}
      </section>

      <Connection st={st} err={stErr} labels={labels} onRan={reload} />

      {fcErr ? (
        <section className="panel" role="status" aria-labelledby="fc-off-h">
          <h2 id="fc-off-h">예측 기록을 아직 받을 수 없다</h2>
          <p className="lede">
            {fcErr.status === 404 ? 'API에 예측 기록(/api/llm/forecasts)이 아직 없다. ' : fcErr.status === 0 || fcErr.status >= 500 ? 'API 서버가 꺼져 있거나 예측 기록을 읽지 못했다. ' : ''}
            다른 탭은 이와 상관없이 쓸 수 있다.
          </p>
          <p className="dim small">응답: {resp(fcErr)}</p>
          <button type="button" className="btn" onClick={reload}>다시 시도</button>
        </section>
      ) : !fc ? (
        <p className="dim" role="status">예측 기록을 불러오는 중…</p>
      ) : (
        <>
          <Latest fc={fc} obs={obs} />
          <Track fc={fc} />
        </>
      )}
    </>
  )
}

function Connection({ st, err, labels, onRan }: { st: LlmStatus | null; err: ApiError | null; labels: Events['labels'] | null; onRan: () => void }) {
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState<{ text: string; bad: boolean } | null>(null)
  const c = llmConn(st, err ? err.status : null)
  const now = Date.now()
  const run = () => {
    setBusy(true)
    setMsg(null)
    postLlmRun()
      .then((r) => {
        setMsg(r.ok ? { bad: false, text: `예측을 만들었다${r.run_id ? ` (${r.run_id})` : ''}. 아래를 다시 불러왔다.` }
          : { bad: true, text: `예측이 실패했다: ${r.error ?? '이유를 알려 주지 않았다'}` })
        onRan()
      }, (e) => {
        const a = asError(e)
        setMsg({
          bad: true,
          text: a.status === 409 ? '이미 예측이 진행 중이다. 끝난 뒤에 다시 누른다.'
            : a.status === 503 ? `모델이 설정되지 않았거나 지금 쓸 수 없다: ${a.detail}`
            : a.status === 404 && a.detail === 'Not Found' ? '예측 실행 API(POST /api/llm/forecast/run)가 아직 없다.'
            : `실행하지 못했다: ${resp(a)}`,
        })
      })
      .finally(() => setBusy(false))
  }
  const name = (x: string) => sourceName(labels?.source, x)
  const linked = c.kind === 'ok' || c.kind === 'unchecked'
  return (
    <section className="panel" aria-labelledby="conn-h">
      <div className="panel-head">
        <h2 id="conn-h">모델 연결 <span className={`conn conn-${c.kind}`}>{c.kind === 'ok' ? '● ' : '○ '}{c.title}</span></h2>
        <button type="button" className="btn" onClick={run} disabled={busy} aria-busy={busy}>{busy ? '예측 중…' : '지금 예측 실행'}</button>
      </div>
      {err && <p className="dim small">응답: {resp(err)}. 다른 탭은 이와 상관없이 쓸 수 있다.</p>}
      {st && (st.model || st.host) && (
        <dl className="facts">
          <dt>모델</dt><dd><code>{st.model ?? '—'}</code></dd>
          <dt>서버</dt><dd><code>{st.host ?? '—'}</code></dd>
          <dt>확인 시각</dt><dd>{when(st.checked, now)}</dd>
          {(st.models?.length ?? 0) > 0 && <><dt>서버의 모델</dt><dd>{st.models.join(', ')}</dd></>}
        </dl>
      )}
      {st?.error && <p className="review-err">모델 서버 응답: {st.error}</p>}
      <details open={!linked}>
        <summary>연결하는 법</summary>
        <ol className="small">
          <li>
            <code>~/.zshrc</code>에 다음 줄을 넣는다(주소와 모델 이름은 쓰는 서버에 맞춘다).
            <pre className="code-block"><code>{'export KEDT_LLM_BASE_URL=<모델 서버 주소>\nexport KEDT_LLM_MODEL=<모델 이름>\nexport KEDT_LLM_API_KEY=<키>   # 서버가 키를 요구할 때만'}</code></pre>
          </li>
          <li>새 터미널을 열거나 <code>source ~/.zshrc</code>를 실행한다.</li>
          <li>API를 다시 시작한다: <code>{UVICORN}</code></li>
        </ol>
      </details>
      {st && (st.no_ai_sources?.length ?? 0) > 0 && (
        <>
          <h3>모델에 보내지 않는 출처</h3>
          <ul className="small">
            {st.no_ai_sources.map((x) => (
              <li key={x}>{name(x)}{labels?.source_note?.[x] && <span className="dim"> — {labels.source_note[x]}</span>}</li>
            ))}
          </ul>
        </>
      )}
      <div role="status">{msg && <p className={msg.bad ? 'review-err' : 'small'}>{msg.text}</p>}</div>
    </section>
  )
}

// 관측(중립 회색 실선) + 무변화(점선) + Qwen 예측(보라 마름모, 상자 = 68%, 세로선 = 90%). 예측 칸은 옅은 보라 바탕
function forecastOption(d: ReturnType<typeof intervalChart>, unit: string, P: Palette): Option {
  const f = (x: number) => fmtLevel(x, unit)
  const first = d.points.length ? Math.min(...d.points.map((p) => p.i)) : -1
  const renderItem = (_: unknown, api: CustomSeriesRenderItemAPI): CustomSeriesRenderItemReturn => {
    const x = api.value(0) as number
    const y = (dim: number) => api.coord([x, api.value(dim)])[1]
    const cx = api.coord([x, api.value(1)])[0]
    const [yp, lo68, hi68, lo90, hi90] = [y(1), y(2), y(3), y(4), y(5)]
    return {
      type: 'group',
      children: [
        { type: 'rect', shape: { x: cx - 1, y: hi90, width: 2, height: lo90 - hi90 }, style: { fill: P.llm } },
        { type: 'rect', shape: { x: cx - 7, y: hi68, width: 14, height: lo68 - hi68 }, style: { fill: P.llm68, stroke: P.llm, lineWidth: 1 } },
        { type: 'polygon', shape: { points: [[cx, yp - 6], [cx + 6, yp], [cx, yp + 6], [cx - 6, yp]] }, style: { fill: P.llm, stroke: P.surface2, lineWidth: 1.5 } },
      ],
    }
  }
  return {
    textStyle: { fontFamily: P.font, color: P.ink3 },
    grid: { left: 4, right: 12, top: 10, bottom: 4, outerBoundsMode: 'same', outerBoundsContain: 'axisLabel' },
    tooltip: {
      trigger: 'axis', backgroundColor: P.surface2, borderColor: P.line,
      textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font }, axisPointer: { type: 'line', lineStyle: { color: P.axis } },
      formatter: (ps: unknown) => {
        const i = d.cats.indexOf(String(((Array.isArray(ps) ? ps[0] : ps) as { axisValue?: string }).axisValue))
        const p = d.points.find((x) => x.i === i)
        const o = d.observed[i]
        return `<div class="tt-head">${esc(d.cats[i] ?? '')}</div>` +
          (o != null ? row('관측', f(o)) : '') +
          (p ? row(`Qwen ${p.k}영업일 (실험)`, f(p.point)) + row('68% 구간', `${f(p.lo68)} ~ ${f(p.hi68)}`) + row('90% 구간', `${f(p.lo90)} ~ ${f(p.hi90)}`) : '') +
          (d.rw !== null && i >= first && first >= 0 ? row('무변화', f(d.rw)) : '')
      },
    },
    xAxis: {
      type: 'category', data: d.cats, boundaryGap: true,
      axisLine: { lineStyle: { color: P.axis } }, axisTick: { show: false },
      axisLabel: { color: P.ink3, fontSize: 11, hideOverlap: true, formatter: (v: string) => (v.length === 10 ? v.slice(5) : v) },
    },
    yAxis: { type: 'value', scale: true, axisLabel: { color: P.ink3, fontSize: 11 }, splitLine: { lineStyle: { color: P.grid } } },
    series: [
      { name: '관측', type: 'line', data: d.observed, symbol: 'none', z: 3, lineStyle: { width: 2, color: P.obs } },
      {
        name: '무변화', type: 'line', data: d.rwLine, symbol: 'none', z: 2, silent: true, lineStyle: { width: 1.5, color: P.ink3, type: [4, 4] },
        ...(first >= 0 ? { markArea: { silent: true, itemStyle: { color: P.llmWash }, data: [[{ xAxis: d.cats[first] }, { xAxis: d.cats[d.cats.length - 1] }]] } } : {}),
      },
      {
        name: 'Qwen 예측', type: 'custom', z: 4, renderItem, encode: { x: 0, y: [1, 2, 3, 4, 5] },
        data: d.points.map((p) => [p.i, p.point, p.lo68, p.hi68, p.lo90, p.hi90]),
      },
    ] as Option['series'],
  }
}

/** 범례용 예측 표식: 상자(68%) + 세로선(90%) + 마름모(점예측) */
const IntervalKey = () => (
  <svg className="key" width="16" height="18" aria-hidden="true">
    <rect x="7" y="1" width="2" height="16" style={{ fill: 'var(--llm)' }} />
    <rect x="2" y="5" width="12" height="8" style={{ fill: 'var(--llm-68)', stroke: 'var(--llm)' }} />
    <path d="M8 4L13 9L8 14L3 9Z" style={{ fill: 'var(--llm)' }} />
  </svg>
)

function Latest({ fc, obs }: { fc: LlmForecasts; obs: Record<string, Series | null> }) {
  const P = useMemo(palette, [])
  const L = fc.latest
  const lastRun = fc.runs.length ? [...fc.runs].sort((a, b) => b.made_at.localeCompare(a.made_at))[0] : null
  const now = Date.now()
  return (
    <section className="panel" aria-labelledby="latest-h">
      <h2 id="latest-h">최신 예측 <Exp /> {L && <span className="dim small">기준일 {L.origin} · {when(L.made_at, now)} · <code>{L.model}</code></span>}</h2>
      {lastRun && !lastRun.ok && (
        <p className="review-err">마지막 실행({when(lastRun.made_at, now)})이 실패했다: {lastRun.error ?? '이유 없음'}</p>
      )}
      {!L ? (
        <p className="dim">아직 예측이 없다. 모델을 연결한 뒤 &lsquo;지금 예측 실행&rsquo;을 누른다.</p>
      ) : (
        <>
          <ul className="legend" aria-label="범례">
            <li><LineKey color="var(--obs)" /> 관측</li>
            <li><LineKey color="var(--ink-3)" dash={[4, 4]} width={1.5} /> 무변화(기준일 관측 유지)</li>
            <li><IntervalKey /> <span className="llm-est">Qwen 예측</span>: 마름모 = 점예측, 상자 = 68% 구간, 세로선 = 90% 구간 <Exp /></li>
          </ul>
          <div className="llm-grid">
            {groupTargets(fc, L.items).map(([id, items]) => (
              <TargetCard key={id} id={id} fc={fc} items={items} origin={L.origin} series={obs[id]} P={P} />
            ))}
          </div>
        </>
      )}
    </section>
  )
}

/** 대상 순서 = API targets 순서, 거기 없는 대상은 뒤에. 시차는 오름차순 */
function groupTargets(fc: LlmForecasts, items: LlmItem[]): [string, LlmItem[]][] {
  const order = [...new Set([...Object.keys(fc.targets), ...items.map((x) => x.target)])]
  return order.map((id): [string, LlmItem[]] => [id, items.filter((x) => x.target === id).sort((a, b) => a.k - b.k)]).filter(([, xs]) => xs.length > 0)
}

function TargetCard({ id, fc, items, origin, series, P }: {
  id: string; fc: LlmForecasts; items: LlmItem[]; origin: string; series: Series | null | undefined; P: Palette
}) {
  const label = fc.targets[id]?.label ?? id
  const unit = fc.targets[id]?.unit ?? series?.unit ?? ''
  const f = (x: number) => fmtLevel(x, unit)
  const d = useMemo(() => intervalChart(series?.observations ?? [], origin, items), [series, origin, items])
  const option = useMemo(() => forecastOption(d, unit, P), [d, unit, P])
  const aria = `${label}: 기준일 ${origin} 무변화 ${d.rw !== null ? f(d.rw) : '—'}. ` +
    items.map((x) => `${x.k}영업일 뒤(${x.target_date}) Qwen 실험 예측 ${f(x.point)}, 68% 구간 ${f(x.lo68)}~${f(x.hi68)}`).join('; ')
  return (
    <figure className="card llm-card">
      <figcaption>
        <span className="card-title">{label}</span>
        <span className="card-unit">{unit}</span>
        <Exp />
      </figcaption>
      {series === undefined ? <div className="chart chart-empty"><span className="dim small">관측 불러오는 중…</span></div> : <Chart option={option} label={aria} />}
      {series === null && <p className="dim small">최근 관측을 불러오지 못해 예측과 무변화 수준만 그렸다.</p>}
      <div className="scroll" tabIndex={0} role="region" aria-label={`${label} 예측 표`}>
        <table>
          <thead>
            <tr>
              <th scope="col">시차 · 대상일</th>
              <th scope="col" className="num">점예측</th>
              <th scope="col" className="num">68% 구간</th>
              <th scope="col" className="num">90% 구간</th>
              <th scope="col" className="num">상승 확률</th>
              <th scope="col" className="num">무변화</th>
            </tr>
          </thead>
          <tbody>
            {items.map((x) => (
              <tr key={x.k}>
                <th scope="row">{x.k}영업일 <span className="dim">{x.target_date}</span></th>
                <td className="num llm-est">{f(x.point)}</td>
                <td className="num llm-est">{f(x.lo68)} ~ {f(x.hi68)}</td>
                <td className="num llm-est">{f(x.lo90)} ~ {f(x.hi90)}</td>
                <td className="num llm-est">{x.p_up == null ? '—' : `${fmtNum(x.p_up * 100, 0)}%`}</td>
                <td className="num">{f(x.rw)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {items.some((x) => x.reason) && (
        <ul className="small plain">
          {items.filter((x) => x.reason).map((x) => <li key={x.k}><span className="dim">{x.k}영업일 이유(모델의 말, 검증 안 됨):</span> {x.reason}</li>)}
        </ul>
      )}
    </figure>
  )
}

function Track({ fc }: { fc: LlmForecasts }) {
  const now = Date.now()
  const ids = [...new Set([...Object.keys(fc.targets), ...Object.keys(fc.score)])]
  const ks = fc.horizons.length ? fc.horizons : [...new Set(Object.values(fc.score).flatMap((s) => Object.keys(s).map(Number)))].sort((a, b) => a - b)
  const label = (id: string) => fc.targets[id]?.label ?? id
  const unit = (id: string) => fc.targets[id]?.unit ?? ''
  const made = new Map(fc.runs.map((r) => [r.run_id, r.made_at]))
  const hist = [...fc.history]
    .sort((a, b) => (made.get(b.run_id) ?? b.origin).localeCompare(made.get(a.run_id) ?? a.origin) || ids.indexOf(a.target) - ids.indexOf(b.target) || a.k - b.k)
    .slice(0, HISTORY_ROWS)
  return (
    <>
      <section className="panel" aria-labelledby="score-h">
        <h2 id="score-h">채점 <Exp /></h2>
        <div className="scroll" tabIndex={0} role="region" aria-labelledby="score-h">
          <table>
            <caption>
              실제 값이 나온 예측만 센다. 비율 = Qwen RMSE ÷ 무변화 RMSE이고, 1보다 크면 Qwen이 무변화보다 부정확하다(<span aria-hidden="true">▲</span> Qwen이 짐).
              적중률의 명목값은 68% 구간 68%, 90% 구간 90%. 방향 적중 = 오르내림 방향을 맞힌 비율.
              <strong> n이 {FEW_SCORED}건보다 적으면 우연의 영향이 커서 이 숫자들은 거의 의미가 없다</strong>(n 옆 &lsquo;적음&rsquo;).
            </caption>
            <thead>
              <tr>
                <th scope="col">대상 (단위)</th>
                <th scope="col" className="num">시차</th>
                <th scope="col" className="num">n</th>
                <th scope="col" className="num">Qwen RMSE</th>
                <th scope="col" className="num">무변화 RMSE</th>
                <th scope="col" className="num">비율</th>
                <th scope="col" className="num">68% 적중률</th>
                <th scope="col" className="num">90% 적중률</th>
                <th scope="col" className="num">방향 적중률</th>
              </tr>
            </thead>
            <tbody>
              {ids.flatMap((id) => ks.map((k) => {
                const x = fmtScore(fc.score[id]?.[String(k)])
                return (
                  <tr key={`${id}-${k}`}>
                    <th scope="row">{label(id)} <span className="dim">({unit(id)})</span></th>
                    <td className="num">{k}영업일</td>
                    <td className="num">{x.n}{x.few && <span className="dim"> 적음</span>}</td>
                    <td className="num llm-est">{x.rmse}</td>
                    <td className="num">{x.rmse_rw}</td>
                    <td className={'num' + (x.lose ? ' lose' : '')}>
                      {x.ratio}{x.lose && <span className="lose-mark"> ▲ Qwen이 짐</span>}
                    </td>
                    <td className="num">{x.cover68}</td>
                    <td className="num">{x.cover90}</td>
                    <td className="num">{x.hit}</td>
                  </tr>
                )
              }))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel" aria-labelledby="hist-h">
        <h2 id="hist-h">예측 기록 <Exp /> <span className="dim small">{fc.history.length}건{fc.history.length > HISTORY_ROWS ? `, 최근 ${HISTORY_ROWS}건 표시` : ''}</span></h2>
        {hist.length === 0 ? (
          <p className="dim">아직 기록이 없다.</p>
        ) : (
          <div className="scroll" tabIndex={0} role="region" aria-labelledby="hist-h">
            <table>
              <thead>
                <tr>
                  <th scope="col">예측 시각</th>
                  <th scope="col">기준일</th>
                  <th scope="col">대상</th>
                  <th scope="col">대상일</th>
                  <th scope="col" className="num">Qwen 예측 [68%]</th>
                  <th scope="col" className="num">실제</th>
                  <th scope="col" className="num">오차</th>
                </tr>
              </thead>
              <tbody>
                {hist.map((h) => {
                  const f = (x: number) => fmtLevel(x, unit(h.target))
                  return (
                    <tr key={`${h.run_id}-${h.target}-${h.k}`}>
                      <td className="num">{when(made.get(h.run_id), now)}</td>
                      <td className="num">{h.origin}</td>
                      <th scope="row">{label(h.target)} · {h.k}영업일</th>
                      <td className="num">{h.target_date}</td>
                      <td className="num"><span className="llm-est">{f(h.point)}</span> <span className="band">[{f(h.lo68)} ~ {f(h.hi68)}]</span></td>
                      <td className="num">{h.actual == null ? <span className="dim">아직</span> : f(h.actual)}</td>
                      <td className="num">{typeof h.error === 'number' ? fmtSigned(h.error) : '—'}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  )
}
