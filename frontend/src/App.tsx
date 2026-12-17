import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { ApiError, fetchMeta, fetchSeries, fetchSimulation, fetchValidation, type Meta, type Series, type Simulation, type Validation } from './api'
import {
  GRID, SHOCK_MAX, SHOCK_MIN, SHOCK_STEP, TILES, UVICORN, addMonths, dayAge, fmtChange, fmtLevel, fmtNum, fmtShock, newestDaily, parseState, serializeState, tileSeries,
  type Tab, type UrlState,
} from './lib'
import { IssuesTab, usePoll } from './IssuesTab'
import { CalendarTab } from './CalendarTab'
import { EchoTab } from './EchoTab'
import { IndicatorsTab } from './IndicatorsTab'
import { TileDetail } from './TileDetail'
import { ScenarioTab } from './ScenarioTab'
import { ValidationTab } from './ValidationTab'

const PRESETS = [-50, -25, 25, 50]
const TABS: [Tab, string][] = [['scenario', '시나리오'], ['indicators', '지표'], ['validation', '검증·한계'], ['issues', '이슈'], ['echo', '유사 사건'], ['calendar', '일정']]
const DEBOUNCE_MS = 200
const META_POLL_MS = 10 * 60e3

export function App() {
  const [s, setS] = useState<UrlState>(() => parseState(location.search))
  const [meta, setMeta] = useState<Meta | null>(null)
  const [live, setLive] = useState<Meta['series'] | null>(null) // 10분마다 다시 불러온 최신 관측(모형은 그대로)
  const [val, setVal] = useState<Validation | null>(null)
  const [series, setSeries] = useState<Record<string, Series> | null>(null)
  const [sim, setSim] = useState<Simulation | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const [retry, setRetry] = useState(0)
  const [jump, setJump] = useState<{ id: string } | null>(null)
  const push = useRef(false) // 다음 URL 변화를 기록으로 남긴다(목록 → 상세만)
  const update = (p: Partial<UrlState>) => {
    if (p.issue && !s.issue) push.current = true
    setS((o) => ({ ...o, ...p }))
  }
  const fail = (e: unknown) => setError(e instanceof ApiError ? e : new ApiError(0, String(e)))

  // 상태 → URL. 목록에서 상세를 여는 것만 기록(앱이 연 것이라는 표시를 남긴다), 나머지는 같은 기록을 바꾼다
  useEffect(() => {
    const url = serializeState(s)
    const p = push.current
    push.current = false
    if (url === location.search) return
    if (p) history.pushState({ issue: true }, '', url)
    else history.replaceState(history.state, '', url)
  }, [s])

  // 뒤로·앞으로 가기: 주소에서 상태를 다시 만든다
  useEffect(() => {
    // 이슈 탭의 상세 → 목록이면 상세를 연 동안 바꾼 상태(type)는 두고 issue만 지운다. 탭이 다른 기록은 주소 값 그대로
    const f = () => {
      const n = parseState(location.search)
      if (n.issue && history.state?.issue === false) history.replaceState({ ...history.state, issue: true }, '') // 목록으로가 지운 표시를 앞으로 가기로 돌아온 상세에 되살린다
      setS((o) => (o.issue && !n.issue && o.tab === 'issues' && n.tab === 'issues' ? { ...o, issue: null } : n))
    }
    addEventListener('popstate', f)
    return () => removeEventListener('popstate', f)
  }, [])

  // 목록으로: 앱이 연 상세면 한 칸 뒤로, 공유 링크·새로고침으로 바로 들어왔으면 기록은 두고 상세만 닫는다(외부로 나가지 않게)
  const closeIssue = () => {
    if (!history.state?.issue) return update({ issue: null })
    history.replaceState({ ...history.state, issue: false }, '') // 빠른 두 번째 클릭은 위 경로를 탄다(앱 밖으로 두 칸 가지 않게)
    history.back()
  }
  useEffect(() => { history.scrollRestoration = 'manual' }, []) // 목록 위치는 IssuesView가 복원한다(브라우저 자동 복원이 덮지 않게)

  // 모델 메타. v가 없으면 현재 모델의 version을 URL에 적는다
  useEffect(() => {
    if (meta && meta.version === s.v) return
    let live = true
    fetchMeta(s.v)
      .then((m) => {
        if (!live) return
        setMeta(m)
        if (!s.v) update({ v: m.version })
      })
      .catch((e) => live && fail(e))
    return () => {
      live = false
    }
  }, [s.v, retry]) // meta는 일부러 뺀다: v가 바뀌거나 다시 시도할 때만 불러온다

  // 상단 타일만 새로 고친다(meta를 바꾸면 검증·시뮬레이션을 다시 불러오므로). 실패는 조용히 넘기고 다음 차례에 다시
  usePoll(() => { if (meta) fetchMeta(meta.version).then((m) => setLive(m.series), () => {}) }, META_POLL_MS)
  const ser = live ?? meta?.series
  const newest = newestDaily(ser)
  const [tile, setTile] = useState<string | null>(null) // 열어 둔 지표 타일(일별 id). 주소에는 넣지 않는다
  const tt = TILES.find(([, d]) => d === tile)
  const tid = tt && tileSeries(ser, tt[1], tt[2])
  const tileInfo = tid && ser ? ([tid, ser[tid]] as const) : null

  // 검증 결과와 수준 보기용 관측(시리즈별 최근 36개월)
  useEffect(() => {
    if (!meta) return
    let live = true
    const start = (id: string) => addMonths(meta.series[id].last_period ?? meta.sample.end, -35)
    Promise.all([fetchValidation(meta.version), Promise.all(GRID.map((id) => fetchSeries(id, start(id), meta.version)))])
      .then(([v, ss]) => {
        if (!live) return
        setVal(v)
        setSeries(Object.fromEntries(ss.map((x) => [x.id, x])))
      })
      .catch((e) => live && fail(e))
    return () => {
      live = false
    }
  }, [meta, retry])

  // 충격이 바뀌면 잠시 기다렸다가 서버에 계산을 요청한다(이전 요청은 취소)
  useEffect(() => {
    if (!meta) return
    const ctl = new AbortController()
    setBusy(true)
    const t = setTimeout(() => {
      fetchSimulation(s.shock, meta.version, ctl.signal)
        .then((r) => {
          setSim(r)
          setBusy(false)
        })
        .catch((e) => {
          if ((e as Error).name === 'AbortError') return
          fail(e)
          setBusy(false)
        })
    }, DEBOUNCE_MS)
    return () => {
      clearTimeout(t)
      ctl.abort()
    }
  }, [s.shock, meta, retry])

  // 상태 칩·안내 링크 → 검증 탭의 해당 절로 이동
  useEffect(() => {
    if (!jump) return
    const el = document.getElementById(jump.id)
    el?.scrollIntoView({ block: 'start' })
    el?.focus()
  }, [jump])
  const goto = (id: string) => {
    update({ tab: 'validation' })
    setJump({ id })
  }

  // 이슈 탭의 FOMC 결정 → 시나리오 탭(초점은 탭 버튼으로)
  const toScenario = () => {
    update({ tab: 'scenario' })
    tabRefs.current[0]?.focus()
  }

  // 일정 탭의 전체 분석 보기 → 이슈 탭의 유형별 과거 반응(열어 둔 상세는 닫는다). 이슈 탭이 데이터를 불러와 그린 뒤에 이동한다(IssuesView가 신호를 지운다)
  const [typesJump, setTypesJump] = useState(false)
  useEffect(() => { if (s.tab !== 'issues') setTypesJump(false) }, [s.tab]) // 이슈 탭을 그리지 못한 채 떠나면 신호를 지운다
  const toTypes = (type: string) => {
    update({ tab: 'issues', type, issue: null })
    setTypesJump(true)
  }

  const toCurrent = () => {
    setError(null)
    setMeta(null)
    setVal(null)
    setSeries(null)
    setSim(null)
    update({ v: null })
  }

  // 탭: 좌우 화살표·Home·End로 이동(자동 활성화)
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([])
  const onTabKey = (e: KeyboardEvent, i: number) => {
    const n = TABS.length
    const j = e.key === 'ArrowRight' ? (i + 1) % n : e.key === 'ArrowLeft' ? (i + n - 1) % n : e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : -1
    if (j < 0) return
    e.preventDefault()
    update({ tab: TABS[j][0] })
    tabRefs.current[j]?.focus()
  }

  const versionGone = s.v !== null && (error?.status === 404 || error?.status === 422) // shock은 늘 유효값이라 422는 version 탓
  const down = error && !versionGone && (error.status === 0 || error.status >= 500)
  const issues = s.tab === 'issues'
  const wide = issues || s.tab === 'calendar' || s.tab === 'indicators' || s.tab === 'echo' // 이슈·일정·지표·유사 사건 탭은 충격과 상관없어 충격 입력 패널을 숨긴다

  return (
    <div className="app">
      {!wide && <a className="skip" href="#controls">충격 입력으로 건너뛰기</a>}
      <header className="top">
        <div className="brand">
          <p className="eyebrow">K-Echo · 과거 사건이 지금 다시 울린다</p>
          <h1>미국 통화정책 충격 → 한국 경제</h1>
          <p className="dim small">조건부 시나리오 도구. 전망이나 투자 조언이 아니다.</p>
        </div>
        <ul className="tiles" aria-label="최근 관측">
          {TILES.map(([name, d, m]) => {
            const sid = tileSeries(ser, d, m) // 일별 관측이 없으면 월간
            const x = sid ? ser?.[sid] : undefined
            const c = x ? fmtChange(x.last_value, x.prev_value, x.unit) : null
            return (
              <li key={d}>
                <button
                  id={`tile-${d}`} type="button" className="tile" disabled={!sid} aria-expanded={tile === d} aria-controls={tile === d ? 'tile-detail' : undefined}
                  onClick={() => setTile(tile === d ? null : d)}
                >
                  <span className="tile-label">{name}</span>
                  <span className="tile-value">{x && x.last_value !== null ? fmtLevel(x.last_value, x.unit) : '—'}</span>
                  {c && (
                    <span className="tile-chg">
                      <span aria-hidden="true">{c.text} 직전 관측 대비</span>
                      <span className="sr-only">{x?.prev_period ?? '직전 관측'} 대비 {c.sr}</span>
                    </span>
                  )}
                  <span className="tile-meta">
                    <span className="obs-dot" aria-hidden="true" />{x?.last_period?.length === 7 ? '월간' : '관측'} {x?.last_period ?? ''}
                  </span>
                </button>
              </li>
            )
          })}
        </ul>
        <div className="stamp">
          <dl>
            <dt>모형 데이터 기준일</dt>
            <dd>{meta?.data_asof ?? '—'}</dd>
            {newest && <><dt>시장 관측일(일별 최신)</dt><dd>{newest} ({dayAge(newest, Date.now())})</dd></>}
            <dt>모형 버전</dt>
            <dd><code>{meta?.version ?? s.v ?? '—'}</code></dd>
          </dl>
          {meta && (meta.warnings.length > 0 || !meta.stable) && (
            <ul className="chips" aria-label="모형 상태">
              {meta.warnings.length > 0 && (
                <li><button type="button" className="chip" onClick={() => goto('weak-h')}>
                  {meta.warnings.some((w) => w.includes('weak instrument')) ? '약한 도구변수' : `모형 경고 ${meta.warnings.length}건`}
                  <span className="sr-only"> — 검증·한계 탭에서 설명 보기</span>
                </button></li>
              )}
              {!meta.stable && (
                <li><button type="button" className="chip" onClick={() => goto('unstable-h')}>
                  VAR 불안정<span className="sr-only"> — 검증·한계 탭에서 설명 보기</span>
                </button></li>
              )}
            </ul>
          )}
        </div>
      </header>

      {tileInfo && tile && (
        <TileDetail
          id={tileInfo[0]} info={tileInfo[1]} version={meta?.version ?? null}
          onClose={() => { setTile(null); document.getElementById(`tile-${tile}`)?.focus() }}
        />
      )}

      {error && (
        <div className="banner" role="alert">
          {versionGone ? (
            <>
              <p><strong>모델 version {s.v}를 열 수 없다.</strong> API 응답: {error.detail}</p>
              <button type="button" className="btn" onClick={toCurrent}>현재 모델로 전환</button>
            </>
          ) : (
            <>
              <p><strong>{down ? 'API에 연결할 수 없거나 모델을 읽지 못했다.' : 'API 요청이 거절됐다.'}</strong> {error.detail}</p>
              {down && <p>API 서버 실행: <code>{UVICORN}</code></p>}
              <button type="button" className="btn" onClick={() => { setError(null); setRetry((n) => n + 1) }}>다시 시도</button>
            </>
          )}
        </div>
      )}

      <div className={wide ? 'body wide' : 'body'}>
        <main>
          <div role="tablist" aria-label="화면" className="tabs">
            {TABS.map(([t, name], i) => (
              <button
                key={t}
                ref={(el) => { tabRefs.current[i] = el }}
                type="button"
                role="tab"
                id={`tab-${t}`}
                aria-selected={s.tab === t}
                aria-controls={s.tab === t ? `panel-${t}` : undefined}
                tabIndex={s.tab === t ? 0 : -1}
                onClick={() => update({ tab: t })}
                onKeyDown={(e) => onTabKey(e, i)}
              >
                {name}
              </button>
            ))}
          </div>
          <div role="tabpanel" id={`panel-${s.tab}`} aria-labelledby={`tab-${s.tab}`} className="tabpanel">
            {issues ? (
              <IssuesTab s={s} update={update} toScenario={toScenario} closeIssue={closeIssue} jump={typesJump} onJumped={() => setTypesJump(false)} />
            ) : s.tab === 'calendar' ? (
              <CalendarTab s={s} update={update} toTypes={toTypes} />
            ) : s.tab === 'echo' ? (
              <EchoTab version={s.v} s={s} update={update} />
            ) : s.tab === 'indicators' ? (
              <IndicatorsTab version={s.v} />
            ) : !meta ? (
              <p className="dim">{error ? '모델 정보를 불러오지 못했다.' : '모델 정보를 불러오는 중…'}</p>
            ) : s.tab === 'scenario' ? (
              <ScenarioTab meta={meta} sim={sim} series={series} busy={busy} s={s} update={update} goto={goto} />
            ) : (
              <ValidationTab meta={meta} val={val} />
            )}
          </div>
        </main>

        {!wide && <aside id="controls" className="controls" aria-labelledby="ctl-h" tabIndex={-1}>
          <h2 id="ctl-h">충격 입력</h2>
          <p className="def">
            충격 = FOMC 발표 직후 30분 동안 미국 국채 2년 금리가 시장 예상과 달리 움직인 폭(bp). 이미 예상된 결정은 0bp다.
          </p>
          <div className="shock">
            <label htmlFor="shock">충격 크기</label>
            <output htmlFor="shock" className="shock-value">{fmtShock(s.shock)}</output>
          </div>
          <input
            id="shock"
            type="range"
            min={SHOCK_MIN}
            max={SHOCK_MAX}
            step={SHOCK_STEP}
            value={s.shock}
            aria-valuetext={fmtShock(s.shock)}
            onChange={(e) => update({ shock: Number(e.target.value) })}
          />
          <div className="scale" aria-hidden="true"><span>{fmtShock(SHOCK_MIN)}</span><span>0</span><span>{fmtShock(SHOCK_MAX)}</span></div>
          <div className="presets" role="group" aria-label="프리셋">
            {PRESETS.map((b) => (
              <button key={b} type="button" aria-pressed={s.shock === b} onClick={() => update({ shock: b })}>{fmtShock(b)}</button>
            ))}
          </div>
          <p className="dim small">{busy ? '계산 요청 중…' : ' '}</p>

          {meta && (
            <>
              <h3>식별 요약</h3>
              <dl className="facts">
                <dt>방법</dt><dd>{meta.identification.method}</dd>
                <dt>식별 표본</dt><dd>{meta.identification.sample.start} ~ {meta.identification.sample.end}</dd>
                <dt>n</dt><dd>{meta.identification.n}개월 (도구 ≠ 0: {meta.identification.n_nonzero})</dd>
                <dt>제외 구간</dt><dd>{meta.identification.instrument_exclude.map((r) => r.join('~')).join(', ')}</dd>
                <dt>κ</dt><dd>{meta.identification.normalization.kappa} (발표 30분 윈도우, {meta.identification.normalization.period})</dd>
                <dt>월간 1단계 robust F</dt><dd>{fmtNum(meta.identification.first_stage.F_robust, 2)} (10 미만 = 약함)</dd>
              </dl>
            </>
          )}
        </aside>}
      </div>
    </div>
  )
}
