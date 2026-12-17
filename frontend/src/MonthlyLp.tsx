import type { LpBand, LpType, MonthlyLp } from './api'
import { GroupRow } from './EventStudy'
import { byGroup, fmtDigits, fmtSigned, lpCounts, lpMark, preTMax, responseUnit } from './lib'

const nRange = (n: number[]) => (Math.min(...n) === Math.max(...n) ? String(n[0]) : `${Math.min(...n)}~${Math.max(...n)}`)

/** family = 별 기준(조합 수, crit)을 정하는 표 묶음. 기본은 유형의 주 표, 경제주체 지표는 자기 조합으로 따로 센다 */
function LpTable({ id, label, m, t, main, family = t, showN = false }: { id: string; label: string; m: MonthlyLp; t: LpType; main: Record<string, LpBand>; family?: { cells?: number; crit?: number }; showN?: boolean }) {
  const idx = m.table.map((h) => m.horizons.indexOf(h))
  const cells = family.cells ?? 0
  const crit = family.crit ?? Infinity
  const { two, one } = lpCounts(main, t.target, idx, crit)
  const ids = Object.keys(m.outcomes).filter((o) => main[o])
  const hasPre = ids.some((o) => main[o].pre_t.length > 0)
  return (
    <>
      <div className="scroll" tabIndex={0} role="region" aria-labelledby={id}>
        <table>
          <caption id={id}>
            {label}, 충격 1단위당 반응: 점추정 (표준오차)와 최소 탐지 효과. <span className="mark">*</span> = 유의한 조합(|t| ≥ 1.96), <span className="mark">**</span> = 조합 {cells}개에 대한 다중검정 보정 기준(|t| ≥ {crit.toFixed(2)})도 넘는 조합. 결과변수·시계 조합 {cells}개 가운데 ** {two}개, * {one}개.
          </caption>
          <thead>
            <tr>
              <th scope="col">변수</th>
              {m.table.map((h) => <th scope="col" key={h} className="num">{h === 0 ? '그 달' : `${h}개월`}</th>)}
              {hasPre && <th scope="col" className="num">사전 추세 t</th>}
            </tr>
          </thead>
          {byGroup(m.outcomes, m.groups, ids).map((g) => (
            <tbody key={g.key}>
              {g.label && <GroupRow label={g.label} note={g.note} span={m.table.length + (hasPre ? 2 : 1)} />}
              {g.ids.map((o) => {
                const b = main[o]
                const isT = o === t.target
                const u = responseUnit(m.outcomes[o].unit)
                const pt = preTMax(b.pre_t)
                const ns = idx.map((i) => b.n[i]).filter((x) => x !== undefined)
                return (
                  <tr key={o}>
                    <th scope="row" className="wrap">{m.outcomes[o].label}{m.outcomes[o].note && <><br /><span className="dim small">{m.outcomes[o].note}</span></>}{showN && ns.length > 0 && <><br /><span className="dim small">회귀 관측 n = {nRange(ns)}</span></>}</th>
                    {idx.map((i, k) => {
                      if (b.mean[i] === undefined) return <td key={k} className="num">—</td>
                      const d = fmtDigits(b.mean[i], b.se[i], b.mde[i])
                      const mk = lpMark(b.mean[i], b.se[i], crit, isT)
                      return (
                        <td key={k} className="num">
                          <span className="est">{fmtSigned(b.mean[i], d)}{u} ({b.se[i].toFixed(d)})</span>
                          {mk && <><span className="mark" aria-hidden="true">{mk}</span><span className="sr-only">{mk === '**' ? '(다중검정 보정 기준에서도 유의함)' : '(유의함)'}</span></>}
                          <br />
                          <span className="band">한계 {b.mde[i].toFixed(d)}</span>
                        </td>
                      )
                    })}
                    {hasPre && (
                      <td className="num">
                        {pt === null ? '—' : fmtSigned(pt, 1)}
                        {pt !== null && Math.abs(pt) >= 1.96 && <><span className="mark" aria-hidden="true">!</span><span className="sr-only">(충격 전부터 움직이고 있었다)</span></>}
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          ))}
        </table>
      </div>
      <p className="small dim">
        최소 탐지 효과 = 참 반응이 이 크기일 때 80% 확률로 유의하게 나오는 크기(양측 5%, 표준오차 × {m.mde_factor}). 이보다 작은 반응은 있어도 놓치기 쉽다.
        {hasPre && <> 사전 추세 t = 충격 전 {m.pre.join('·')}개월 변화를 그 달 충격에 회귀한 t값 가운데 절댓값이 가장 큰 것. ! = |t| ≥ 1.96(충격 전부터 움직이고 있었다).</>}
        {' '}이 표의 * 는 일별 표(90% 구간)보다 엄격한 |t| ≥ 1.96 기준이다.
      </p>
    </>
  )
}

/** 월간 반응 (파일럿): 충격이 있은 달부터 12개월 뒤까지 월간 지표의 국소투영 */
export function MonthlyLpSection({ m, t }: { m: MonthlyLp; t: LpType }) {
  const head = <h3>월간 반응 (파일럿)</h3>
  if (!t.available || !t.main || !t.shock) return <>{head}<p className="small dim">{t.reason ?? '아직 결과가 없다.'}</p></>
  const n = Object.values(t.main).flatMap((b) => b.n)
  return (
    <>
      {head}
      <p className="note">충격이 있은 달부터 12개월 뒤까지 월간 지표가 움직인 폭이다(국소투영). 일별 지표에 없는 대출 금리와 물가를 본다. 전망이 아니다. 위 표본 선택(주 결과·전체 표본)과 관계없이 늘 제외 구간 밖 표본의 결과다.</p>
      <dl className="facts">
        <dt>충격 1단위</dt><dd>{t.unit}</dd>
        <dt>충격</dt>
        <dd>{t.shock.label}. {t.shock.start} ~ {t.shock.end}, 충격이 있는 달 {t.shock.nonzero}개. 보통 달의 크기는 1단위의 {t.shock.sd.toFixed(2)}배다.</dd>
        <dt>방법</dt>
        <dd>h개월 뒤 값에서 충격 전달 값을 뺀 변화를 그 달 충격에 회귀했다. 결과변수의 변화와 충격의 지난 {m.lags}개월 값, 월 더미를 통제하고 이분산에 강건한 표준오차를 쓴다.</dd>
        <dt>표본</dt>
        <dd>회귀 관측 n = {n.length ? nRange(n) : '—'}{t.exclude?.length ? ` (제외 ${t.exclude.map((r) => r.join(' ~ ')).join(', ')})` : ' (제외 없음)'}</dd>
      </dl>
      <LpTable id="lp-tbl" label={t.label} m={m} t={t} main={t.main} />
      {t.agents && (
        <>
          <h4>경제주체별 대표 지표의 반응</h4>
          <p className="small dim">{t.agents.note}</p>
          <LpTable id="lp-tbl-agents" label="경제주체별 대표 지표" m={m} t={t} main={t.agents.main} family={t.agents} showN />
        </>
      )}
      {t.variants?.map((v) => (
        <div key={v.id}>
          <h4>{v.label}</h4>
          <p className="small dim">{v.note}</p>
          <p className="small dim">
            {v.shock.series !== t.shock!.series && `충격: ${v.shock.start} ~ ${v.shock.end}, 충격이 있는 달 ${v.shock.nonzero}개. `}
            회귀 관측 n = {nRange(Object.values(v.main).flatMap((b) => b.n))}.
          </p>
          <LpTable id={`lp-tbl-${v.id}`} label={v.label} m={m} t={t} main={v.main} />
        </div>
      ))}
      {!!t.limits?.length && (
        <>
          <h4>월간 반응의 한계</h4>
          <ul className="assumptions small">{t.limits.map((x) => <li key={x}>{x}</li>)}</ul>
        </>
      )}
    </>
  )
}
