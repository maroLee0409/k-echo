// world-atlas의 TopoJSON(Natural Earth 1:110m 국가 경계). Vite가 JSON을 번들에 넣는다
declare module 'world-atlas/countries-110m.json' {
  import type { GeometryCollection, Topology } from 'topojson-specification'
  const topology: Topology<{ countries: GeometryCollection<{ name: string }>; land: GeometryCollection }>
  export default topology
}
