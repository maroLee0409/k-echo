import { useMemo, useState } from 'react'
import * as echarts from 'echarts'
import { feature } from 'topojson-client'
import world from 'world-atlas/countries-110m.json'
import type { Events } from './api'
import { Chart, palette, type Option } from './Chart'
import { DEFAULT_VIEW, countryName, readView, shapeOf, sourceName, stepZoom, ZOOM_MAX, ZOOM_MIN, type MapView, type Marker, type Pick } from './lib'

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
export const isPicked = (m: Marker, pick: Pick | null) => !pick || (m.category === pick.category && m.country === pick.country)

/**
 * 등장방형(ECharts 기본, 세로 0.75배) 2D 지도. 기본 보기 = 북미 서해안 ~ 일본(경도 −128 ~ 150), 위도 10 ~ 66을 상자 안에 다 넣고
 * 남는 높이는 지도가 그대로 채운다. view = 확대·이동한 보기(휠·끌기는 캔버스 어디서나). 표식은 위·경도에 붙어 따라가고 옆 간격(px)은 그대로다.
 */
export function mapOption(ms: Marker[], L: Labels, pick: Pick | null, P: MapPalette, view: MapView = DEFAULT_VIEW): Option {
  return {
    textStyle: { fontFamily: P.font },
    tooltip: {
      trigger: 'item', transitionDuration: 0, backgroundColor: P.surface2, borderColor: P.line,
      textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
      formatter: (p: unknown) => {
        const m = ms[(p as { dataIndex: number }).dataIndex]
        return `<div class="tt-head">${esc(countryName(m.country))} · ${esc(L.category[m.category] ?? m.category)}</div>` +
          m.sources.map(([s, n]) => row(sourceName(L.source, s), `${n}건`)).join('')
      },
    },
    geo: {
      map: 'world', roam: true, roamTrigger: 'global', scaleLimit: { min: ZOOM_MIN, max: ZOOM_MAX }, zoom: view.zoom, ...(view.center ? { center: view.center } : {}),
      silent: true, left: 0, right: 0, top: 0, bottom: 0, preserveAspect: 'contain',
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

/** 화면 낭독기용 요약: 범주별 건수와 국가 */
export function mapSummary(ms: Marker[], L: Labels): string {
  if (!ms.length) return '이슈 지도: 지금 조건에 맞는 표식이 없다.'
  const by = new Map<string, [string, number][]>()
  for (const m of ms) by.set(m.category, [...(by.get(m.category) ?? []), [m.country, m.count]])
  const rank = (c: string) => { const i = Object.keys(L.category).indexOf(c); return i < 0 ? Infinity : i }
  const parts = [...by].sort((a, b) => rank(a[0]) - rank(b[0])).map(([c, xs]) =>
    `${L.category[c] ?? c} ${xs.reduce((a, [, n]) => a + n, 0)}건(${xs.map(([k, n]) => `${countryName(k)} ${n}`).join(', ')})`)
  return `이슈 지도, 관련 국가별 표식. ${parts.join('; ')}. 표식을 누르면 목록이 그 국가와 범주로 좁혀진다.`
}

// ponytail: 보기는 모듈 변수(탭을 오가거나 목록을 다시 불러 지도가 새로 그려져도 유지, 페이지를 새로 열면 기본). 지도가 둘이 되면 컴포넌트 상태로
let saved: MapView = DEFAULT_VIEW

export function IssueMap({ ms, labels, pick, onPick }: { ms: Marker[]; labels: Labels; pick: Pick | null; onPick: (m: Marker) => void }) {
  const P = useMemo(mapPalette, [])
  const [view, setView] = useState(saved) // 버튼으로 바꿀 때만 다시 그린다. 휠·끌기는 차트가 그리고 saved에만 적는다
  // 값은 늘 saved(휠·끌기 뒤 최신). view는 버튼을 누른 뒤 다시 만들라는 신호. 자료·필터가 바뀌어도 saved로 만들어 보기가 그대로다
  const option = useMemo(() => mapOption(ms, labels, pick, P, saved), [ms, labels, pick, P, view])
  const go = (v: MapView) => { saved = v; setView(v) }
  return (
    <>
      <div className="map-wrap">
        <Chart
          option={option} label={mapSummary(ms, labels)} onClick={(i) => onPick(ms[i])}
          onRoam={(c) => { saved = readView((c.getOption().geo as { zoom?: number; center?: number[] }[] | undefined)?.[0]) }}
        />
        <div className="map-zoom" role="group" aria-label="지도 보기">
          <button type="button" className="btn" aria-label="확대" onClick={() => go({ ...saved, zoom: stepZoom(saved.zoom, 1) })}>+</button>
          <button type="button" className="btn" aria-label="축소" onClick={() => go({ ...saved, zoom: stepZoom(saved.zoom, -1) })}>−</button>
          <button type="button" className="btn" aria-label="처음 보기로" onClick={() => go({ ...DEFAULT_VIEW })}>⟲</button>
        </div>
      </div>
      <p className="dim small map-hint">휠로 확대·축소, 끌어서 이동</p>
    </>
  )
}

/** 범주 표식 견본(칩·목록). 지도와 같은 경로와 색 */
export function Glyph({ cat, size = 12 }: { cat: string; size?: number }) {
  return (
    <svg className="glyph" width={size} height={size} viewBox="0 0 100 100" aria-hidden="true">
      <path d={shapeOf(cat).d} style={{ fill: `var(--cat-${cat}, var(--cat-other))` }} />
    </svg>
  )
}
