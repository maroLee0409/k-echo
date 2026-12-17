import { useMemo, type ReactNode } from 'react'
import type { Groups, Meta, Outcome, Simulation } from './api'
import { Chart, DASH, LineKey, palette, type Option, type Palette } from './Chart'
import {
  CMP_LABEL, MINUS, TYPICAL_SURPRISE_BP, byGroup, countExcl, excludesZero, fmtBand, fmtDigits, fmtNum, fmtShock, fmtSigned, outcomeExtra, responseUnit, type UrlState,
} from './lib'

// 일별 사건 연구의 작은 차트와 표. 시나리오 탭(FOMC, 충격 크기에 맞춤)과 이슈 탭(유형별, 충격 1단위)이 같이 쓴다

/** 한 결과(점추정 + 68%·90% 구간 + 관측 수). 유형별 결과의 mean은 response로 넘긴다 */
export interface Daily { response: number[]; lo68: number[]; hi68: number[]; lo90: number[]; hi90: number[]; n: number[] }

const row = (k: string, v: string) => `<div class="tt-row"><span>${k}</span><b>${v}</b></div>`
/** 시차 i 한 칸의 소수 자릿수(작은 값은 넷째 자리) */
const dg = (b: Daily, i: number) => fmtDigits(b.response[i], b.lo90[i], b.hi90[i])
const nRange = (n: number[]) => (Math.min(...n) === Math.max(...n) ? String(n[0]) : `${Math.min(...n)}~${Math.max(...n)}`)

export function dailyOption(b: Daily, hs: number[], u: string, P: Palette, over?: Daily, overLabel?: string): Option {
  const hidden = { lineStyle: { opacity: 0 }, symbol: 'none', silent: true, emphasis: { disabled: true }, stackStrategy: 'all' } as const
  const band = (key: string, lo: number[], hi: number[], color: string) => [
    { type: 'line' as const, data: lo, stack: key, ...hidden },
    { type: 'line' as const, data: hi.map((x, i) => x - lo[i]), stack: key, areaStyle: { color, opacity: 1 }, ...hidden },
  ]
  return {
    textStyle: { fontFamily: P.font, color: P.ink3 },
    grid: { left: 4, right: 12, top: 10, bottom: 4, outerBoundsMode: 'same', outerBoundsContain: 'axisLabel' },
    tooltip: {
      trigger: 'axis', backgroundColor: P.surface2, borderColor: P.line, textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
      axisPointer: { type: 'line', lineStyle: { color: P.axis } },
      formatter: (ps: unknown) => {
        const i = ((Array.isArray(ps) ? ps[0] : ps) as { dataIndex: number }).dataIndex
        return `<div class="tt-head">발표 후 ${hs[i]}영업일</div>` + row('반응', fmtSigned(b.response[i], dg(b, i)) + u) + row('68% 구간', fmtBand(b.lo68[i], b.hi68[i], dg(b, i))) +
          row('90% 구간', fmtBand(b.lo90[i], b.hi90[i], dg(b, i))) + row('n', String(b.n[i])) + (over ? row(overLabel ?? '비교', fmtSigned(over.response[i], dg(b, i)) + u) : '')
      },
    },
    xAxis: {
      type: 'category', boundaryGap: false, data: hs.map(String),
      axisLine: { onZero: false, lineStyle: { color: P.axis } }, axisTick: { show: false }, axisLabel: { color: P.ink3, fontSize: 11 },
    },
    yAxis: {
      type: 'value', splitLine: { lineStyle: { color: P.grid } },
      axisLabel: { color: P.ink3, fontSize: 11, formatter: (x: number) => (x < 0 ? MINUS + -x : String(x)) },
    },
    series: [
      ...band('b90', b.lo90, b.hi90, P.band90),
      ...band('b68', b.lo68, b.hi68, P.band68),
      ...(over ? [{ type: 'line' as const, data: over.response, symbol: 'none', z: 3, emphasis: { disabled: true }, lineStyle: { width: 1.5, color: P.cmp.with_crisis, type: [...DASH.with_crisis] } }] : []),
      {
        type: 'line', data: b.response, symbol: 'circle', symbolSize: 6, z: 4,
        lineStyle: { width: 2, color: P.accent }, itemStyle: { color: P.accent, borderColor: P.surface2, borderWidth: 1 },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: P.axis, width: 1, type: 'solid' }, data: [{ yAxis: 0 }] },
      },
    ],
  }
}

/** 경제 주체 묶음의 제목(이름이 없는 묶음은 제목 없음) */
const GroupHead = ({ label, note, H = 'h4' }: { label: string; note: string; H?: 'h3' | 'h4' }) => label ? (
  <>
    <H className="grp">{label}</H>
    {note && <p className="small dim">{note}</p>}
  </>
) : null

/** 결과마다 작은 차트 하나, 경제 주체별로 묶어서. from = 유형 표본 시작(이보다 늦게 시작하는 자료만 시작월을 보인다) */
export function DailyGrid({ outcomes, groups, bands, hs, over, overLabel, busy, from, H }: {
  outcomes: Record<string, Outcome>; groups?: Groups; bands: Record<string, Daily>; hs: number[]; over?: Record<string, Daily>; overLabel?: string; busy?: boolean; from?: string; H?: 'h3' | 'h4'
}) {
  const P = useMemo(palette, [])
  return (
    <div className={busy ? 'is-busy' : undefined} aria-busy={busy}>
      {byGroup(outcomes, groups, Object.keys(outcomes).filter((id) => bands[id])).map((g) => (
        <div key={g.key}>
          <GroupHead label={g.label} note={g.note} H={H} />
          <div className="grid">
            {g.ids.map((id) => {
              const b = bands[id]
              const u = responseUnit(outcomes[id].unit)
              const last = hs.length - 1
              const from2 = outcomeExtra({ ...outcomes[id], note: '' }, from)
              return (
                <figure key={id} className="card">
                  <figcaption>
                    <span className="card-title">{outcomes[id].label}</span>
                    <span className="card-unit">{u}{from2 && ` · ${from2}`}</span>
                    <span className="card-sum est">{hs[0]}영업일 {fmtSigned(b.response[0], dg(b, 0))}{u} · {hs[last]}영업일 {fmtSigned(b.response[last], dg(b, last))}{u}</span>
                  </figcaption>
                  <Chart
                    option={dailyOption(b, hs, u, P, over?.[id], overLabel)}
                    label={`${outcomes[id].label} 일별 반응: ${hs.map((h, i) => `${h}영업일 ${fmtSigned(b.response[i], dg(b, i))}${u} (68% 구간 ${fmtBand(b.lo68[i], b.hi68[i], dg(b, i))})`).join('; ')}.`}
                  />
                </figure>
              )
            })}
          </div>
        </div>
      ))}
    </div>
  )
}

/** 결과 × 시차 표: 점추정 + [68% 구간], * = 90% 구간이 0을 벗어남, n. 경제 주체마다 tbody 하나 */
export function DailyTable({ id, caption, outcomes, groups, bands, hs, busy, from }: {
  id: string; caption: ReactNode; outcomes: Record<string, Outcome>; groups?: Groups; bands: Record<string, Daily>; hs: number[]; busy?: boolean; from?: string
}) {
  return (
    <div className="scroll" tabIndex={0} role="region" aria-labelledby={id}>
      <table className={busy ? 'is-busy' : undefined}>
        <caption id={id}>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">변수 (단위)</th>
            {hs.map((h) => <th scope="col" key={h} className="num">{h}영업일</th>)}
            <th scope="col" className="num">n</th>
          </tr>
        </thead>
        {byGroup(outcomes, groups, Object.keys(outcomes).filter((o) => bands[o])).map((g) => (
          <tbody key={g.key}>
            {g.label && <GroupRow label={g.label} note={g.note} span={hs.length + 2} />}
            {g.ids.map((o) => {
              const b = bands[o]
              const u = responseUnit(outcomes[o].unit)
              const extra = outcomeExtra(outcomes[o], from)
              return (
                <tr key={o}>
                  <th scope="row" className="wrap">{outcomes[o].label} <span className="dim">({u})</span>{extra && <><br /><span className="dim small">{extra}</span></>}</th>
                  {hs.map((h, i) => (
                    <td key={h} className="num">
                      <span className="est">{fmtSigned(b.response[i], dg(b, i))}{u}</span>
                      {excludesZero(b.lo90[i], b.hi90[i]) && <><span className="mark" aria-hidden="true">*</span><span className="sr-only">(90% 구간이 0을 포함하지 않음)</span></>}
                      <br />
                      <span className="band">{fmtBand(b.lo68[i], b.hi68[i], dg(b, i))}</span>
                    </td>
                  ))}
                  <td className="num">{nRange(b.n)}</td>
                </tr>
              )
            })}
          </tbody>
        ))}
      </table>
    </div>
  )
}

/** 표 안의 경제 주체 머리줄 */
export const GroupRow = ({ label, note, span }: { label: string; note: string; span: number }) => (
  <tr><th scope="rowgroup" colSpan={span} className="grp wrap">{label}{note && <> <span className="dim small">{note}</span></>}</th></tr>
)

const ranges = (r: [string, string][]) => (r.length ? r.map((x) => x.join(' ~ ')).join(', ') : '없음')

/** 시나리오 탭: FOMC 발표 후 일별 금융시장 반응(사건 연구). 월간 모형 위에 둔다 */
export function EventStudySection({ meta, sim, busy, s, update, monthlyMarked, monthlyCells }: {
  meta: Meta; sim: Simulation | null; busy: boolean; s: UrlState; update: (p: Partial<UrlState>) => void; monthlyMarked: number; monthlyCells: number
}) {
  const em = meta.event_study
  const es = sim?.event_study
  const hs = es?.horizons ?? em?.horizons ?? [1, 2, 5, 10, 20]
  const title = `발표 후 ${hs[hs.length - 1]}영업일: 일별 금융시장 반응 (사건 연구)`
  if (!em || (sim && !es)) {
    return (
      <section className="panel" aria-labelledby="es-h">
        <h2 id="es-h">{title}</h2>
        <p className="dim">이 모델 version에는 일별 사건 연구 결과가 없다.</p>
      </section>
    )
  }
  const shock = sim?.shock_bp ?? s.shock
  const outs = Object.keys(em.outcomes).filter((o) => es?.main[o])
  const cells = outs.length * hs.length
  const marked = es ? countExcl(outs.map((o) => es.main[o])) : 0
  const firstDay = es ? countExcl(outs.map((o) => es.main[o]), [0]) : 0
  const sharper = cells > 0 && marked / cells > monthlyMarked / Math.max(1, monthlyCells)
  const typical = es && shock !== 0
    ? byGroup(em.outcomes, em.groups, outs).map((g) => ({
      key: g.key, label: g.label,
      text: g.ids.map((o) => {
        const u = responseUnit(em.outcomes[o].unit)
        const v = (es.main[o].response[0] * TYPICAL_SURPRISE_BP) / shock
        return `${em.outcomes[o].label} ${fmtSigned(v, u === '%p' ? 3 : fmtDigits(v))}${u}`
      }).join(', '),
    }))
    : []

  return (
    <section className="panel" aria-labelledby="es-h">
      <h2 id="es-h">{title}</h2>
      <p className="lede">
        충격 {fmtShock(shock)}에 대한 한국 금융시장의 일별 반응. FOMC 발표 {em.sample.n}건({em.sample.start} ~ {em.sample.end}, 제외 {ranges(em.sample.exclude)})에서 발표별 변화를 서프라이즈에 회귀했다.
        가로축 = 발표 후 영업일(간격은 같게 그렸다).
      </p>
      {es && (
        <ul className="notes">
          {shock !== 0 && <li>
            {sharper ? '일별 추정은 월간 모형보다 훨씬 또렷하다' : '일별 추정이 월간 모형보다 또렷하지 않다'}: 일별 표 {cells}개 조합 중 {marked}개(1영업일은 {outs.length}개 중 {firstDay}개)에서
            90% 구간이 0을 벗어난다. 아래 월간 표는 {monthlyCells}개 조합 중 {monthlyMarked}개다.
          </li>}
          <li>
            {shock === 0
              ? `충격 0bp에서는 반응도 0이다. 보통 크기의 FOMC 서프라이즈는 2년물 기준 표준편차 약 ${TYPICAL_SURPRISE_BP}bp다.`
              : `충격 ${fmtShock(shock)}는 보통 크기의 FOMC 서프라이즈(2년물 기준 표준편차 약 ${TYPICAL_SURPRISE_BP}bp)의 ${fmtNum(Math.abs(shock) / TYPICAL_SURPRISE_BP, 1)}배다. +${TYPICAL_SURPRISE_BP}bp 서프라이즈라면 1영업일 반응은 다음과 같다.`}
            {typical.length > 0 && <ul>{typical.map((g) => <li key={g.key}>{g.label && <strong>{g.label}</strong>} {g.text}</li>)}</ul>}
          </li>
        </ul>
      )}
      <ul className="legend" aria-label="범례">
        <li><LineKey color="var(--accent)" /> 반응 점추정</li>
        <li><span className="swatch" style={{ background: 'var(--band-68)' }} /> 68% 구간</li>
        <li><span className="swatch" style={{ background: 'var(--band-90)' }} /> 90% 구간 (HC1 표준오차, 정규 근사)</li>
        {s.esCrisis && <li><LineKey color="var(--cmp-crisis)" dash={DASH.with_crisis} width={1.5} /> {CMP_LABEL.with_crisis}</li>}
      </ul>
      <fieldset className="checks">
        <legend className="sr-only">비교</legend>
        <label>
          <input type="checkbox" checked={s.esCrisis} onChange={(e) => update({ esCrisis: e.target.checked })} />
          <LineKey color="var(--cmp-crisis)" dash={DASH.with_crisis} width={1.5} />
          <span>{CMP_LABEL.with_crisis} 겹쳐 보기</span>
          <span className="dim small">2008-07 ~ 2009-06도 넣은 {em.sample_with_crisis.n}건 (반응만, 구간 없음)</span>
        </label>
      </fieldset>
      {!es ? (
        <p className="dim">반응을 불러오는 중…</p>
      ) : (
        <>
          <DailyGrid outcomes={em.outcomes} groups={em.groups} from={em.sample.start} bands={es.main} hs={hs} over={s.esCrisis ? es.with_crisis : undefined} overLabel={CMP_LABEL.with_crisis} busy={busy} H="h3" />
          <DailyTable
            id="es-tbl"
            outcomes={em.outcomes}
            groups={em.groups}
            from={em.sample.start}
            bands={es.main}
            hs={hs}
            busy={busy}
            caption={<>충격 {fmtShock(shock)}에 대한 일별 반응: 점추정과 [68% 구간], n = 발표 수. <span className="mark">*</span> = 90% 구간이 0을 포함하지 않는 조합 (지금 {marked}개 / {cells}개 조합).</>}
          />
        </>
      )}
      <h3>윈도우 규칙</h3>
      <p className="small">{em.window}</p>
      <h3>한계</h3>
      <ul className="assumptions small">
        {[...em.limits, ...em.warnings].map((x) => <li key={x}>{x}</li>)}
      </ul>
    </section>
  )
}
