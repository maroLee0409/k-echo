import { useEffect, useRef, useState } from 'react'
import { asError, fetchIndicators, type ApiError, type Indicators } from './api'
import { UVICORN, apiLine, indicatorRow, sparkPoints } from './lib'

const FREQ = { D: '일', M: '월', Q: '분기' }

/** 지표 탭: 가계·기업·정부·국민의 대표 지표를 한 표로. 사건이 아니라 지표의 현재 값이다 */
export function IndicatorsTab({ version }: { version: string | null }) {
  const [data, setData] = useState<Indicators | null>(null)
  const [err, setErr] = useState<ApiError | null>(null)
  const [retry, setRetry] = useState(0)
  const top = useRef<HTMLHeadingElement>(null) // 다시 시도 뒤 초점
  const retried = useRef(false)

  useEffect(() => {
    setData(null)
    setErr(null)
    const ctl = new AbortController()
    fetchIndicators(version, ctl.signal).then(setData, (e) => { if ((e as Error).name !== 'AbortError') setErr(asError(e)) })
    return () => ctl.abort()
  }, [version, retry])
  useEffect(() => { if (data && retried.current) { retried.current = false; top.current?.focus() } }, [data])

  if (!data) {
    const off = err?.status === 0 // 연결 실패만. 서버가 답한 오류(404 = 산출물 없음·옛 형식 등)는 서버 문구만
    return (
      <section className="panel" aria-labelledby="ind-h">
        <h2 id="ind-h" ref={top} tabIndex={-1}>지표</h2>
        {!err ? <p className="dim" role="status">지표를 불러오는 중…</p> : (
          <div role="alert">
            <p>{off ? <><strong>지표 API에 연결할 수 없다.</strong> {apiLine(err)}</> : <><strong>서버가 지표를 주지 않았다.</strong> {apiLine(err)}</>}</p>
            {off && <p>API 서버 실행: <code>{UVICORN}</code></p>}
            <button type="button" className="btn" onClick={() => { setErr(null); setRetry((n) => n + 1); retried.current = true; top.current?.focus() }}>다시 시도</button>
          </div>
        )}
      </section>
    )
  }

  return (
    <section className="panel" aria-labelledby="ind-h">
      <h2 id="ind-h" ref={top} tabIndex={-1}>지표</h2>
      <p className="note">
        {/* ponytail: 계절조정하지 않는 지표 이름을 글로 적었다. 지표 목록이 바뀌면 고칠 것 */}
        사건은 시장에 먼저 닿고(일별), 가계·기업·정부·국민의 지표에는 달이나 분기 단위로 늦게 나타난다. 이 표는 그 지표들의 지금 값이며 전망이 아니다.
        '처음 수집한 날'은 이 서비스가 그 지표를 처음 수집한 날이다. 그 뒤로는 값이 개정돼도 처음 수집한 값을 지우지 않고 저장한다.
        수출액, 고용률, 실업률, 소비자물가는 계절조정하지 않은 값이라 직전 대비에 계절 변동이 섞여 있다. 1년 전 대비를 함께 본다.
      </p>
      {Object.entries(data.groups).map(([key, g]) => {
        const items = data.indicators.filter((x) => x.group === key)
        if (!items.length) return null
        const seen = items.filter((x) => x.first_seen)
        return (
          <section key={key} aria-labelledby={`ind-${key}`}>
            <h3 id={`ind-${key}`}>{g.label}</h3>
            <p className="dim small">{g.note}</p>
            <div className="scroll" tabIndex={0} role="region" aria-labelledby={`ind-${key}`}>
              <table>
                <caption className="sr-only">{g.label} 대표 지표: 최근 값과 직전·1년 전 대비 변화</caption>
                <thead>
                  <tr>
                    <th scope="col">지표</th>
                    <th scope="col" className="num">최근 값 (기준 시점)</th>
                    <th scope="col" className="num">직전 대비</th>
                    <th scope="col" className="num">1년 전 대비</th>
                    <th scope="col">흐름</th>
                    <th scope="col" className="num">데이터 시작</th>
                    <th scope="col">주기</th>
                    <th scope="col">공표</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((x) => {
                    const r = indicatorRow(x)
                    return (
                      <tr key={x.id}>
                        <th scope="row" className="wrap">{x.label}</th>
                        {r ? (
                          <>
                            <td className="num">{r.value}<br /><span className="band">{r.period}</span></td>
                            <td className="num">{r.prev ?? '—'}</td>
                            <td className="num">{r.yoy ?? '—'}</td>
                            <td>
                              <svg className="spark" viewBox="0 0 96 24" aria-hidden="true">
                                <polyline points={sparkPoints(x.recent.map((o) => o[1]), 96, 24)} />
                              </svg>
                            </td>
                          </>
                        ) : <td colSpan={4} className="dim">아직 수집 전</td>}
                        <td className="num">{x.start ?? '—'}</td>
                        <td>{FREQ[x.freq]}</td>
                        <td>{x.release ?? '—'}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            {seen.length > 0 && <p className="dim small">처음 수집한 날: {seen.map((x) => `${x.label} ${x.first_seen}`).join(' · ')}</p>}
          </section>
        )
      })}
    </section>
  )
}
