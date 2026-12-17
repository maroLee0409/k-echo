import { useState } from 'react'
import type { Identification, Meta, Validation } from './api'
import { BENCHES, CMP_LABEL, benchCells, benchCounts, fmtNum, horizonLabel, tSig, type BenchChoice } from './lib'

const BENCH_LABEL: Record<BenchChoice, string> = {
  best: '가장 좋은 단순 모형', rw: '무변화 (rw)', rw_drift: '추세 포함 무변화 (rw_drift)', ar1: 'AR(1) (ar1)', var: '축소하지 않은 VAR (var)',
}
const ranges = (r: [string, string][]) => (r.length ? r.map((x) => x.join(' ~ ')).join(', ') : '없음')

export function ValidationTab({ meta, val }: { meta: Meta; val: Validation | null }) {
  const [bench, setBench] = useState<BenchChoice>('best')
  const [exCovid, setExCovid] = useState(false)
  const main = meta.identification
  const label = (id: string) => meta.variables[id]?.label ?? id

  const scores = val ? (exCovid ? val.ex_covid : val.all) : null
  const ks = val?.horizons ?? []
  const rows = scores ? Object.entries(scores).map(([id, sc]) => [id, benchCells(sc, bench)] as const) : []
  const cnt = benchCounts(rows.flatMap(([, cs]) => cs))
  const scope = val ? (exCovid ? `${val.exclude_targets.join(' ~ ')} 대상 제외` : '전체 대상') : ''

  const blocks: [string, Identification, { start: string; end: string }, number, number, boolean][] = [
    ['주 결과', main, meta.sample, meta.n_obs, meta.lag_order, meta.stable],
    [CMP_LABEL.with_crisis, meta.with_crisis.identification, meta.sample, meta.n_obs, meta.lag_order, meta.stable],
    [CMP_LABEL.pre2020, meta.pre2020.identification, meta.pre2020.sample, meta.pre2020.n_obs, meta.pre2020.lag_order, meta.pre2020.stable],
  ]
  const diag: [string, (b: (typeof blocks)[number]) => string][] = [
    ['VAR 표본', (b) => `${b[2].start} ~ ${b[2].end}`],
    ['VAR 관측 수 / 시차', (b) => `${b[3]} / ${b[4]}`],
    ['VAR 안정', (b) => (b[5] ? '안정' : '불안정 (최대 근 ≥ 1)')],
    ['식별 표본', (b) => `${b[1].sample.start} ~ ${b[1].sample.end}`],
    ['식별에서 뺀 구간', (b) => ranges(b[1].instrument_exclude)],
    ['식별 달 수 n', (b) => String(b[1].n)],
    ['도구 ≠ 0인 달', (b) => String(b[1].n_nonzero)],
    ['월간 1단계 R²', (b) => fmtNum(b[1].first_stage.r2, 3)],
    ['월간 1단계 F', (b) => fmtNum(b[1].first_stage.F, 2)],
    ['월간 1단계 robust F', (b) => fmtNum(b[1].first_stage.F_robust, 2)],
    ['κ (기준 달)', (b) => `${b[1].normalization.kappa} (${b[1].normalization.period})`],
    ['부트스트랩', (b) => `블록 ${b[1].bootstrap.block}개월 × ${b[1].bootstrap.reps}회, 시드 ${b[1].bootstrap.seed}`],
  ]

  return (
    <>
      <section className="panel" aria-labelledby="what-h">
        <h2 id="what-h">이 탭이 검증하는 것</h2>
        <p>
          아래 표는 <strong>기준 전망</strong>(충격이 없을 때의 전망, 축소 추정 VAR인 BVAR)의 표본 외 예측력이다. 충격 반응은 축소하지 않은 VAR에서 나오고,
          그 반응이 인과적으로 맞는지는 이 오차로 검증되지 않는다. 반응은 비교 블록(재귀 식별, 위기 구간 포함, 2019년까지 표본)과의 비교로만 뒷받침된다.
          사건 반응의 표본 외 검증은 이슈 탭의 유형별 과거 반응에 있다.
        </p>
        {meta.warnings.length > 0 && (
          <>
            <h3 id="weak-h" tabIndex={-1}>약한 도구변수</h3>
            <p>
              월평균 2년물 금리의 VAR 잔차를 FOMC 서프라이즈에 회귀한 월간 1단계의 robust F가 {fmtNum(main.first_stage.F_robust, 2)}(R² {fmtNum(main.first_stage.r2, 3)})로
              통상 기준 10에 못 미친다. 그래서 충격 크기는 월간 1단계가 아니라 발표 직후 30분 윈도우에서 잰 기울기 κ = {main.normalization.kappa}로 맞췄다.
              반응의 방향은 잡히지만 구간이 넓다. 시나리오 탭 표의 * 표시가 90% 구간이 0을 벗어난 조합이다. 경고 원문은 아래 &lsquo;모형 경고&rsquo;에 있다.
            </p>
          </>
        )}
        {!meta.stable && (
          <>
            <h3 id="unstable-h" tabIndex={-1}>VAR 불안정</h3>
            <p>
              충격 반응을 내는 주 표본 VAR({meta.sample.start} ~ {meta.sample.end}, 시차 {meta.lag_order})의 최대 근이 1 이상이다{val && val.unstable > 0 ? `(표본 외 평가의 비교용 VAR도 ${val.origins.n}개 원점 중 ${val.unstable}개가 불안정)` : ''}. 반응은 12개월까지만
              보여준다. 2019년까지 표본 VAR은 {meta.pre2020.stable ? '안정' : '불안정'}이다.
            </p>
          </>
        )}
      </section>

      {!val ? (
        <p className="dim">검증 결과를 불러오는 중…</p>
      ) : (
        <>
          <section className="panel" aria-labelledby="rmse-h">
            <h2 id="rmse-h" tabIndex={-1}>기준 전망 RMSE 비율 (BVAR ÷ 비교 모형)</h2>
            <div className="controls-row">
              <fieldset className="seg">
                <legend>평가 대상</legend>
                {[false, true].map((ex) => (
                  <label key={String(ex)}>
                    <input type="radio" name="scope" checked={exCovid === ex} onChange={() => setExCovid(ex)} />
                    <span>{ex ? `코로나 구간 제외 (${val.exclude_targets.join('~')})` : '전체'}</span>
                  </label>
                ))}
              </fieldset>
              <label className="select">
                <span>비교 기준</span>
                <select value={bench} onChange={(e) => setBench(e.target.value as BenchChoice)}>
                  {(['best', ...BENCHES, 'var'] as BenchChoice[]).map((b) => <option key={b} value={b}>{BENCH_LABEL[b]}</option>)}
                </select>
              </label>
            </div>
            <div className="scroll" tabIndex={0} role="region" aria-labelledby="rmse-h">
              <table>
                <caption>
                  1보다 크면 BVAR이 진다(<span aria-hidden="true">▲</span> 표시와 굵은 글씨). <span className="mark">*</span> = 개별 기준으로 차이가 유의한 조합(Diebold–Mariano 검정, |t| ≥ 1.96).
                  지금 지는 조합 {cnt.lose}개(그중 * {cnt.loseStar}개), 이기는 조합 {cnt.win}개(그중 * {cnt.winStar}개) / {cnt.total}개 조합. 조합이 많아 차이가 없어도 20개에 1개쯤은 *가 붙는다. {scope}.
                  {bench === 'best' && ' 가장 좋은 단순 모형 = 조합마다 무변화·추세 포함 무변화·AR(1) 중 RMSE가 가장 작은 것(비율이 가장 큰 것). 그 모형의 검정을 쓴다.'}
                </caption>
                <thead>
                  <tr>
                    <th scope="col">변수</th>
                    {ks.map((k) => <th scope="col" key={k} className="num">{horizonLabel(k)} 앞</th>)}
                  </tr>
                </thead>
                <tbody>
                  {rows.map(([id, cs]) => (
                    <tr key={id}>
                      <th scope="row">{label(id)}</th>
                      {cs.map(({ ratio: x, dm }, i) => (
                        <td key={i} className={'num' + (x > 1 ? ' lose' : '')}>
                          {x > 1 && <span aria-hidden="true">▲ </span>}
                          {fmtNum(x, 2)}
                          {tSig(dm) && <span className="mark" aria-hidden="true">*</span>}
                          {x > 1 && <span className="sr-only"> (BVAR이 짐)</span>}
                          {tSig(dm) && <span className="sr-only"> (차이가 유의함)</span>}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="cov-h">
            <h2 id="cov-h">예측구간 포함률</h2>
            <div className="scroll" tabIndex={0} role="region" aria-labelledby="cov-h">
              <table>
                <caption>
                  실현값이 기준 전망(BVAR)의 구간 안에 들어간 비율. 명목값은 68% 구간 68%, 90% 구간 90%이고, 이보다 낮으면 구간이 너무 좁다. {scope}.
                </caption>
                <thead>
                  <tr>
                    <th scope="col" rowSpan={2}>변수</th>
                    <th scope="colgroup" colSpan={ks.length}>68% 구간 (명목 68%)</th>
                    <th scope="colgroup" colSpan={ks.length}>90% 구간 (명목 90%)</th>
                  </tr>
                  <tr>
                    {[...ks, ...ks].map((k, i) => <th scope="col" key={i} className="num">{horizonLabel(k)}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(scores!).map(([id, sc]) => (
                    <tr key={id}>
                      <th scope="row">{label(id)}</th>
                      {[...sc.cover68, ...sc.cover90].map((x, i) => <td key={i} className="num">{fmtNum(x * 100, 0)}%</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section className="panel" aria-labelledby="set-h">
            <h2 id="set-h">평가 설정</h2>
            <dl className="facts">
              <dt>방법</dt><dd>{val.method}</dd>
              <dt>원점</dt><dd>{val.origins.first} ~ {val.origins.last}, {val.origins.n}개</dd>
              <dt>건너뛴 원점</dt><dd>{val.origins.skipped.join(', ') || '없음'}</dd>
              <dt>대상 기간</dt><dd>{val.targets.first} ~ {val.targets.last}</dd>
              <dt>BVAR 설정</dt><dd>시차 {val.bvar.lags}, λ {val.bvar.lambda}, τ {val.bvar.tau}</dd>
              <dt>비교용 VAR 시차 (원점별 AIC 선택)</dt><dd>{Object.entries(val.lag_order).map(([k, n]) => `시차 ${k}: ${n}개 원점`).join(', ')}</dd>
              <dt>비교용 VAR 불안정 원점</dt><dd>{val.unstable}개 / {val.origins.n}개</dd>
              <dt>기준 모형</dt><dd>{Object.entries(val.benchmarks).map(([k, d]) => `${k} = ${d}`).join(' · ')}</dd>
              <dt>단위</dt><dd>{val.units}</dd>
              <dt>보간한 대상</dt><dd>{val.imputed_targets.map((x) => `${label(x[0])} ${x[1]}`).join(', ') || '없음'}</dd>
              <dt>평가 경고</dt><dd>{val.warnings.join(' / ') || '없음'}</dd>
            </dl>
            <h3>한계</h3>
            <ul>{val.limits.map((l) => <li key={l}>{l}</li>)}</ul>
          </section>
        </>
      )}

      <section className="panel" aria-labelledby="id-h">
        <h2 id="id-h">식별 진단</h2>
        <div className="scroll" tabIndex={0} role="region" aria-labelledby="id-h">
          <table>
            <caption>
              방법: {main.method}, 도구 {main.instrument}. 위기 구간 포함은 주 결과와 같은 VAR을 쓰고 식별 표본만 다르다. 정규화: {main.normalization.method}
            </caption>
            <thead>
              <tr>
                <th scope="col">항목</th>
                {blocks.map((b) => <th scope="col" key={b[0]}>{b[0]}</th>)}
              </tr>
            </thead>
            <tbody>
              {diag.map(([name, f]) => (
                <tr key={name}>
                  <th scope="row">{name}</th>
                  {blocks.map((b) => <td key={b[0]} className="num">{f(b)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel" aria-labelledby="warn-h">
        <h2 id="warn-h">모형 경고 (원문)</h2>
        {meta.warnings.length ? (
          <ul className="mono">{meta.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        ) : (
          <p>없음</p>
        )}
        <p className="dim">보간한 관측: {meta.imputed.map((x) => `${label(x[0])} ${x[1]}`).join(', ') || '없음'}</p>
      </section>
    </>
  )
}
