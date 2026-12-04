import { useEffect, useMemo, useState } from 'react'
import { ApiError, fetchSeries, type Series, type SeriesInfo } from './api'
import { Chart, palette, type Option } from './Chart'
import { apiLine, fmtLevel, seriesSummary, tileStart } from './lib'

const SOURCE: Record<string, string> = { fred: 'FRED(세인트루이스 연준)', ecos: 'ECOS(한국은행 경제통계시스템)', frbsf: '샌프란시스코 연준(FRBSF)' }

/** 상단 지표 타일 하나의 기준 시점과 최근 관측 그래프(일별 약 90일, 월간 36개월) */
export function TileDetail({ id, info, version, onClose }: { id: string; info: SeriesInfo; version: string | null; onClose: () => void }) {
  const [data, setData] = useState<Series | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const last = info.last_period
  useEffect(() => {
    setData(null)
    setErr(null)
    if (!last) return
    let on = true
    fetchSeries(id, tileStart(last), version).then((s) => on && setData(s), (e) => on && setErr(e instanceof ApiError ? apiLine(e) : String(e)))
    return () => { on = false }
  }, [id, last, version])

  const P = useMemo(palette, [])
  const obs = data?.id === id ? data.observations : []
  const option = useMemo<Option>(() => ({
    textStyle: { fontFamily: P.font, color: P.ink3 },
    grid: { left: 4, right: 12, top: 10, bottom: 4, outerBoundsMode: 'same', outerBoundsContain: 'axisLabel' },
    tooltip: {
      trigger: 'axis', backgroundColor: P.surface2, borderColor: P.line, textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
      valueFormatter: (v: unknown) => fmtLevel(Number(v), info.unit),
    },
    xAxis: { type: 'category', boundaryGap: false, data: obs.map((o) => o.period), axisLine: { lineStyle: { color: P.axis } }, axisTick: { show: false }, axisLabel: { color: P.ink3, fontSize: 11 } },
    yAxis: { type: 'value', scale: true, splitLine: { lineStyle: { color: P.grid } }, axisLabel: { color: P.ink3, fontSize: 11 } },
    series: [{ type: 'line', data: obs.map((o) => o.value), symbol: 'none', lineStyle: { width: 2, color: P.accent } }],
  }), [obs, P, info.unit])

  const f = (v: number | null | undefined) => (v == null ? '—' : fmtLevel(v, info.unit))
  return (
    <section id="tile-detail" className="panel tile-detail" aria-labelledby="tile-h">
      <div className="panel-head">
        <h2 id="tile-h">{info.label}</h2>
        <button type="button" className="btn" onClick={onClose}>닫기</button>
      </div>
      <dl className="facts">
        <dt>시장 관측일</dt><dd>{last ?? '—'}</dd>
        <dt>직전 관측</dt><dd>{info.prev_period ? `${info.prev_period} · ${f(info.prev_value)}` : '—'}</dd>
        <dt>수집 기준</dt><dd>{info.vintage ?? '—'}</dd>
        {info.source && <><dt>출처</dt><dd>{SOURCE[info.source] ?? info.source}</dd></>}
      </dl>
      <p className="dim small">{id.endsWith('_d') ? '공개가 하루 이상 늦을 수 있는 일별 계열이다.' : '월간 계열이다(일별 값이 없어 월간으로 대신한다).'} 나중에 고쳐질 수 있다.</p>
      {err ? <p className="dim" role="status">그래프를 불러오지 못했다: {err}</p> : !last || (data && !obs.length) ? <p className="dim" role="status">관측 없음</p> : !data ? <p className="dim" role="status">그래프를 불러오는 중…</p> : (
        <Chart option={option} label={seriesSummary(info.label, obs, info.unit)} />
      )}
    </section>
  )
}
