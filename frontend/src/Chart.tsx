import { useEffect, useRef } from 'react'
// ponytail: echarts 전체 import(번들 약 1MB). 무거우면 echarts/core + LineChart·GridComponent 등 필요한 모듈만 import
import * as echarts from 'echarts'

export type Option = echarts.EChartsOption

/** styles.css의 색 토큰(캔버스는 CSS 변수를 못 읽어서 값을 꺼낸다) */
export function palette() {
  const st = getComputedStyle(document.documentElement)
  const g = (n: string) => st.getPropertyValue(n).trim()
  return {
    accent: g('--accent'), accentInk: g('--accent-ink'), band68: g('--band-68'), band90: g('--band-90'),
    wash: g('--forecast-wash'), obs: g('--obs'), axis: g('--axis'), grid: g('--grid'), ink: g('--ink'),
    ink3: g('--ink-3'), surface2: g('--surface-2'), line: g('--line'), font: g('--font-ui'),
    cmp: { recursive: g('--cmp-recursive'), with_crisis: g('--cmp-crisis'), pre2020: g('--cmp-pre2020') },
  }
}
export type Palette = ReturnType<typeof palette>

// 선 모양(색과 함께 쓰는 두 번째 구분 수단). 범례 SVG와 차트가 같은 값을 쓴다
export const DASH = {
  recursive: [6, 3], with_crisis: [1.5, 3], pre2020: [8, 3, 2, 3], baseline: [1.5, 3.5], scenario: [7, 4],
} as const

const reducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches

/** ECharts 캔버스 하나. label = 화면 낭독기용 요약(차트는 role=img) */
export function Chart({ option, label }: { option: Option; label: string }) {
  const el = useRef<HTMLDivElement>(null)
  const chart = useRef<echarts.ECharts | null>(null)

  useEffect(() => {
    const c = echarts.init(el.current!)
    chart.current = c
    const ro = new ResizeObserver(() => { c.resize(); c.dispatchAction({ type: 'hideTip' }) }) // 떠 있던 말풍선은 옛 위치에 남는다
    ro.observe(el.current!)
    return () => {
      ro.disconnect()
      c.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    const tip = (t: unknown) => ({ ...(t as object), confine: true }) // 말풍선이 차트 상자 밖(문서 밖)으로 나가지 않게
    const tooltip = option.tooltip && (Array.isArray(option.tooltip) ? option.tooltip.map(tip) : tip(option.tooltip))
    chart.current?.setOption({ ...option, ...(tooltip && { tooltip }), animation: !reducedMotion() } as Option, { notMerge: true })
  }, [option])

  return <div ref={el} className="chart" role="img" aria-label={label} />
}

/** 범례용 선 견본 */
export function LineKey({ color, dash, width = 2 }: { color: string; dash?: readonly number[]; width?: number }) {
  return (
    <svg className="key" width="28" height="10" aria-hidden="true">
      <line x1="2" y1="5" x2="26" y2="5" style={{ stroke: color }} strokeWidth={width} strokeDasharray={dash?.join(' ')} />
    </svg>
  )
}
