import { useState } from 'react'
import type { ApiError, EventStudies, MonthlyLp, TypeBand } from './api'
import { DailyGrid, DailyTable, GroupRow, type Daily } from './EventStudy'
import { MonthlyLpSection } from './MonthlyLp'
import { TypeChecks } from './TypeChecks'
import { byGroup, countExcl, reviewSummary, safeUrl, sampleText, variantCell } from './lib'

const METHOD: Record<string, string> = {
  size: '크기 회귀: 사건마다 충격의 크기에 시장 변화를 회귀했다. 표의 값은 충격 1단위당 평균 반응이다.',
  dummy: '사건일 평균 차이: 사건일과 비사건일의 평균 변화 차이다(사건 1건당). 모든 영업일을 써서 윈도우가 겹치므로 자기상관에 강건한 표준오차를 쓴다.',
  daily: '일별 회귀: 모든 영업일의 시장 변화를 그날 지수 변화에 회귀했다. 윈도우가 겹치므로 자기상관에 강건한 표준오차를 쓴다.',
}
const RULE: Record<string, string> = {
  next_day: '다음 영업일 윈도우: 한국 장 마감 뒤에 나오는 발표라서 발표일 종가에서 그 뒤 k번째 영업일 종가까지 잰다.',
  same_day: '당일 윈도우: 한국 장중에 나오는 발표라서 전 영업일 종가에서 발표일부터 k번째 영업일 종가까지 잰다.',
}
const asDaily = (r: Record<string, TypeBand>): Record<string, Daily> =>
  Object.fromEntries(Object.entries(r).map(([k, b]) => [k, { ...b, response: b.mean }]))

/** 이슈 탭: 유형별 한국 금융시장의 과거 평균 반응. type = URL의 유형(없으면 첫 번째 쓸 수 있는 유형) */
export function TypeStudies({ data, monthly, error, type, onType }: {
  data: EventStudies | null; monthly?: MonthlyLp | null; error: ApiError | null; type: string | null; onType: (t: string) => void
}) {
  const [sample, setSample] = useState<'main' | 'all'>('main')
  const head = <h2 id="types-h" tabIndex={-1}>유형별 과거 반응</h2>
  if (error || !data) {
    const off = error && (error.status === 404 || error.status === 0 || error.status >= 500)
    return (
      <section className="panel" aria-labelledby="types-h">
        {head}
        {!error ? <p className="dim" role="status">불러오는 중…</p> : (
          <p className="dim" role="status">
            {off ? '아직 준비되지 않았다. API에 유형별 사건 연구(/api/event-studies)가 아직 없다.' : `API가 요청을 거절했다: ${error.detail}`}
          </p>
        )}
      </section>
    )
  }
  const ids = Object.keys(data.types)
  const sel = type && data.types[type] ? type : (ids.find((t) => data.types[t].available) ?? ids[0])
  const t = sel ? data.types[sel] : null
  const res = t?.available ? (sample === 'main' ? t.main : t.all) : undefined
  const bands = res ? asDaily(res) : null
  const outs = Object.keys(data.outcomes).filter((o) => bands?.[o])
  const n = bands ? outs.flatMap((o) => bands[o].n) : []
  // 계열 비교표의 열: 주 결과 + 계열마다. sample = [기간, 사건 수] 두 줄
  const cols = t?.variants ? [
    { id: 'main', label: '주 결과', sample: sampleText(t).split(', '), main: t.main },
    ...t.variants.map((v) => ({ id: v.id, label: v.label, main: v.main, sample: sampleText({ ...t, sample: v.sample, n_events: { main: v.n_events, all: v.n_events } }).split(', ') })),
  ] : []
  const href = t?.source ? safeUrl(t.source.url) : null
  const rv = reviewSummary(t?.review)

  return (
    <section className="panel" aria-labelledby="types-h">
      {head}
      <p className="note">한국의 일별 시장 지표(시장·기업)가 과거 같은 유형의 사건 후에 평균적으로 움직인 폭이다. 전망이 아니다.</p>
      <fieldset className="types">
        <legend className="dim small">유형</legend>
        {ids.map((id) => (
          <label key={id}>
            <input type="radio" name="study-type" value={id} checked={sel === id} onChange={() => onType(id)} />
            <span>{data.types[id].label}{!data.types[id].available && <span className="dim"> · 준비 중</span>}</span>
          </label>
        ))}
      </fieldset>
      {t && !t.available && <p className="lede" role="status">{t.label}: {t.reason ?? '아직 결과가 없다.'}</p>}
      {t?.available && bands && (
        <>
          <div className="panel-head">
            <h3>{t.label}</h3>
            <fieldset className="seg">
              <legend className="sr-only">표본</legend>
              {(['main', 'all'] as const).map((k) => (
                <label key={k}>
                  <input type="radio" name="study-sample" value={k} checked={sample === k} onChange={() => setSample(k)} />
                  <span>{k === 'main' ? '주 결과' : '전체 표본'}</span>
                </label>
              ))}
            </fieldset>
          </div>
          <dl className="facts">
            <dt>충격 1단위</dt><dd>{t.unit}</dd>
            <dt>방법</dt><dd>{METHOD[t.method ?? ''] ?? t.method}</dd>
            <dt>윈도우</dt><dd>{RULE[t.rule ?? ''] ?? t.rule}</dd>
            <dt>표본</dt>
            <dd>
              {t.sample ? `${t.sample.start} ~ ${t.sample.end}` : '—'}{t.n_events ? `, ${t.method === 'daily' ? '날' : '사건'} ${t.n_events[sample]}건` : ''}, 회귀 관측 n = {n.length ? (Math.min(...n) === Math.max(...n) ? n[0] : `${Math.min(...n)}~${Math.max(...n)}`) : '—'}
              {sample === 'main' && t.exclude?.length ? ` (제외 ${t.exclude.map((r) => r.join(' ~ ')).join(', ')})` : ' (제외 없음)'}
            </dd>
          </dl>
          {rv && (
            <details className="small review-sum">
              <summary>{rv}</summary>
              <dl className="facts">
                {([['excluded', '제외(기각)'], ['added', '추가(승인)'], ['unmatched', '반영 못 함(크기 데이터 없음)']] as const).map(([k, name]) => (
                  <div key={k} className="contents"><dt>{name}</dt><dd>{t.review?.[k]?.length ? t.review[k]!.join(', ') : '없음'}</dd></div>
                ))}
              </dl>
            </details>
          )}
          <DailyGrid outcomes={data.outcomes} groups={data.groups} from={t.sample?.start} bands={bands} hs={data.horizons} />
          <DailyTable
            id="types-tbl"
            outcomes={data.outcomes}
            groups={data.groups}
            from={t.sample?.start}
            bands={bands}
            hs={data.horizons}
            caption={<>{t.label}, 충격 1단위당 평균 반응: 점추정과 [68% 구간]. <span className="mark">*</span> = 90% 구간이 0을 포함하지 않는 조합 ({countExcl(Object.values(bands))}개 / {outs.length * data.horizons.length}개 조합).</>}
          />
          {!!t.variants?.length && (
            <>
              <h3>계열을 바꿔 본 결과</h3>
              <p className="small dim">같은 방법, 같은 제외 구간으로 서프라이즈 계열만 바꿔 다시 추정한 {data.horizons[0]}영업일 반응이다. 위 표본 선택과 상관없이 늘 주 결과 표본 기준이다.</p>
              <div className="scroll" tabIndex={0} role="region" aria-labelledby="variants-tbl">
                <table>
                  <caption id="variants-tbl">계열별 {data.horizons[0]}영업일 반응(주 결과 표본 기준). 점추정 (표준오차). <span className="mark">*</span> = 90% 구간이 0을 포함하지 않는 조합.</caption>
                  <thead>
                    <tr>
                      <th scope="col">변수</th>
                      {cols.map((c) => (
                        <th scope="col" key={c.id}>{c.label}<br /><span className="dim small">{c.sample.map((x, i) => <span key={x}>{i > 0 && <br />}{x}</span>)}</span></th>
                      ))}
                    </tr>
                  </thead>
                  {byGroup(data.outcomes, data.groups, Object.keys(data.outcomes).filter((o) => cols.some((c) => c.main?.[o]))).map((g) => (
                    <tbody key={g.key}>
                      {g.label && <GroupRow label={g.label} note={g.note} span={cols.length + 1} />}
                      {g.ids.map((o) => {
                        return (
                          <tr key={o}>
                            <th scope="row" className="wrap">{data.outcomes[o].label}</th>
                            {cols.map((c) => {
                              const x = variantCell(c.main?.[o], 0, data.outcomes[o].unit)
                              return (
                                <td key={c.id} className="num">
                                  {x ? <>{x.text}{x.star && <><span className="mark" aria-hidden="true">*</span><span className="sr-only">(90% 구간이 0을 포함하지 않음)</span></>}</> : '—'}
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
              <ul className="assumptions small">
                {t.variants.filter((v) => v.note).map((v) => <li key={v.id}><strong>{v.label}</strong>: {v.note}</li>)}
              </ul>
            </>
          )}
          <TypeChecks t={t} outcomes={data.outcomes} groups={data.groups} hs={data.horizons} />
          {!!t.limits?.length && (
            <>
              <h3>한계</h3>
              <ul className="assumptions small">{t.limits.map((x) => <li key={x}>{x}</li>)}</ul>
            </>
          )}
          {t.source && (
            <p className="dim small">
              출처: {href ? <a href={href} target="_blank" rel="noopener noreferrer">{t.source.citation}<span className="sr-only"> (새 탭)</span></a> : t.source.citation} · 이용 조건: {t.source.licence}
            </p>
          )}
          {sel && monthly?.types[sel] && <MonthlyLpSection m={monthly} t={monthly.types[sel]} />}
        </>
      )}
    </section>
  )
}
