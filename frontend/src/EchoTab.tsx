import { useEffect, useMemo, useRef, useState } from 'react'
import { asError, fetchEcho, fetchEchoMeta, type ApiError, type EchoBig, type EchoBigMeta, type EchoDoc, type EchoMeta, type EchoOutcome, type EchoResult, type Freq } from './api'
import { Chart, DASH, LineKey, palette, type Option, type Palette } from './Chart'
import { GroupRow } from './EventStudy'
import {
  MINUS, UVICORN, apiLine, bigSkill, byGroup, echoCell, echoCheckLine, echoFeat, echoH, echoPick, echoSize, echoSummary, echoWhen, echoX, fmtDigits, fmtNum, fmtSigned, parseSize, pct, plainDiffLine, ppDiff, responseUnit, tMark, type UrlState,
} from './lib'

const MARKET = ['kr_fx_d', 'kr_rate3_d', 'kr_kospi_d'] // 시장 작은 차트 셋(표는 일별 12개 모두)
const TABLE_DAILY_H = [1, 5, 20] // 일별 표의 열
const CRIT: Record<string, string> = { both: '크기와 국면', regime: '국면만', text: '텍스트' }
const n2 = (x: number | null | undefined) => (x == null ? '—' : fmtNum(x, 2))
const TEXT_OFF_TYPE = '이 유형에는 수집해 둔 공식 발표문이 없어 텍스트로 찾을 수 없다.'

/** 발표문 링크: 제목과 원문 주소만(본문은 옮기지 않는다). https 주소만 링크로, 아니면 제목만 */
function Docs({ docs }: { docs: EchoDoc[] | null | undefined }) {
  if (!docs?.length) return null
  return (
    <>
      {docs.map((d, i) => (
        <span key={`${i}-${d.url}`}>
          {i > 0 && ' · '}
          {d.url.startsWith('https://')
            ? <a href={d.url} target="_blank" rel="noopener noreferrer" aria-label={`발표문 원문 새 창에서 열기: ${d.title}`}>{d.title}</a>
            : d.title}
        </span>
      ))}
    </>
  )
}

const row = (k: string, v: string) => `<div class="tt-row"><span>${k}</span><b>${v}</b></div>`

/** 경로 차트: 유사 사건(가는 회색 실선), 유사 사건 중앙값(굵은 점선), 기준 사건의 실제 경로(가장 굵은 강조색 실선). 모두 사건 직전 0에서 시작, null은 선을 끊는다 */
function echoOption(P: Palette, f: Freq, hs: number[], u: string, r: EchoResult, id: string): Option {
  const val = (v: number | null | undefined) => (v == null ? '—' : fmtSigned(v, fmtDigits(v)) + u)
  const path = (p: (number | null)[] | undefined) => (p?.some((v) => v != null) ? [0, ...p] : []) // 값이 하나도 없으면 원점의 점도 그리지 않는다
  const nbs = r.neighbors.map((n) => path(n[f][id]))
  const med = path(r.summary[f][id]?.median)
  const act = path(r.query[f]?.[id])
  return {
    textStyle: { fontFamily: P.font, color: P.ink3 },
    grid: { left: 4, right: 12, top: 10, bottom: 4, outerBoundsMode: 'same', outerBoundsContain: 'axisLabel' },
    tooltip: {
      trigger: 'axis', backgroundColor: P.surface2, borderColor: P.line, textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
      axisPointer: { type: 'line', lineStyle: { color: P.axis } },
      formatter: (ps: unknown) => {
        const i = ((Array.isArray(ps) ? ps[0] : ps) as { dataIndex: number }).dataIndex
        if (i === 0) return '<div class="tt-head">사건 직전 (값 0)</div>'
        const c = echoCell(r.summary[f][id], i - 1, u) // 말풍선은 상자(높이 180px)에 들어가게 유사 사건별 줄은 빼고 요약만(유사 사건별 값은 표에 있다)
        return `<div class="tt-head">${echoWhen(f, hs[i - 1])}</div>` + row('유사 사건 중앙값', val(med[i])) + (act.length ? row('기준 사건', val(act[i])) : '') +
          (c ? row('유사 사건 최소~최대', c.band) + row('값이 있는 유사 사건', `${r.summary[f][id].n[i - 1]}개`) : '')
      },
    },
    xAxis: {
      type: 'category', boundaryGap: false, data: echoX(hs, f === 'daily' ? 0 : -1),
      axisLine: { onZero: false, lineStyle: { color: P.axis } }, axisTick: { show: false }, axisLabel: { color: P.ink3, fontSize: 11 },
    },
    yAxis: {
      type: 'value', splitLine: { lineStyle: { color: P.grid } },
      axisLabel: { color: P.ink3, fontSize: 11, formatter: (x: number) => (x < 0 ? MINUS + -x : String(x)) },
    },
    series: [
      ...nbs.map((p) => ({ type: 'line' as const, data: p, symbol: 'none', silent: true, z: 1, emphasis: { disabled: true }, lineStyle: { width: 1, color: P.ink3, opacity: 0.35 } })),
      {
        type: 'line' as const, data: med, symbol: 'circle', symbolSize: 5, z: 3, emphasis: { disabled: true },
        lineStyle: { width: 2.5, color: P.ink, type: [...DASH.recursive] }, itemStyle: { color: P.ink },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: P.axis, width: 1, type: 'solid' }, data: [{ yAxis: 0 }] },
      },
      ...(act.length ? [{
        type: 'line' as const, data: act, symbol: 'diamond', symbolSize: 8, z: 4, emphasis: { disabled: true },
        lineStyle: { width: 3.5, color: P.accent }, itemStyle: { color: P.accent, borderColor: P.surface2, borderWidth: 1 },
      }] : []),
    ],
  }
}

function EchoCard({ P, f, id, o, hs, r }: { P: Palette; f: Freq; id: string; o: EchoOutcome; hs: number[]; r: EchoResult }) {
  const u = responseUnit(o.unit)
  const s = r.summary[f][id]
  const option = useMemo(() => echoOption(P, f, hs, u, r, id), [P, f, hs, u, r, id])
  const label = [0, hs.length - 1].map((i) => echoSummary(o.label, u, echoWhen(f, hs[i]), s, i)).join(' ')
  const note = [o.seasonal ? '전년 동기 변화를 뺀 값' : '', o.release ? `공표: ${o.release}` : ''].filter(Boolean).join(' · ')
  return (
    <figure className="card">
      <figcaption>
        <span className="card-title">{o.label}</span>
        <span className="card-unit">{u}</span>
        {note && <span className="card-sum dim small">{note}</span>}
      </figcaption>
      <Chart option={option} label={label} />
    </figure>
  )
}

/** 표 보기: 지표 × 시계, 셀 = 유사 사건 중앙값, [최소, 최대], 오른 사건 수/값이 있는 유사 사건 수. 분류마다 tbody 하나 */
function EchoTable({ id, title, caption, f, meta, r }: { id: string; title: string; caption: string; f: Freq; meta: EchoMeta; r: EchoResult }) {
  const outs = meta.outcomes[f]
  const cols = meta.horizons[f].map((h, i) => ({ h, i })).filter((c) => f !== 'daily' || TABLE_DAILY_H.includes(c.h))
  return (
    <details>
      <summary>{title}</summary>
      <div className="scroll" tabIndex={0} role="region" aria-labelledby={id}>
        <table>
          <caption id={id}>{caption}</caption>
          <thead>
            <tr>
              <th scope="col">지표 (단위)</th>
              {cols.map((c) => <th scope="col" key={c.h} className="num">{echoH(f, c.h)}</th>)}
            </tr>
          </thead>
          {byGroup(outs, meta.groups, Object.keys(outs).filter((o) => r.summary[f][o])).map((g) => (
            <tbody key={g.key}>
              {g.label && <GroupRow label={g.label} note={g.note} span={cols.length + 1} />}
              {g.ids.map((o) => {
                const u = responseUnit(outs[o].unit)
                return (
                  <tr key={o}>
                    <th scope="row" className="wrap">
                      {outs[o].label} <span className="dim">({u})</span>
                      {outs[o].seasonal && <><br /><span className="dim small">전년 동기 변화를 뺀 값</span></>}
                    </th>
                    {cols.map((c) => {
                      const x = echoCell(r.summary[f][o], c.i, u)
                      return (
                        <td key={c.h} className="num">
                          {x ? <><span className="est">{x.est}</span><br /><span className="band">{x.band}</span><br /><span className="band">{x.up}</span></> : '—'}
                        </td>
                      )
                    })}
                  </tr>
                )
              })}
            </tbody>
          ))}
        </table>
      </div>
    </details>
  )
}

const bigCount = (b: [number, number], withPct: boolean) => (b[1] ? `${b[1]}건 중 ${b[0]}건${withPct ? ` (${pct(b[0] / b[1])})` : ''}` : '—')

/** 큰 폭 변동 표: 지표 × 영업일(6행). 실제 열은 과거 사건을 기준으로 골랐을 때만. 확률은 검증을 통과한 조합만 */
function BigTable({ meta, big, r }: { meta: EchoMeta; big: EchoBig; r: EchoResult }) {
  const rows = MARKET.filter((id) => big.cells[id]).flatMap((id) => big.hs.map((h, i) => ({ id, h, c: big.cells[id]?.[i] ?? null })))
  const cut = Math.round((1 - big.q) * 100)
  const showPlain = rows.some((x) => x.c?.p_plain != null || x.c?.ev_diff)
  return (
    <div className="scroll" tabIndex={0} role="region" aria-labelledby="echo-big">
      <table>
        <caption id="echo-big">사건 후 시장이 평소보다 크게 {r.query.now ? '움직일지' : '움직였는지'}. 임계값은 지난 {big.win}개 동일 시계 변화 크기 가운데 상위 {cut}%의 경계다.{showPlain && " '전체 관측일 기준'은 사건이 있든 없든 모든 관측일로 추정한 값이다. 변동성이 이만할 때 전체 관측일에서 큰 폭 변동이 나타난 비율을 말한다."}</caption>
        <thead>
          <tr>
            <th scope="col">지표, 시계</th>
            <th scope="col" className="num">임계값</th>
            {!r.query.now && <th scope="col" className="num">실제</th>}
            <th scope="col" className="num">같은 유형 과거 사건</th>
            <th scope="col" className="num">유사 사건</th>
            <th scope="col" className="num">확률</th>
            {showPlain && <th scope="col" className="num">전체 관측일 기준</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, h, c }) => {
            const o = meta.outcomes.daily[id]
            const u = responseUnit(o?.unit ?? 'percent')
            return (
              <tr key={`${id}-${h}`}>
                <th scope="row" className="wrap">{o?.label ?? id}, {echoH('daily', h)}</th>
                <td className="num">{c ? `±${fmtNum(c.thr, fmtDigits(c.thr))}${u}` : '—'}</td>
                {!r.query.now && (
                  <td className="num">{c && c.ratio != null ? `${fmtNum(c.ratio, 2)}배, ${c.ratio > 1 ? '큰 폭 변동' : '평소 범위'}` : '—'}</td>
                )}
                <td className="num">{c ? bigCount(c.base, true) : '—'}</td>
                <td className="num">{c ? bigCount(c.nb, false) : '—'}</td>
                <td className="num">
                  {c && (c.p_vol != null || c.p_echo != null) ? (
                    <>
                      {c.p_vol != null && <div>{pct(c.p_vol)} (최근 변동성 기준)</div>}
                      {c.p_echo != null && <div>{pct(c.p_echo)} (유사 사건 반영)</div>}
                    </>
                  ) : '—'}
                </td>
                {showPlain && (
                  <td className="num">
                    {c?.p_plain != null ? pct(c.p_plain) : '—'}{c?.ev_diff && <div className="small">{plainDiffLine(c.ev_diff)}</div>}
                  </td>
                )}
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

/** 큰 폭 변동 확률의 표본 외 검증: 브라이어 점수 감소율(%)과 t. t ≤ −t_star이면 * */
function BigCheck({ meta, bm, crit }: { meta: EchoMeta; bm: EchoBigMeta; crit: string }) {
  const star = (t: number) => t <= -bm.t_star // 음수가 나은 쪽이라 한쪽만
  const sk = (x: number | null) => (x == null ? '—' : `${fmtSigned(x * 100, 1)}%`)
  const tt = (t: number | null) => (t == null ? '—' : fmtSigned(t, 2) + (star(t) ? '*' : ''))
  const rows = MARKET.flatMap((id) => bm.hs.map((h) => ({ id, h, a: bm.check[crit]?.[id]?.[String(h)]?.all ?? null })))
  return (
    <div className="scroll" tabIndex={0} role="region" aria-labelledby="echo-bigchk">
      <table>
        <caption id="echo-bigchk">
          큰 폭 변동 확률의 표본 외 검증. 브라이어 점수는 (확률 − 실현값)²의 평균이다. '브라이어 점수 감소율 (변동성)'은 같은 유형 과거 사건의 기저율만 쓴 것보다, '브라이어 점수 감소율 (유사 사건 추가)'는 변동성까지 쓴 것보다 브라이어 점수가 얼마나 낮아졌는지다. 0보다 크면 낫다.
          {crit === 'text' ? '유사 사건은 발표문의 텍스트 유사도로 골라 평가했다. 발표문은 사건 때 나오므로 사전에 알 수 있는 정보가 아니다.' : '유사 사건은 사건 전에 아는 정보(국면)만으로 골라 평가했다.'}{' '}
          사건 유형 {crit === 'text' ? `${Object.values(meta.text?.types ?? {}).filter((x) => x.with_text > 0).length}개(텍스트가 있는 유형)` : `${Object.keys(meta.types).length}개`}를 합쳐 평가한 값이라 어느 유형을 골라도 같다.
          t는 분기 단위 군집으로 구했고 브라이어 점수의 차이(앞 − 뒤)로 계산해서 음수가 나은 쪽이다. t가 −{bm.t_star} 이하이면 *를 붙였다.
          {crit === 'text'
            ? `이 표는 텍스트가 있는 사건만으로 다시 계산한 값이다. 유사 사건을 반영한 확률은 이 표의 t(유사 사건 추가)가 −${bm.t_star} 이하인 조합에만 표시한다. 변동성을 반영한 확률은 모든 유형으로 추정한 모형의 값이고, 그 표본 외 검증은 수치 기준으로 검색할 때의 표에 있다.`
            : `확률은 변동성의 두 t가 모두 −${bm.t_star} 이하인 조합에만 표시한다.`}
        </caption>
        <thead>
          <tr>
            <th scope="col">지표, 시계</th>
            <th scope="col" className="num">평가 사건 수</th>
            <th scope="col" className="num">큰 폭 변동 비율</th>
            <th scope="col" className="num">브라이어 점수 감소율 (변동성)</th>
            <th scope="col" className="num">t (변동성)</th>
            <th scope="col" className="num">t (적합한 기저율 대비)</th>
            <th scope="col" className="num">브라이어 점수 감소율 (유사 사건 추가)</th>
            <th scope="col" className="num">t (유사 사건 추가)</th>
            <th scope="col" className="num">AUC (변동성 반영)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, h, a }) => (
            <tr key={`${id}-${h}`}>
              <th scope="row" className="wrap">{meta.outcomes.daily[id]?.label ?? id}, {echoH('daily', h)}</th>
              <td className="num">{a ? a.n : '—'}</td>
              <td className="num">{a ? pct(a.rate) : '—'}</td>
              <td className="num">{a ? sk(bigSkill(a.brier.m1, a.brier.m0)) : '—'}</td>
              <td className="num">{a ? tt(a.t.m1_m0) : '—'}</td>
              <td className="num">{a ? tt(a.t.m1_mc ?? null) : '—'}</td>
              <td className="num">{a ? sk(bigSkill(a.brier.m2, a.brier.m1)) : '—'}</td>
              <td className="num">{a ? tt(a.t.m2_m1) : '—'}</td>
              <td className="num">{a && a.auc.m1 != null ? fmtNum(a.auc.m1, 2) : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

/** 전체 관측일 대비 표본 외 검증: 전체 관측일 모형 대 기저율, 고른 유형의 사건일 대 전체 관측일 모형. 값이 없으면 — */
function PlainCheck({ meta, bm, type }: { meta: EchoMeta; bm: EchoBigMeta; type: string }) {
  const pm = bm.plain
  if (!pm) return null
  const ts = bm.t_star
  const label = meta.types[type]?.label ?? type
  const rows = MARKET.flatMap((id) => bm.hs.map((h) => ({ id, h, c: pm.check[id]?.[String(h)] ?? null })))
  return (
    <div className="scroll" tabIndex={0} role="region" aria-labelledby="echo-plainchk">
      <table>
        <caption id="echo-plainchk">
          전체 관측일 대비 표본 외 검증. '전체 관측일'은 사건이 있든 없든 모든 관측일이다. '전체 관측일 모형'은 전체 관측일로 추정한, 변동성만 쓰는 모형이다. '사건 더미 추가'는 여기에 그날이 어느 유형의 사건일인지를 더한 모형이다(더미의 계수는 0 쪽으로 축소해 추정한다). '기저율'은 그날까지 윈도우가 끝난 모든 관측일 가운데 큰 폭 변동 비율이다.
          앞의 네 열은 전체 관측일을 평가한 값으로, 브라이어 점수 감소율은 전체 관측일 모형이 기저율보다 브라이어 점수가 얼마나 낮아졌는지다. 0보다 크면 낫다.
          뒤의 다섯 열은 '{label}' 사건일만 본 값이다. 사건일은 사건 윈도우가 시작하는 직전 관측일이다.
          차이는 사건일의 실제 큰 폭 변동 비율에서 전체 관측일 모형이 예측한 비율을 뺀 값이다(%p).
          t는 분기 단위 군집으로 구했다. 앞의 t와 t(사건 더미 추가)는 브라이어 점수의 차이(앞 − 뒤)라 음수가 나은 쪽이고 −{ts} 이하이면 *를 붙였다. t(차이)는 양쪽 방향이라 절댓값이 {ts} 이상이면 *를 붙였다.
          큰 폭 변동 표의 '이 유형은 과거에 사건 후가 전체 관측일과 유의하게 달랐다'는 이 표의 t(사건 더미 추가)가 −{ts} 이하인 조합에만 적는다. 그 사건 하나가 달랐다는 뜻이 아니라 이 유형의 과거 사건일 전체에서 그랬다는 뜻이다.
          유형 {pm.types.length}개 × {rows.filter((x) => x.c).length}개 조합을 한꺼번에 본 것이라 우연으로도 한 조합쯤은 통과할 수 있다.
          5영업일 윈도우에는 다른 사건이 들어 있는 날이 많다. 이 사이트가 다루지 않는 발표(미국 고용·물가 등)가 있는 날도 전체 관측일에 들어 있다.
        </caption>
        <thead>
          <tr>
            <th scope="col">지표, 시계</th>
            <th scope="col" className="num">평가한 날 수</th>
            <th scope="col" className="num">큰 폭 변동 비율</th>
            <th scope="col" className="num">브라이어 점수 감소율 (전체 관측일 모형, 기저율 대비)</th>
            <th scope="col" className="num">t (전체 관측일 모형)</th>
            <th scope="col" className="num">사건일 수 ({label})</th>
            <th scope="col" className="num">사건일의 큰 폭 변동 비율</th>
            <th scope="col" className="num">전체 관측일 모형과의 차이</th>
            <th scope="col" className="num">t (차이)</th>
            <th scope="col" className="num">t (사건 더미 추가)</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ id, h, c }) => {
            const d = c?.days ?? null
            const e = c?.events.types[type] ?? null
            return (
              <tr key={`${id}-${h}`}>
                <th scope="row" className="wrap">{meta.outcomes.daily[id]?.label ?? id}, {echoH('daily', h)}</th>
                <td className="num">{d ? d.n : '—'}</td>
                <td className="num">{d ? pct(d.rate) : '—'}</td>
                <td className="num">{d ? (() => { const k = bigSkill(d.brier.a, d.brier.c); return k == null ? '—' : `${fmtSigned(k * 100, 1)}%` })() : '—'}</td>
                <td className="num">{d ? tMark(d.t.a_c, ts) : '—'}</td>
                <td className="num">{e ? e.n : '—'}</td>
                <td className="num">{e ? pct(e.rate) : '—'}</td>
                <td className="num">{ppDiff(e?.excess)}</td>
                <td className="num">{tMark(e?.t_excess, ts, true)}</td>
                <td className="num">{tMark(e?.t.x_a, ts)}</td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

function Fail({ err, onRetry }: { err: ApiError; onRetry: () => void }) {
  const off = err.status === 0 // 연결 실패만. 서버가 답한 오류는 서버 문구만
  return (
    <div role="alert">
      <p><strong>{off ? 'API에 연결할 수 없다.' : '서버가 결과를 주지 않았다.'}</strong> {apiLine(err)}</p>
      {off && <p>API 서버 실행: <code>{UVICORN}</code></p>}
      <button type="button" className="btn" onClick={onRetry}>다시 시도</button>
    </div>
  )
}

/** 유사 사건 탭: 같은 유형에서 크기와 국면이 가까운 과거 사건 후의 기록. 예측이 아니다 */
export function EchoTab({ version, s, update }: { version: string | null; s: UrlState; update: (p: Partial<UrlState>) => void }) {
  const P = useMemo(palette, [])
  const [meta, setMeta] = useState<EchoMeta | null>(null)
  const [metaErr, setMetaErr] = useState<ApiError | null>(null)
  const [res, setRes] = useState<EchoResult | null>(null)
  const [err, setErr] = useState<ApiError | null>(null)
  const [busy, setBusy] = useState(false)
  const [retry, setRetry] = useState(0)
  const [draft, setDraft] = useState(s.echoSize === null ? '' : String(s.echoSize)) // 크기 입력 글자: 칠 때마다 요청하지 않고 blur·Enter에서 반영
  const top = useRef<HTMLHeadingElement>(null) // 다시 시도 뒤 초점
  const again = () => { setRetry((n) => n + 1); top.current?.focus() }

  useEffect(() => {
    setMeta(null)
    setMetaErr(null)
    const ctl = new AbortController()
    fetchEchoMeta(version, ctl.signal).then(setMeta, (e) => { if ((e as Error).name !== 'AbortError') setMetaErr(asError(e)) })
    return () => ctl.abort()
  }, [version, retry])
  useEffect(() => { setDraft(s.echoSize === null ? '' : String(s.echoSize)) }, [s.echoSize])

  // URL의 유형·날짜가 없거나 meta에 없으면 기본값(주소는 건드리지 않는다)
  const { type, date } = meta ? echoPick(meta.types, s.echoType, s.echoDate) : { type: '', date: '' }
  const t = meta?.types[type]
  const size = date === 'now' && t?.size ? s.echoSize : null
  // 텍스트 기준을 쓸 수 없는 까닭(null이면 쓸 수 있다). eb=text여도 쓸 수 없으면 수치 기준으로 찾는다
  const tt = meta?.text?.types[type]
  const textWhy = !meta ? null
    : !meta.text ? '이 데이터에는 공식 발표문이 없어 텍스트로 찾을 수 없다.'
    : !tt?.source || !tt.with_text ? TEXT_OFF_TYPE
    : date === 'now' ? '과거 사건을 고르면 텍스트로 찾을 수 있다.'
    : t?.events.find((e) => e.date === date)?.text ? null : '고른 사건에는 공식 발표문이 없어 텍스트로 찾을 수 없다.'
  const basis = s.echoBasis === 'text' && !textWhy ? 'text' : 'num'
  useEffect(() => {
    if (!meta || !t) return
    const ctl = new AbortController()
    setBusy(true)
    setErr(null)
    fetchEcho(version, { type, date, size, k: s.echoK, criterion: basis === 'text' ? 'text' : 'both' }, ctl.signal).then(
      (r) => { setRes(r); setBusy(false) },
      (e) => { if ((e as Error).name === 'AbortError') return; setRes(null); setErr(asError(e)); setBusy(false) },
    )
    return () => ctl.abort()
  }, [meta, type, date, size, s.echoK, basis, version, retry]) // t는 meta·type에서 정해진다

  if (!meta) {
    return (
      <section className="panel" aria-labelledby="echo-h">
        <h2 id="echo-h" ref={top} tabIndex={-1}>유사 사건</h2>
        {metaErr ? <Fail err={metaErr} onRetry={() => { setMetaErr(null); again() }} /> : <p className="dim" role="status">유사 사건 데이터를 불러오는 중…</p>}
      </section>
    )
  }

  const latest = t?.events[t.events.length - 1]?.date
  const commit = () => {
    const v = parseSize(draft)
    setDraft(v === null ? '' : String(v))
    if (v !== s.echoSize) update({ echoSize: v })
  }
  const nowOk = !!meta.now && Object.values(meta.now.features).every((v) => v != null) // 지금 질의는 국면 특징이 모두 있어야 한다
  const chk = res && meta.check[res.type]
  const sd = fmtDigits(t?.size_sd ?? 1) // 크기는 유형마다 한 자릿수로 통일(사건 목록, 요약, 유사 사건 표)
  const isText = res?.criterion === 'text'
  const bcrit = isText ? 'text' : 'regime'
  const src = meta.text?.sources[meta.text?.types[res?.type ?? '']?.source ?? ''] // 이 유형 발표문의 출처와 이용 조건
  const hasDoc = !!res && (!!res.query.doc?.length || res.neighbors.some((n) => n.doc?.length))
  const mq = (['monthly', 'quarterly'] as const).flatMap((f) => Object.keys(meta.outcomes[f]).filter((o) => res?.summary[f][o]))
  const mqOuts = { ...meta.outcomes.monthly, ...meta.outcomes.quarterly }

  return (
    <section className="panel" aria-labelledby="echo-h">
      <h2 id="echo-h" ref={top} tabIndex={-1}>유사 사건</h2>
      <p className="note">
        기준 사건과 같은 유형의 과거 사건 가운데 크기와 당시의 국면이 가까운 것을 찾아, 그 후에 시장과 가계·기업·정부·국민의 지표가 어떻게 움직였는지 기록으로 보여 준다.
        예측이 아니며 투자 판단의 근거도 아니다. 과거 사건의 월간·분기 지표는 개정된 현재 값이고 당시에 공표된 값이 아니다.
      </p>

      <div className="controls-row">
        <label className="select">
          유형
          <select value={type} onChange={(e) => update({ echoType: e.target.value === 'us_mp' ? null : e.target.value, echoDate: date === 'now' ? 'now' : null, echoSize: null, echoBasis: 'num' })}>
            {Object.keys(meta.types).map((k) => <option key={k} value={k}>{meta.types[k].label}</option>)}
          </select>
        </label>
        <label className="select">
          기준 사건
          <select value={date} onChange={(e) => update({ echoDate: e.target.value === latest ? null : e.target.value })}>
            <option value="now" disabled={!nowOk}>{nowOk ? `지금 일어난다면(국면 = ${meta.now?.date})` : '지금 일어난다면 (최근 시장 데이터가 모자라 쓸 수 없다)'}</option>
            {[...(t?.events ?? [])].reverse().map((e) => (
              <option key={e.date} value={e.date}>{t?.size && e.size != null ? `${e.date} · ${echoSize(e.size, t.unit, sd)}` : e.date}</option>
            ))}
          </select>
        </label>
        {date === 'now' && t?.size && (
          <label className="select">
            크기 ({t.unit})
            <input
              type="number" step="any" min={-1000} max={1000} value={draft} onChange={(e) => setDraft(e.target.value)} onBlur={commit} aria-describedby="echo-size-hint"
              onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); commit() } }}
            />
          </label>
        )}
        {date === 'now' && t?.size && <span id="echo-size-hint" className="dim small">비우면 국면만으로 찾는다</span>}
        {date === 'now' && t && !t.size && <span className="dim small">이 유형은 크기가 없어 국면만으로 찾는다.</span>}
        <fieldset className="seg" aria-describedby={textWhy ? 'echo-basis-why' : undefined}>
          <legend>검색 기준</legend>
          {([['num', '수치(크기·국면)'], ['text', '텍스트(공식 발표문)']] as const).map(([v, name]) => (
            <label key={v}>
              <input type="radio" name="echo-basis" value={v} checked={basis === v} disabled={v === 'text' && !!textWhy} onChange={() => update({ echoBasis: v })} />
              <span>{name}</span>
            </label>
          ))}
        </fieldset>
        <label className="select">
          유사 사건 수(k)
          <select value={s.echoK} onChange={(e) => update({ echoK: Number(e.target.value) })}>
            {meta.ks.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
        </label>
      </div>
      {textWhy && <p id="echo-basis-why" className="dim small">텍스트로 찾기: {textWhy}</p>}
      <p className="dim small" role="status">{busy ? '유사 사건을 찾는 중…' : ' '}</p>

      {err ? <Fail err={err} onRetry={again} /> : !res ? null : (
        <div className={busy ? 'is-busy' : undefined} aria-busy={busy}>
          <h3>기준 사건</h3>
          <dl className="facts">
            <dt>날짜</dt><dd>{res.query.now ? `지금 (국면 기준일 ${meta.now?.date ?? '—'})` : res.query.date}</dd>
            <dt>크기</dt>
            <dd>{meta.types[res.type].size ? `${res.query.size == null ? '입력 없음' : echoSize(res.query.size, meta.types[res.type].unit, sd)} · ${meta.types[res.type].meaning}` : meta.types[res.type].meaning}</dd>
            <dt>검색 기준</dt><dd>{CRIT[res.criterion] ?? res.criterion} · {res.gap_days ? `기준 사건보다 ${res.gap_days}일 넘게 앞선 사건 ${res.n_candidates}개 가운데` : `후보 ${res.n_candidates}개 가운데`} 가까운 유사 사건 {res.neighbors.length}개</dd>
          </dl>
          {res.query.doc?.length ? <p className="small">발표문: <Docs docs={res.query.doc} /></p> : null}
          {res.query.lead && <blockquote className="dim small">{res.query.lead}</blockquote>}
          {meta.types[res.type].note && <p className="dim small">{meta.types[res.type].note}</p>}
          <h4 className="grp">당시의 국면</h4>
          <dl className="facts">
            {Object.entries(meta.features).map(([k, x]) => (
              <div key={k} className="contents">
                <dt>{x.label}{k === 'cpi_yoy' && <span className="dim small"> ({res.query.now && meta.now ? `${meta.now.cpi_month} 기준` : '두 달 전 달 기준'})</span>}</dt>
                <dd>{echoFeat(res.query.features[k], x.unit)}</dd>
              </div>
            ))}
          </dl>

          <h3>유사한 과거 사건</h3>
          {res.neighbors.length === 0 ? <p className="dim">비교할 과거 사건이 없다.</p> : (
            <div className="scroll" tabIndex={0} role="region" aria-labelledby="echo-nb">
              <table>
                <caption id="echo-nb">{isText ? '같은 유형에서 발표문의 텍스트가 가까운 순서의 과거 사건. 텍스트 유사도는 클수록 가깝다.' : '같은 유형에서 가까운 순서의 과거 사건. 거리는 후보들의 표준편차로 나눈 값이라 단위가 없고, 작을수록 가깝다.'}</caption>
                <thead>
                  <tr>
                    <th scope="col" className="num">순위</th>
                    <th scope="col">날짜</th>
                    <th scope="col" className="num">크기</th>
                    {isText ? <th scope="col" className="num">텍스트 유사도</th> : <th scope="col" className="num">거리 (합친 값, 아래 줄은 크기 · 국면)</th>}
                    {hasDoc && <th scope="col">발표문</th>}
                    {Object.entries(meta.features).map(([k, x]) => <th scope="col" key={k} className="num">{x.label} ({x.unit})</th>)}
                  </tr>
                </thead>
                <tbody>
                  {res.neighbors.map((n, i) => (
                    <tr key={n.date}>
                      <th scope="row" className="num">{i + 1}</th>
                      <td className="nowrap">{n.date}</td>
                      <td className="num">{echoSize(n.size, meta.types[res.type].unit, sd)}</td>
                      {isText ? <td className="num">{n2(n.sim)}</td> : <td className="num">{n2(n.distance)}<br /><span className="band">{n2(n.d_size)} · {n2(n.d_regime)}</span></td>}
                      {hasDoc && (
                        <td className="wrap small">
                          <Docs docs={n.doc} />
                          {n.lead && <details><summary>첫머리<span className="sr-only"> ({n.date})</span></summary>{n.lead}</details>}
                        </td>
                      )}
                      {Object.entries(meta.features).map(([k, x]) => <td key={k} className="num">{echoFeat(n.features[k], x.unit)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {src && hasDoc && (
            <p className="dim small">
              발표문 출처: {src.label}. {src.note}
              {isText && ` 텍스트가 유사한 사건이다. 임베딩 모델(${meta.text?.model})이 측정한 유사도이고, 내용을 이해해서 고른 것이 아니다.`}
            </p>
          )}

          <ul className="legend" aria-label="차트 범례 (아래 모든 차트)">
            <li><LineKey color="var(--ink-3)" width={1} /> 유사 사건 하나하나 (가는 선)</li>
            <li><LineKey color="var(--ink)" dash={DASH.recursive} width={2.5} /> 유사 사건 중앙값 (굵은 점선)</li>
            {res.query.daily && <li><LineKey color="var(--accent)" width={3.5} /> 기준 사건의 실제 경로 (가장 굵은 실선)</li>}
          </ul>

          <h3>당시 시장 (일별)</h3>
          <p className="dim small">가로축은 사건 후 영업일이다. 0은 사건 직전이며 값은 0으로 놓았다.</p>
          <div className="grid">
            {MARKET.filter((id) => res.summary.daily[id]).map((id) => (
              <EchoCard key={id} P={P} f="daily" id={id} o={meta.outcomes.daily[id]} hs={meta.horizons.daily} r={res} />
            ))}
          </div>
          <EchoTable id="echo-d" title={`표 보기 (일별 ${Object.keys(meta.outcomes.daily).length}개 지표)`} caption="사건 후 일별 변화: 유사 사건 중앙값, [최소, 최대], 오른 사건 수/값이 있는 유사 사건 수" f="daily" meta={meta} r={res} />

          {res.big && (
            <>
              <h3>{res.query.now ? '큰 폭 변동 확률' : '큰 폭 변동 여부'}</h3>
              <BigTable meta={meta} big={res.big} r={res} />
              <p className="dim small">
                임계값은 사건 직전까지의 데이터로 정한 경계이며, 변화의 크기가 이 경계를 넘으면 큰 폭 변동으로 센다.
                확률은 과거 데이터로 계산한 값이고 방향(오를지 내릴지)은 말하지 않는다.
                확률이 '—'인 조합은 표본 외 검증을 통과하지 못했거나, 과거 사건이면 그 사건 때는 같은 유형의 이전 사건이나 모형을 추정할 기록이 모자랐던 경우다.
                {meta.big && !Object.values(meta.big.check[bcrit] ?? {}).some((c) => Object.values(c).some((x) => x.verified.echo)) && ` 유사 사건을 반영한 값은 표시하지 않는다. ${isText ? '텍스트 유사도로 고른 유사 사건' : '사건 전에 아는 정보로 고른 유사 사건'}이 검증을 통과한 조합이 없다.`}
              </p>
            </>
          )}

          <h3>당시 경제주체 지표 (월간·분기)</h3>
          <p className="dim small">가로축은 사건이 난 달(0) 기준 개월 수, 실질 GDP는 분기 수다. −1은 사건 직전이며 값은 0으로 놓았다.</p>
          {byGroup(mqOuts, meta.groups, mq).map((g) => (
            <div key={g.key}>
              {g.label && <h4 className="grp">{g.label}</h4>}
              <div className="grid">
                {g.ids.map((id) => {
                  const f = meta.outcomes.quarterly[id] ? 'quarterly' : 'monthly'
                  return <EchoCard key={id} P={P} f={f} id={id} o={mqOuts[id]} hs={meta.horizons[f]} r={res} />
                })}
              </div>
            </div>
          ))}
          <EchoTable id="echo-m" title="표 보기 (월간 지표)" caption="사건 후 월간 변화: 유사 사건 중앙값, [최소, 최대], 오른 사건 수/값이 있는 유사 사건 수" f="monthly" meta={meta} r={res} />
          <EchoTable id="echo-q" title="표 보기 (분기 지표)" caption="사건 후 분기 변화: 유사 사건 중앙값, [최소, 최대], 오른 사건 수/값이 있는 유사 사건 수" f="quarterly" meta={meta} r={res} />

          <h3>표본 외 검증 결과</h3>
          {!chk ? <p className="dim">이 유형의 검증 결과가 없다.</p> : !chk.available ? <p className="dim">{chk.reason ?? '검증할 사건이 부족하다.'}</p> : (
            <>
              <p className="small">
                {meta.types[res.type].size ? '크기와 국면' : '국면'}을 기준으로{meta.types[res.type].size ? '' : '(이 유형은 크기가 없다)'} 유사 사건 {meta.k}개를 찾아 실현값과 비교한 결과다.
                {meta.gap && ` 기준 사건보다 ${meta.gap.daily}일 넘게 앞선 사건만 후보로 썼고,`}
                {meta.min_past != null && ` 후보가 ${meta.min_past}건 이상인 기준 사건만 평가했다.`} 평가한 과거 사건은 {chk.n}건이다.{' '}
                제곱오차 비율이 1보다 크면 유사 사건의 평균이 '무변화 예측'보다 오차가 컸다는 뜻이다.
              </p>
              {(res.criterion !== (meta.types[res.type].size ? 'both' : 'regime') || res.k !== meta.k) && (
                <p className="small">지금 화면은 검색 기준이 '{CRIT[res.criterion] ?? res.criterion}', 유사 사건 {res.k}개라서 아래 숫자의 조건과 다르다.</p>
              )}
              {meta.types[res.type].note && <p className="dim small">{meta.types[res.type].note}</p>}
              <ul className="assumptions small">
                {MARKET.map((id) => echoCheckLine(meta.outcomes.daily[id]?.label ?? id, 1, chk.cells?.[id]?.['1'])).filter(Boolean).map((x) => <li key={x}>{x}</li>)}
              </ul>
            </>
          )}

          {meta.big && (!isText || meta.big.check.text) && (
            <>
              <h4 className="grp">큰 폭 변동 확률의 표본 외 검증</h4>
              <BigCheck meta={meta} bm={meta.big} crit={bcrit} />
              {meta.big.plain && (
                <>
                  <h4 className="grp">전체 관측일 대비 표본 외 검증</h4>
                  <PlainCheck meta={meta} bm={meta.big} type={res.type} />
                </>
              )}
            </>
          )}

          <h3>한계</h3>
          <ul className="assumptions small">{[...new Set([...meta.limits, ...(meta.big?.limits ?? []), ...(meta.text?.limits ?? [])])].map((x) => <li key={x}>{x}</li>)}</ul>
        </div>
      )}
    </section>
  )
}
