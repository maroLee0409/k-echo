import { useEffect, useMemo, useRef } from 'react'
import * as echarts from 'echarts'
import { feature } from 'topojson-client'
import world from 'world-atlas/countries-110m.json'
import type { Events } from './api'
import { Chart, palette, type Option } from './Chart'
import { DEFAULT_VIEW, byCount, countryName, readView, roundView, sameView, shapeOf, stepZoom, ZOOM_MAX, ZOOM_MIN, type MapView, type Marker, type Pick } from './lib'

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
const clip = (t: string) => (t.length > 60 ? t.slice(0, 59) + '…' : t)

/**
 * 등장방형(ECharts 기본, 세로 0.75배) 2D 지도. 기본 보기 = 북미 서해안 ~ 일본(경도 −128 ~ 150), 위도 10 ~ 66을 상자 안에 다 넣고
 * 남는 높이는 지도가 그대로 채운다. view = 확대·이동한 보기(휠·끌기는 캔버스 어디서나). 표식은 위·경도에 붙어 따라가고 옆 간격(px)은 그대로다.
 */
export function mapOption(ms: Marker[], L: Labels, pick: Pick | null, P: MapPalette, view: MapView = DEFAULT_VIEW): Option {
  const hit = !!pick && ms.some((m) => m.country === pick) // 고른 국가가 표식에 없으면 흐리지 않는다
  return {
    textStyle: { fontFamily: P.font },
    tooltip: {
      trigger: 'item', transitionDuration: 0, backgroundColor: P.surface2, borderColor: P.line,
      textStyle: { color: P.ink, fontSize: 12, fontFamily: P.font },
      extraCssText: 'white-space: normal; max-width: 260px;', // 좁은 차트에서도 말풍선이 잘리지 않게 줄바꿈
      formatter: (p: unknown) => {
        const m = ms[(p as { dataIndex: number }).dataIndex]
        return `<div class="tt-head">${esc(countryName(m.country))} · 최근 24시간 ${m.count}건</div>` +
          `<div class="tt-row"><span>가장 중요한 이슈(규칙 기반)</span></div><div style="overflow-wrap:anywhere"><b>${esc(clip(m.top.title))}</b></div>` +
          m.cats.map(([c, n]) => row(L.category[c] ?? c, `${n}건`)).join('')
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
        const on = !hit || m.country === pick
        return {
          value: [m.lon, m.lat, m.count],
          symbol: 'path://' + shapeOf(m.category).d,
          symbolSize: m.size,
          itemStyle: { color: P.cat(m.category), opacity: on ? 1 : 0.4, borderColor: hit && on ? P.ink : P.bg, borderWidth: hit && on ? 2 : 1 },
          label: { opacity: on ? 1 : 0.5 },
        }
      }),
    }],
  }
}

/** 화면 낭독기용 요약: 국가별 건수와 가장 중요한 이슈의 범주 */
export function mapSummary(ms: Marker[], L: Labels): string {
  if (!ms.length) return '이슈 지도: 최근 24시간 안에 지금 조건에 맞는 표식이 없다.'
  const parts = byCount(ms).map((m) => `${countryName(m.country)} ${m.count}건(규칙 기반 중요도가 가장 높은 이슈의 범주 ${L.category[m.category] ?? m.category})`)
  return `이슈 지도, 최근 24시간 국가별 표식(중앙은행은 소재국, 연방관보는 제목의 상대국(하나일 때만, 아니면 미국), 뉴스는 제목이 언급한 국가). ${parts.join('; ')}. 표식을 누르면 그 국가의 이슈 목록이 열린다.`
}

const SETTLE_MS = 400 // 휠·끌기가 끝난 뒤 주소를 바꾸기까지

/**
 * 보기(view)의 출처는 주소(App 상태) 하나다. 차트는 휠·끌기 중에 스스로 그리므로 live에 그 값을 따로 들고 있다가, 조작이 끝나면 한 번 view로 올린다.
 * 올린 값이 되돌아와도(live와 같으면) 다시 그리지 않는다. 뒤로 가기·공유 링크로 view가 live와 달라지면 그 보기로 다시 그린다.
 */
export function IssueMap({ ms, labels, pick, onPick, view, onView }: {
  ms: Marker[]; labels: Labels; pick: Pick | null; onPick: (m: Marker) => void; view: MapView; onView: (v: MapView) => void
}) {
  const P = useMemo(mapPalette, [])
  const live = useRef(view)
  const seen = useRef(view)
  const gen = useRef(0) // 차트를 다시 그려야 하는 바깥 변화(버튼·주소) 횟수
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const up = useRef(onView)
  useEffect(() => { up.current = onView })
  if (seen.current !== view) {
    seen.current = view
    if (!sameView(view, live.current) && !timer.current) { live.current = view; gen.current++ }
  }
  useEffect(() => () => { if (timer.current) { clearTimeout(timer.current); up.current(roundView(live.current)) } }, []) // 접거나 탭을 옮겨도 대기 중인 보기는 주소에 올린다
  const option = useMemo(() => mapOption(ms, labels, pick, P, live.current), [ms, labels, pick, P, gen.current])
  const settle = (v: MapView) => { clearTimeout(timer.current); timer.current = undefined; live.current = roundView(v); up.current(live.current) }
  const go = (v: MapView) => { live.current = v; gen.current++; settle(v) }
  return (
    <>
      <div className="map-wrap">
        <Chart
          option={option} label={mapSummary(ms, labels)} onClick={(i) => onPick(ms[i])}
          onRoam={(c) => {
            live.current = readView((c.getOption().geo as { zoom?: number; center?: number[] }[] | undefined)?.[0])
            clearTimeout(timer.current)
            timer.current = setTimeout(() => settle(live.current), SETTLE_MS)
          }}
        />
        <div className="map-zoom" role="group" aria-label="지도 보기">
          <button type="button" className="btn" aria-label="확대" onClick={() => go({ ...live.current, zoom: stepZoom(live.current.zoom, 1) })}>+</button>
          <button type="button" className="btn" aria-label="축소" onClick={() => go({ ...live.current, zoom: stepZoom(live.current.zoom, -1) })}>−</button>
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
