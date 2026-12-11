import type { ReactNode } from 'react'
import type { Groups, Outcome, TypeStudy } from './api'
import { GroupRow } from './EventStudy'
import { byGroup, fmtDigits, fmtNum, fmtSigned, oosCounts, oosStar, oosSummary, responseUnit, span, stabCounts, stabSig } from './lib'

const Star = ({ why }: { why: string }) => <><span className="mark" aria-hidden="true">*</span><span className="sr-only">({why})</span></>
const pct = (x: number | null) => (x === null ? '—' : `${fmtNum(x * 100, 0)}%`)

/** 결과 × 지평 표. cell이 null이면 '—'. 행은 경제 주체 묶음별 */
function CheckTable({ id, caption, outcomes, groups, ids, hs, cell }: {
  id: string; caption: ReactNode; outcomes: Record<string, Outcome>; groups?: Groups; ids: string[]; hs: number[]; cell: (o: string, i: number) => ReactNode
}) {
  return (
    <div className="scroll" tabIndex={0} role="region" aria-labelledby={id}>
      <table>
        <caption id={id}>{caption}</caption>
        <thead>
          <tr>
            <th scope="col">변수</th>
            {hs.map((h) => <th scope="col" key={h} className="num">{h}영업일</th>)}
          </tr>
        </thead>
        {byGroup(outcomes, groups, ids).map((g) => (
          <tbody key={g.key}>
            {g.label && <GroupRow label={g.label} note={g.note} span={hs.length + 1} />}
            {g.ids.map((o) => (
              <tr key={o}>
                <th scope="row" className="wrap">{outcomes[o].label}</th>
                {hs.map((h, i) => <td key={h} className="num">{cell(o, i)}</td>)}
              </tr>
            ))}
          </tbody>
        ))}
      </table>
    </div>
  )
}

/** 유형별 과거 반응의 표본 밖 검증과 기간별 안정성(주 표본 결과). 자료에 없으면 그리지 않는다 */
export function TypeChecks({ t, outcomes, groups, hs }: { t: TypeStudy; outcomes: Record<string, Outcome>; groups?: Groups; hs: number[] }) {
  const { oos, stability: st } = t
  const oosIds = oos ? Object.keys(outcomes).filter((o) => oos.cells[o]) : []
  const stIds = st ? Object.keys(outcomes).filter((o) => st.cells[o]) : []
  const oc = oos && oosCounts(oos.cells)
  const sm = oos && oosSummary(oos.cells)
  const sc = st && stabCounts(st.cells)
  const nb = st && span(Object.values(st.cells).map((c) => c.n_before[0] ?? null))
  const na = st && span(Object.values(st.cells).map((c) => c.n_after[0] ?? null))
  return (
    <>
      {oos && oc && sm && (
        <>
          <h3>표본 밖 검증</h3>
          <p className="small dim">
            사건마다 그 전에 끝난 사건들만으로 반응을 다시 추정해 그 사건의 변화를 예측하고, &lsquo;변화 없음&rsquo;이라는 예측과 오차를 비교했다. 적어도 첫 {oos.min_train}개 사건은 추정에만 쓴다.
            {oos.note && ` ${oos.note}`} 위 표본 선택과 상관없이 늘 주 결과 표본 기준이다.
          </p>
          <CheckTable
            id="oos-tbl" outcomes={outcomes} groups={groups} ids={oosIds} hs={hs}
            caption={<>무변화 예측 대비 RMSE 비율. 1보다 작으면 이 유형의 평균 반응으로 예측한 쪽이 낫다. <span className="mark">*</span> = 1보다 작은 칸 가운데, 그 칸만 볼 때 개선이 0과 구별되는 칸(Clark–West 검정, 단측 5%). 1보다 작은 칸 {oc.better}칸, 그중 * {oc.star}칸 / {oc.total}칸. 칸이 많아 개선이 없어도 20칸에 1칸쯤까지는 *가 붙을 수 있다. 10·20영업일 칸은 이웃 사건의 창이 겹치는 사건이 있어 *가 실제보다 쉽게 붙을 수 있다.</>}
            cell={(o, i) => {
              const r = oos.cells[o].ratio[i]
              return r == null ? '—' : <>{fmtNum(r, 3)}{oosStar(r, oos.cells[o].cw[i]) && <Star why="개선이 0과 구별됨" />}</>
            }}
          />
          <p className="small dim">평가한 사건 수: {span(Object.values(oos.cells).flatMap((c) => c.n)) ?? '—'}건(칸마다 다르다). 부호를 맞힌 비율 중앙값 {pct(sm.sign)}(무작위로 맞히면 50%), 68% 예측 구간 적중률 평균 {pct(sm.cover68)}, 90% 구간 {pct(sm.cover90)}(명목값 68%·90%보다 높으면 구간이 필요보다 넓다).</p>
        </>
      )}
      {st && sc && (
        <>
          <h3>기간별 안정성</h3>
          <p className="small dim">{st.cut} 전과 그 뒤의 사건으로 반응을 따로 추정해 차이를 봤다. 위 표본 선택과 상관없이 늘 주 결과 표본 기준이다.</p>
          <CheckTable
            id="stab-tbl" outcomes={outcomes} groups={groups} ids={stIds} hs={hs}
            caption={<>{st.cut}부터의 반응 − 그 전의 반응(충격 1단위당), 괄호는 표준오차. <span className="mark">*</span> = 차이가 0과 구별되는 칸(|t| ≥ 1.96). * {sc.star}칸 / {sc.total}칸. 칸이 많아 차이가 없어도 20칸에 1칸쯤은 *가 붙는다.</>}
            cell={(o, i) => {
              const { diff, se } = st.cells[o]
              const [d, s] = [diff[i], se[i]]
              if (d == null || s == null) return '—'
              const g = fmtDigits(d, s)
              return <>{fmtSigned(d, g)}{responseUnit(outcomes[o].unit)} ({s.toFixed(g)}){stabSig(d, s) && <Star why="앞뒤 기간 반응의 차이가 0과 구별됨" />}</>
            }}
          />
          {(nb || na) && <p className="small dim">{hs[0]}영업일 기준 사건 수: 앞 기간 {nb ?? '—'}건, 뒤 기간 {na ?? '—'}건.</p>}
        </>
      )}
    </>
  )
}
