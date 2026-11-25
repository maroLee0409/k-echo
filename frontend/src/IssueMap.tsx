import { useMemo } from 'react'
import * as echarts from 'echarts'
import { feature } from 'topojson-client'
import world from 'world-atlas/countries-110m.json'
import type { Events } from './api'
import { Chart, palette, type Option } from './Chart'
import { shapeOf, type Marker, type Pick } from './lib'

// 국가 경계는 번들에 들어 있다(런타임에 받지 않는다). 남극(010)은 기본 보기 밖이라 뺀다
const countries = feature(world, world.objects.countries)
countries.features = countries.features.filter((f) => f.id !== '010')
// 날짜변경선을 넘는 고리(러시아 추코트카, 피지)는 경도를 이어 붙인다. 평면 지도에 가로 띠가 생기지 않게(둘 다 기본 보기 밖)
const unwrap = (r: number[][]) => (r.some((p, i) => i > 0 && Math.abs(p[0] - r[i - 1][0]) > 180) ? r.map(([x, y]) => [x < 0 ? x + 360 : x, y]) : r)
for (const { geometry: g } of countries.features) {
  if (g.type === 'Polygon') g.coordinates = g.coordinates.map(unwrap)
  else if (g.type === 'MultiPolygon') g.coordinates = g.coordinates.map((p) => p.map(unwrap))
}
echarts.registerMap('world', countries as Parameters<typeof echarts.registerMap>[1])

type Labels = Events['labels']
const KOREA = 'South Korea' // Natural Earth 이름

/** styles.css의 지도·범주 색(캔버스는 CSS 변수를 못 읽어서 값을 꺼낸다) */
function mapPalette() {
  const st = getComputedStyle(document.documentElement)
  const g = (n: string) => st.getPropertyValue(n).trim()
  return { ...palette(), bg: g('--bg'), land: g('--map-land'), border: g('--map-border'), kr: g('--map-kr'), cat: (id: string) => g(`--cat-${id}`) || g('--cat-other') }
}
export type MapPalette = ReturnType<typeof mapPalette>

const esc = (x: string) => x.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`)
const row = (k: string, v: string) => `<div class="tt-row"><span>${esc(k)}</span><b>${v}</b></div>`
export const isPicked = (m: Marker, pick: Pick | null) => !pick || (m.category === pick.category && m.sources.some(([s]) => pick.sources.includes(s)))

/**
 * 등장방형(ECharts 기본, 세로 0.75배) 2D 지도. 기본 보기 = 북미 서해안 ~ 일본(경도 −128 ~ 150), 위도 10 ~ 66을 상자 안에 다 넣고
 * 남는 높이는 지도가 그대로 채운다. 확대·이동은 끈다(페이지 스크롤을 가로채지 않게).
 */
export function mapOption(ms: Marker[], L: Labels, pick: Pick | null, P: MapPalette): Option {
  return {
    textStyle: { fontFamily: P.font },
    tooltip: {
      trigger: 'item', transitionDuration: 0, backgroundColor: P.surface2, borderColor: P.line,
      textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
      formatter: (p: unknown) => {
        const m = ms[(p as { dataIndex: number }).dataIndex]
        return `<div class="tt-head">${esc(L.category[m.category] ?? m.category)}</div>` +
          m.sources.map(([s, n]) => row(L.source[s] ?? s, `${n}건`)).join('')
      },
    },
    geo: {
      map: 'world', roam: false, silent: true, left: 0, right: 0, top: 0, bottom: 0, preserveAspect: 'contain',
      boundingCoords: [[-128, 66], [150, 10]],
      itemStyle: { areaColor: P.land, borderColor: P.border, borderWidth: 0.6 },
      regions: [{ name: KOREA, itemStyle: { areaColor: P.kr, borderColor: P.accentInk, borderWidth: 1 } }],
    },
    series: [{
      type: 'scatter', coordinateSystem: 'geo', symbolKeepAspect: true, cursor: 'pointer',
      label: { show: true, position: 'inside', color: P.bg, fontSize: 11, fontWeight: 600, formatter: (p: { dataIndex: number }) => String(ms[p.dataIndex].count) },
      emphasis: { scale: false, itemStyle: { borderColor: P.ink, borderWidth: 2 } },
      data: ms.map((m) => {
        const on = isPicked(m, pick)
        return {
          value: [m.lon, m.lat, m.count],
          symbol: 'path://' + shapeOf(m.category).d,
          symbolSize: m.size,
          symbolOffset: m.offset,
          itemStyle: { color: P.cat(m.category), opacity: on ? 1 : 0.4, borderColor: pick && on ? P.ink : P.bg, borderWidth: pick && on ? 2 : 1 },
          label: { opacity: on ? 1 : 0.5 },
        }
      }),
    }],
  }
}

/** 화면 낭독기용 요약: 범주별 건수와 출처 */
export function mapSummary(ms: Marker[], L: Labels): string {
  if (!ms.length) return '이슈 지도: 지금 조건에 맞는 표식이 없다.'
  const by = new Map<string, Map<string, number>>()
  for (const m of ms) {
    const src = by.get(m.category) ?? by.set(m.category, new Map()).get(m.category)!
    for (const [s, n] of m.sources) src.set(s, (src.get(s) ?? 0) + n)
  }
  const rank = (c: string) => { const i = Object.keys(L.category).indexOf(c); return i < 0 ? Infinity : i }
  const parts = [...by].sort((a, b) => rank(a[0]) - rank(b[0])).map(([c, src]) => {
    const n = [...src.values()].reduce((a, b) => a + b, 0)
    return `${L.category[c] ?? c} ${n}건(${[...src].map(([s, k]) => `${L.source[s] ?? s} ${k}`).join(', ')})`
  })
  return `이슈 지도, 출처 위치별 표식. ${parts.join('; ')}. 표식을 누르면 목록이 그 출처와 범주로 좁혀진다.`
}

export function IssueMap({ ms, labels, pick, onPick }: { ms: Marker[]; labels: Labels; pick: Pick | null; onPick: (m: Marker) => void }) {
  const P = useMemo(mapPalette, [])
  const option = useMemo(() => mapOption(ms, labels, pick, P), [ms, labels, pick, P])
  return <Chart option={option} label={mapSummary(ms, labels)} onClick={(i) => onPick(ms[i])} />
}

/** 범주 표식 견본(칩·목록). 지도와 같은 경로와 색 */
export function Glyph({ cat, size = 12 }: { cat: string; size?: number }) {
  return (
    <svg className="glyph" width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
      <path d={shapeOf(cat).d} style={{ fill: `var(--cat-${cat}, var(--cat-other))` }} />
    </svg>
  )
}
