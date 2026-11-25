import { useMemo } from 'react'
import type { Meta, Series, Simulation } from './api'
import { Chart, DASH, LineKey, palette, type Option, type Palette } from './Chart'
import { EventStudySection } from './EventStudy'
import {
  CMP_LABEL, COMPARISONS, GRID, MINUS, excludesZero, fmtBand, fmtLevel, fmtShock, fmtSigned, horizonLabel, responseUnit, toLevel,
  type Cmp, type UrlState,
} from './lib'

const TABLE_H = [0, 1, 3, 6, 12]
const CMP_VAR: Record<Cmp, string> = { recursive: 'var(--cmp-recursive)', with_crisis: 'var(--cmp-crisis)', pre2020: 'var(--cmp-pre2020)' }

interface Props {
  meta: Meta
  sim: Simulation | null
  series: Record<string, Series> | null
  busy: boolean
  s: UrlState
  update: (p: Partial<UrlState>) => void
  goto: (id: string) => void
}

const row = (k: string, v: string) => `<div class="tt-row"><span>${k}</span><b>${v}</b></div>`

function frame(P: Palette): Option {
  return {
    textStyle: { fontFamily: P.font, color: P.ink3 },
    grid: { left: 4, right: 12, top: 10, bottom: 4, outerBoundsMode: 'same', outerBoundsContain: 'axisLabel' },
    yAxis: { type: 'value', axisLabel: { color: P.ink3, fontSize: 11 }, splitLine: { lineStyle: { color: P.grid } } },
  }
}

const tooltip = (P: Palette, html: (i: number) => string): Option['tooltip'] => ({
  trigger: 'axis',
  backgroundColor: P.surface2,
  borderColor: P.line,
  textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
  axisPointer: { type: 'line', lineStyle: { color: P.axis } },
  formatter: (ps: unknown) => html(((Array.isArray(ps) ? ps[0] : ps) as { dataIndex: number }).dataIndex),
})

// 기준 대비 변화: 90%·68% 띠(쌓은 영역), 비교 블록 가는 선, 반응 선, 0선
function changeOption(id: string, sim: Simulation, cmp: Cmp[], unit: string, P: Palette): Option {
  const v = sim.variables[id]
  const u = responseUnit(unit)
  const hidden = { lineStyle: { opacity: 0 }, symbol: 'none', silent: true, emphasis: { disabled: true }, stackStrategy: 'all' } as const
  const band = (key: string, lo: number[], hi: number[], color: string) => [
    { type: 'line' as const, data: lo, stack: key, ...hidden },
    { type: 'line' as const, data: hi.map((x, i) => x - lo[i]), stack: key, areaStyle: { color, opacity: 1 }, ...hidden },
  ]
  const y = frame(P).yAxis as object
  return {
    ...frame(P),
    yAxis: { ...y, axisLabel: { color: P.ink3, fontSize: 11, formatter: (x: number) => (x < 0 ? MINUS + -x : String(x)) } },
    tooltip: tooltip(P, (h) =>
      `<div class="tt-head">${sim.periods[h]} · ${horizonLabel(h)}</div>` +
      row('반응', fmtSigned(v.response[h]) + u) +
      row('68% 구간', fmtBand(v.lo68[h], v.hi68[h])) +
      row('90% 구간', fmtBand(v.lo90[h], v.hi90[h])) +
      cmp.map((c) => row(CMP_LABEL[c], fmtSigned(sim.comparisons[c][id].response[h]) + u)).join('')),
    xAxis: {
      type: 'category', boundaryGap: false,
      data: sim.periods.map((_, h) => (h === 0 ? '당월' : String(h))),
      axisLine: { onZero: false, lineStyle: { color: P.axis } }, axisTick: { show: false },
      axisLabel: { color: P.ink3, fontSize: 11, interval: (i: number) => i % 3 === 0 },
    },
    series: [
      ...band('b90', v.lo90, v.hi90, P.band90),
      ...band('b68', v.lo68, v.hi68, P.band68),
      ...cmp.map((c) => ({
        type: 'line' as const, data: sim.comparisons[c][id].response, symbol: 'none', z: 3, emphasis: { disabled: true },
        lineStyle: { width: 1.5, color: P.cmp[c], type: [...DASH[c]] },
      })),
      {
        type: 'line', data: v.response, symbol: 'circle', symbolSize: 8, showSymbol: false, z: 4,
        lineStyle: { width: 2, color: P.accent }, itemStyle: { color: P.accent, borderColor: P.surface2, borderWidth: 2 },
        markLine: { silent: true, symbol: 'none', label: { show: false }, lineStyle: { color: P.axis, width: 1, type: 'solid' }, data: [{ yAxis: 0 }] },
      },
    ],
  }
}

// 수준: 관측(최근 36개월, 실선) + 기준 전망(점선)·충격 시나리오(파선), 원자료 단위
function levelOption(id: string, meta: Meta, sim: Simulation, obs: Series, P: Palette): Option {
  const v = sim.variables[id]
  const tf = meta.variables[id].transform
  const unit = meta.series[id].unit
  const om = new Map(obs.observations.map((o) => [o.period, o.value]))
  const hOf = new Map(sim.periods.map((p, h) => [p, h]))
  const cats = [...new Set([...om.keys(), ...sim.periods])].sort()
  const model = (a: number[]) => cats.map((p) => (hOf.has(p) ? toLevel(a[hOf.get(p)!], tf) : null))
  const observed = cats.map((p) => om.get(p) ?? null)
  const base = model(v.baseline.mean)
  const scen = model(v.scenario)
  const f = (x: number | null) => (x === null ? '' : fmtLevel(x, unit))
  return {
    ...frame(P),
    yAxis: { ...(frame(P).yAxis as object), scale: true },
    tooltip: tooltip(P, (i) =>
      `<div class="tt-head">${cats[i]}${hOf.has(cats[i]) ? ' · ' + horizonLabel(hOf.get(cats[i])!) : ''}</div>` +
      (observed[i] !== null ? row('관측', f(observed[i])) : '') +
      (base[i] !== null ? row('기준 전망', f(base[i])) + row('충격 시나리오', f(scen[i])) : '')),
    xAxis: {
      type: 'category', boundaryGap: false, data: cats,
      axisLine: { onZero: false, lineStyle: { color: P.axis } }, axisTick: { show: false },
      axisLabel: { color: P.ink3, fontSize: 11, hideOverlap: true },
    },
    series: [
      { name: '관측', type: 'line', data: observed, symbol: 'none', z: 3, lineStyle: { width: 2, color: P.obs } },
      {
        name: '기준 전망', type: 'line', data: base, symbol: 'none', z: 4, lineStyle: { width: 2, color: P.accentInk, type: [...DASH.baseline] },
        markArea: { silent: true, itemStyle: { color: P.wash }, data: [[{ xAxis: sim.periods[0] }, { xAxis: sim.periods[sim.periods.length - 1] }]] },
      },
      { name: '충격 시나리오', type: 'line', data: scen, symbol: 'none', z: 5, lineStyle: { width: 2, color: P.accent, type: [...DASH.scenario] } },
    ],
  }
}

export function ScenarioTab({ meta, sim, series, busy, s, update, goto }: Props) {
  const P = useMemo(palette, [])
  const last = (sim?.periods.length ?? 13) - 1

  const cards = useMemo(() => {
    if (!sim) return null
    return GRID.map((id) => {
      const label = meta.variables[id].label
      const u = responseUnit(meta.variables[id].unit)
      const v = sim.variables[id]
      if (s.view === 'change') {
        const at = (h: number) => `${horizonLabel(h)}(${sim.periods[h]}) ${fmtSigned(v.response[h])}${u}, 68% 구간 ${fmtBand(v.lo68[h], v.hi68[h])}`
        return {
          id, label, unit: u, option: changeOption(id, sim, s.cmp, meta.variables[id].unit, P),
          summary: `당월 ${fmtSigned(v.response[0])}${u} · 12개월 ${fmtSigned(v.response[last])}${u}`,
          aria: `${label} 반응, 충격 ${fmtShock(sim.shock_bp)}: ${at(0)}; ${at(last)}.`,
        }
      }
      const obs = series?.[id]
      if (!obs || !obs.observations.length) return { id, label, unit: meta.series[id].unit, option: null, summary: '관측 자료 불러오는 중', aria: '' }
      const tf = meta.variables[id].transform
      const su = meta.series[id].unit
      const lo = obs.observations[obs.observations.length - 1]
      const lv = (a: number[], h: number) => fmtLevel(toLevel(a[h], tf), su)
      const at = (h: number) => `${horizonLabel(h)}(${sim.periods[h]}) 기준 전망 ${lv(v.baseline.mean, h)}, 충격 시나리오 ${lv(v.scenario, h)}`
      return {
        id, label, unit: su, option: levelOption(id, meta, sim, obs, P),
        summary: `관측 ${fmtLevel(lo.value, su)} (${lo.period}) → 12개월 시나리오 ${lv(v.scenario, last)}`,
        aria: `${label} 수준: 최근 관측 ${fmtLevel(lo.value, su)} (${lo.period}); ${at(0)}; ${at(last)}.`,
      }
    })
  }, [sim, series, s.view, s.cmp, meta, P, last])

  const shock = sim?.shock_bp ?? s.shock
  const dir = shock > 0 ? '긴축 서프라이즈' : shock < 0 ? '완화 서프라이즈' : '충격 없음'
  const marked = sim ? GRID.flatMap((id) => TABLE_H.filter((h) => excludesZero(sim.variables[id].lo90[h], sim.variables[id].hi90[h]))).length : 0
  const crisis = meta.identification.instrument_exclude
    .filter(([a, b]) => !meta.with_crisis.identification.instrument_exclude.some(([c, d]) => a === c && b === d))
    .map((r) => r.join('~')).join(', ')
  const hint: Record<Cmp, string> = {
    recursive: '촐레스키(변수 순서) 식별. 정보 효과가 섞여 부호가 엇갈려 비교용으로만 둔다',
    with_crisis: `식별에서 빼던 ${crisis || '위기 구간'}도 넣은 결과`,
    pre2020: `VAR 표본 ${meta.pre2020.sample.start} ~ ${meta.pre2020.sample.end}`,
  }

  return (
    <>
      <EventStudySection meta={meta} sim={sim} busy={busy} s={s} update={update} monthlyMarked={marked} monthlyCells={GRID.length * TABLE_H.length} />

      <section className="panel" aria-labelledby="scn-h">
        <div className="panel-head">
          <h2 id="scn-h">
            발표 후 12개월: 월간 모형 <span className="dim">· 충격 {fmtShock(shock)} {dir}</span>
          </h2>
          <fieldset className="seg">
            <legend className="sr-only">보기</legend>
            {(['change', 'level'] as const).map((v) => (
              <label key={v}>
                <input type="radio" name="view" value={v} checked={s.view === v} onChange={() => update({ view: v })} />
                <span>{v === 'change' ? '기준 대비 변화' : '수준'}</span>
              </label>
            ))}
          </fieldset>
        </div>

        {s.view === 'change' ? (
          <>
            <p className="lede">
              충격이 없을 때(기준 전망)와의 차이. 가로축은 충격 후 개월, 당월 = {meta.periods[0]}. 단위는 차트 제목 옆(% 또는 %p).
            </p>
            <ul className="legend" aria-label="범례">
              <li><LineKey color="var(--accent)" /> 반응 점추정</li>
              <li><span className="swatch" style={{ background: 'var(--band-68)' }} /> 68% 구간</li>
              <li><span className="swatch" style={{ background: 'var(--band-90)' }} /> 90% 구간 (부트스트랩 백분위)</li>
              {s.cmp.map((c) => <li key={c}><LineKey color={CMP_VAR[c]} dash={DASH[c]} width={1.5} /> {CMP_LABEL[c]}</li>)}
            </ul>
            <fieldset className="checks">
              <legend>비교 블록 겹쳐 보기 <span className="dim">(반응만, 구간 없음)</span></legend>
              {COMPARISONS.map((c) => (
                <label key={c}>
                  <input
                    type="checkbox"
                    checked={s.cmp.includes(c)}
                    onChange={(e) => update({ cmp: COMPARISONS.filter((x) => (x === c ? e.target.checked : s.cmp.includes(x))) })}
                  />
                  <LineKey color={CMP_VAR[c]} dash={DASH[c]} width={1.5} />
                  <span>{CMP_LABEL[c]}</span>
                  <span className="dim small">{hint[c]}</span>
                </label>
              ))}
            </fieldset>
          </>
        ) : (
          <>
            <p className="note">
              기준 전망은 1개월보다 먼 시점에서 단순 모형(무변화·추세·AR(1))보다 대체로 부정확하다. 충격 시나리오 = 기준 전망 + 반응 점추정이고, 이 보기는 구간을 그리지 않는다.{' '}
              <button type="button" className="link" onClick={() => goto('rmse-h')}>검증·한계 탭에서 근거 보기</button>
            </p>
            <ul className="legend" aria-label="범례">
              <li><LineKey color="var(--obs)" /> 관측 (최근 36개월, 원자료)</li>
              <li><LineKey color="var(--accent-ink)" dash={DASH.baseline} /> 기준 전망 (모형)</li>
              <li><LineKey color="var(--accent)" dash={DASH.scenario} /> 충격 시나리오 (모형)</li>
              <li><span className="swatch" style={{ background: 'var(--forecast-wash)', outline: '1px solid var(--line)' }} /> 모형 구간 {meta.periods[0]} ~ {meta.periods[meta.periods.length - 1]}</li>
            </ul>
          </>
        )}

        <div className={'grid' + (busy ? ' is-busy' : '')} aria-busy={busy}>
          {!cards && <p className="dim">반응을 불러오는 중…</p>}
          {cards?.map((c) => (
            <figure key={c.id} className="card">
              <figcaption>
                <span className="card-title">{c.label}</span>
                <span className="card-unit">{c.unit}</span>
                <span className="card-sum est">{c.summary}</span>
              </figcaption>
              {c.option ? <Chart option={c.option} label={c.aria} /> : <div className="chart chart-empty" />}
            </figure>
          ))}
        </div>
      </section>

      {sim && (
        <section className="panel" aria-labelledby="tbl-h">
          <h2 id="tbl-h">시점별 반응</h2>
          <div className="scroll" tabIndex={0} role="region" aria-labelledby="tbl-h">
            <table className={busy ? 'is-busy' : undefined}>
              <caption>
                충격 {fmtShock(sim.shock_bp)}에 대한 기준 대비 변화: 점추정과 [68% 구간]. <span className="mark">*</span> = 90% 구간이 0을 포함하지 않는 칸
                (지금 {marked}칸 / {GRID.length * TABLE_H.length}칸). 표시가 없으면 그 칸의 반응은 90% 수준에서 0과 구별되지 않는다.
              </caption>
              <thead>
                <tr>
                  <th scope="col">변수 (단위)</th>
                  {TABLE_H.map((h) => (
                    <th scope="col" key={h} className="num">
                      {horizonLabel(h)} <span className="dim small">{sim.periods[h]}</span>
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {GRID.map((id) => {
                  const v = sim.variables[id]
                  const u = responseUnit(meta.variables[id].unit)
                  return (
                    <tr key={id}>
                      <th scope="row">
                        {meta.variables[id].label} <span className="dim">({u})</span>
                      </th>
                      {TABLE_H.map((h) => {
                        const m = excludesZero(v.lo90[h], v.hi90[h])
                        return (
                          <td key={h} className="num">
                            <span className="est">{fmtSigned(v.response[h])}{u}</span>
                            {m && <><span className="mark" aria-hidden="true">*</span><span className="sr-only">(90% 구간이 0을 포함하지 않음)</span></>}
                            <br />
                            <span className="band">{fmtBand(v.lo68[h], v.hi68[h])}</span>
                          </td>
                        )
                      })}
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <section className="panel" aria-labelledby="asm-h">
        <h2 id="asm-h">가정</h2>
        <ol className="assumptions">
          {meta.assumptions.map((a) => <li key={a}>{a}</li>)}
        </ol>
      </section>
    </>
  )
}
