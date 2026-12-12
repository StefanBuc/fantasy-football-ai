import { useEffect, useId, useRef, useState } from 'react'
import { snapshotGapMs, timelinePositions } from '../lib/matchupPlays'
import type { MatchupObservation, MatchupResponse, ScoringPlay } from '../types/api'

const timeLabel = (iso: string) => new Date(iso).toLocaleString(undefined, {
  weekday: 'short', hour: 'numeric', minute: '2-digit',
})

function playDetail(play: ScoringPlay) {
  const period = play.period == null ? '' : play.period > 4 ? 'OT' : `Q${play.period}`
  const touchdown = !play.conversion_only && play.kind === 'touchdown' && play.touchdown_type
  return [timeLabel(play.at), play.team, [period, play.clock].filter(Boolean).join(' '),
    touchdown && (touchdown === 'rushing' ? 'Rushing TD' : 'Passing TD'), play.description,
    play.matchup_credit && `In this lineup: ${play.matchup_credit}`].filter(Boolean).join(' · ')
}

type Marker = { x: number; y: number; play: ScoringPlay; snapshot: number }
type Inspection = number | string | null

function PlayMarkers({ markers, inspected, onInspect, onPin }: {
  markers: Marker[]; inspected: Inspection
  onInspect: (playId: string | null) => void; onPin: (playId: string | null) => void
}) {
  const rail = useRef<HTMLDivElement>(null)
  const [size, setSize] = useState({ width: 600, height: 144 })
  useEffect(() => {
    const node = rail.current
    if (!node) return
    const observer = new ResizeObserver(() => setSize({ width: node.clientWidth, height: node.clientHeight }))
    observer.observe(node)
    return () => observer.disconnect()
  }, [])
  const groups: { x: number; y: number; plays: ScoringPlay[] }[] = []
  for (const { play, x, y } of markers) {
    const overlap = groups.find(g => Math.abs(x - g.x) * size.width < 36 && Math.abs(y - g.y) * size.height < 24)
    if (overlap) overlap.plays.push(play)
    else groups.push({ x, y, plays: [play] })
  }
  const selected = groups.find(g => g.plays.some(play => play.id === inspected))
  return <div ref={rail} className="pointer-events-none absolute inset-0" aria-label="Matchup scoring plays">
      {groups.map(group => {
        const play = group.plays[0]
        let icon: string | null = play.kind
        if (play.conversion_only) icon = play.conversion_points === 1 ? 'extra-point' : null
        else if (play.kind === 'touchdown' && play.touchdown_type) icon = `${play.touchdown_type}-touchdown`
        const label = group.plays.map(playDetail).join(' / ')
        return <button key={play.id} type="button" aria-label={label}
          style={{ left: `${group.x * 100}%`, top: `${group.y * 100}%` }}
          className="pointer-events-auto absolute grid size-7 -translate-x-1/2 -translate-y-1/2 place-items-center rounded-full border border-slate-400 bg-white text-[10px] font-black shadow-sm focus-visible:outline-2 dark:bg-slate-800"
          onPointerEnter={e => { if (e.pointerType !== 'touch') onInspect(play.id) }}
          onFocus={() => onInspect(play.id)} onBlur={() => onInspect(null)}
          onClick={() => onPin(play.id)}
          onKeyDown={e => { if (e.key === 'Escape') onPin(null) }}>
          {icon ? <img src={`/scoring/${icon}.png`} width={24} height={24} alt="" /> : play.conversion_points === 2 ? '+2' : 'PAT'}
          {group.plays.length > 1 && <span aria-hidden="true" className="absolute -right-2 -top-2 rounded-full bg-slate-700 px-1 text-[10px] text-white">{group.plays.length}</span>}
        </button>
      })}
    {selected && <ul className={`pointer-events-auto absolute inset-x-2 z-10 max-h-[48%] space-y-1 overflow-auto rounded-lg border border-slate-300 bg-white p-2 text-xs shadow dark:border-slate-600 dark:bg-slate-800 ${selected.y < .5 ? 'bottom-0' : 'top-0'}`}>
      {selected.plays.map(play => <li key={play.id}>{playDetail(play)}</li>)}
    </ul>}
  </div>
}

export function MatchupTimeline({ home, away, points: history, liveUpdate, finished, pregame, retryAt, started, missingLiveForecasts, checkedAt, plays = [], incompletePlays }: {
  home: string; away: string; points?: MatchupObservation[] | null; finished: boolean
  liveUpdate?: MatchupObservation
  pregame?: MatchupResponse['pregame_snapshot']; retryAt?: string | null; started: boolean
  missingLiveForecasts: string[]
  checkedAt?: string
  plays?: ScoringPlay[]; incompletePlays?: boolean
}) {
  const [selection, setSelection] = useState<Inspection>(null)
  const [hover, setHover] = useState<Inspection>(null)
  const paintId = useId()
  const panel = 'mt-5 rounded-2xl border border-slate-200 bg-white p-4 shadow-sm sm:p-6'
  const lastSaved = history?.at(-1)
  const showUpdate = liveUpdate && !lastSaved?.final && (!lastSaved || Date.parse(liveUpdate.checked_at) > Date.parse(lastSaved.checked_at))
  const points = showUpdate ? [...(history ?? []), liveUpdate] : history
  if (!points?.length) {
    const kickoff = pregame?.first_kickoff
    const upcoming = !started && kickoff && checkedAt && Date.parse(kickoff) > Date.parse(checkedAt)
    return <section className={panel}>
    <h2 className="font-black text-slate-950">Win-chance timeline</h2>
    {pregame && <p className="mt-2 text-sm"><strong>Pregame</strong> · {away} {pregame.away_win_pct.toFixed(1)}% · {home} {pregame.home_win_pct.toFixed(1)}%</p>}
    <p className="mt-1 text-sm text-slate-500">{points == null ? 'Live history is unavailable.' : finished
      ? 'No live snapshots were recorded for this matchup.' : upcoming
      ? `First starter kicks off ${timeLabel(kickoff)}. Live tracking starts after kickoff.` : missingLiveForecasts.length
      ? `Missing pregame forecasts for ${missingLiveForecasts.join(', ')}. Live odds can resume once their games are final and scores are available.` : retryAt
      ? `Live capture failed. Scheduled retry: ${timeLabel(retryAt)}.` : started
      ? 'Waiting for the first complete live odds snapshot. This view refreshes automatically.'
      : 'Live tracking begins when a starter in this matchup plays.'}</p>
    {!!plays.length && <ul className="mt-2 space-y-1 text-xs">{plays.map(play => <li key={play.id}>{playDetail(play)}</li>)}</ul>}
    {incompletePlays && <p className="text-xs text-slate-500">Some NFL scoring plays are temporarily unavailable.</p>}
    </section>
  }

  const times = points.map(p => Date.parse(p.checked_at))
  const start = times[0]
  const end = times[times.length - 1]
  const positions = timelinePositions(times)
  const x = (i: number) => 6 + 588 * positions[i]
  const y = (pct: number) => 106 - pct
  const startsSeries = (i: number) => i === 0 || points[i].scoring_basis !== points[i - 1].scoring_basis
  // A final tie has zero wins for both teams. Place it on the neutral line.
  const chartY = (i: number) => y(points[i].final && points[i].home_pct === 0 && points[i].away_pct === 0 ? 50 : points[i].home_pct)
  const markers = plays.map(play => {
    const at = Date.parse(play.at)
    const next = times.findIndex(t => t >= at)
    const right = next < 0 ? times.length - 1 : next
    const left = Math.max(0, right - 1)
    const elapsed = times[right] - times[left]
    let fraction = elapsed > 0 ? Math.max(0, Math.min(1, (at - times[left]) / elapsed)) : 1
    if (points[right].scoring_basis !== points[left].scoring_basis) fraction = Math.round(fraction)
    return { play, snapshot: fraction < .5 ? left : right, x: (x(left) + fraction * (x(right) - x(left))) / 600,
      y: (chartY(left) + fraction * (chartY(right) - chartY(left))) / 112 }
  })
  const inspected = hover ?? selection
  const marker = markers.find(m => m.play.id === inspected)
  const index = marker?.snapshot ?? Math.min(typeof inspected === 'number' ? inspected : points.length - 1, points.length - 1)
  const selected = points[index]
  const stretches: { first: number; last: number; path: string }[] = []
  points.forEach((_, i) => {
    const coordinate = `${x(i)} ${chartY(i)}`
    if (startsSeries(i)) stretches.push({ first: i, last: i, path: `M${coordinate}` })
    else {
      const stretch = stretches[stretches.length - 1]
      stretch.path += ` L${coordinate}`
      stretch.last = i
    }
  })
  const nearest = (clientX: number, chart: SVGSVGElement) => {
    const bounds = chart.getBoundingClientRect()
    const at = 600 * (clientX - bounds.left) / bounds.width
    return times.reduce((best, _, i) => Math.abs(x(i) - at) < Math.abs(x(best) - at) ? i : best, 0)
  }
  const series = [{ name: home, pct: 'home_pct', score: 'home_score', finish: 'home_projected_final', color: 'text-sky-700 dark:text-sky-300' },
    { name: away, pct: 'away_pct', score: 'away_score', finish: 'away_projected_final', color: 'text-emerald-700 dark:text-emerald-300' }] as const
  const tied = selected.final && selected.home_pct === 0 && selected.away_pct === 0
  const events = points.flatMap((p, i) => {
    const previous = points[i - 1]
    if (p.final && !previous?.final) return [{ i, label: 'Final score' }]
    if (!previous || startsSeries(i) || times[i] - times[i - 1] > snapshotGapMs) return []
    const lead = Math.sign(p.home_score - p.away_score)
    const swing = p.home_pct - previous.home_pct
    if (lead !== Math.sign(previous.home_score - previous.away_score)) {
      return [{ i, label: lead === 0 ? 'Score tied' : `${lead > 0 ? home : away} took the lead` }]
    }
    return Math.abs(swing) >= 10 ? [{ i, label: `${swing > 0 ? home : away} +${Math.abs(swing).toFixed(1)} pp` }] : []
  })
  return <section className={panel}>
    <div className="flex flex-wrap items-baseline justify-between gap-2">
      <h2 className="font-black text-slate-950">Win-chance timeline</h2>
      <p className="text-xs text-slate-500">{marker && <>Play · {timeLabel(marker.play.at)} · </>}{marker ? 'Nearest odds update' : selected === liveUpdate ? 'Live update' : 'Saved snapshot'} · {timeLabel(selected.checked_at)}{selected.final && (tied ? ' · Final tie' : ' · Final')}{selected.scoring_basis === 'app' && ' · Original forecast rules'}</p>
    </div>
    <dl className="mt-4 grid grid-cols-2 border-y border-slate-200 py-3 dark:border-slate-700">
      {series.map(s => <div key={s.pct} className={s.pct === 'away_pct' ? 'pl-3 text-right' : 'pr-3'}>
        <dt className={`break-words text-sm font-bold ${s.color}`}>{s.pct === 'home_pct' ? '▴' : '▾'} {s.name}</dt>
        <dd className="tabular-nums"><strong className="text-2xl font-black tracking-tight">{selected[s.pct].toFixed(1)}%</strong>
          <span className="block text-xs text-slate-500">{selected[s.score].toFixed(1)} {selected.final ? 'final' : 'scored'}
            {!selected.final && selected[s.finish] != null && ` · ${selected[s.finish]!.toFixed(1)} projected`}</span></dd>
      </div>)}
    </dl>
    <div className="mt-3 grid grid-cols-[2.2rem_1fr] gap-1">
      <div className="flex flex-col justify-between py-1.5 text-right text-[10px] font-bold"><span className="text-sky-700 dark:text-sky-300">100%</span><span className="text-slate-500">50%</span><span className="text-emerald-700 dark:text-emerald-300">100%</span></div>
      <div className="relative min-w-0" onPointerLeave={() => setHover(null)}>
      <svg viewBox="0 0 600 112" preserveAspectRatio="none" className="block h-36 w-full cursor-crosshair touch-pan-y sm:h-44" role="slider"
        tabIndex={0} aria-valuemin={1} aria-valuemax={points.length} aria-valuenow={index + 1}
        aria-valuetext={`${timeLabel(selected.checked_at)}, ${home} ${selected.home_pct}%`}
        onKeyDown={e => {
          const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: points.length - 1 }[e.key]
          if (next !== undefined) { e.preventDefault(); setHover(null); setSelection(next >= points.length - 1 ? null : Math.max(0, next)) }
        }}
        onPointerMove={e => { if (e.pointerType !== 'touch') setHover(nearest(e.clientX, e.currentTarget)) }}
        onPointerDown={e => { const i = nearest(e.clientX, e.currentTarget); setHover(null); setSelection(i === points.length - 1 ? null : i) }}
        aria-label={`Recorded win chances for ${away} and ${home}. ${points.length} observations.`}>
        <defs><linearGradient id={paintId} gradientUnits="userSpaceOnUse" x1="0" y1="6" x2="0" y2="106">
          <stop offset="50%" stopColor="#38bdf8" /><stop offset="50%" stopColor="#10b981" />
        </linearGradient></defs>
        {[0, 25, 50, 75, 100].map(pct => <line key={pct} x1="6" x2="594" y1={y(pct)} y2={y(pct)} stroke="currentColor"
          vectorEffect="non-scaling-stroke" className={pct === 50 ? 'text-slate-400' : 'text-slate-200 dark:text-slate-700'} />)}
        {stretches.map(s => <path key={s.first} d={`${s.path} L${x(s.last)} 56 L${x(s.first)} 56 Z`}
          fill={`url(#${paintId})`} opacity=".22" />)}
        <g stroke={`url(#${paintId})`}>
          <path d={stretches.map(s => s.path).join(' ')} fill="none" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
          {points.map((p, i) => ((!marker && i === index) || startsSeries(i)) && <circle key={p.checked_at} cx={x(i)} cy={chartY(i)}
            r={i === index ? 2.6 : 1.6} fill={chartY(i) === 56 ? '#94a3b8' : chartY(i) < 56 ? '#38bdf8' : '#10b981'} stroke="none" />)}
        </g>
      </svg>
      {!!markers.length && <PlayMarkers markers={markers} inspected={inspected} onInspect={setHover}
        onPin={id => { setHover(null); setSelection(current => current === id ? null : id) }} />}
      </div>
    </div>
    <div className="ml-10 flex justify-between gap-3 text-xs text-slate-500"><span>{timeLabel(new Date(start).toISOString())}</span>
      {end > start && <span>{timeLabel(new Date(end).toISOString())}</span>}</div>
    {incompletePlays && <p className="ml-10 mt-2 text-xs text-slate-500">Some NFL scoring plays are temporarily unavailable.</p>}
    {started && !finished && !liveUpdate && <p className="ml-10 mt-2 text-xs text-slate-500">Showing saved odds while the latest scores and player forecasts are being checked.</p>}
    {events.length > 0 && <details className="mt-3 text-xs"><summary className="cursor-pointer font-bold">Key moments ({events.length})</summary>
      <ul className="mt-2 space-y-1">{events.map(({ i, label }) => <li key={i}><button type="button"
        className="rounded px-2 py-1 text-left hover:bg-slate-100" onClick={() => { setHover(null); setSelection(i) }}>
        {timeLabel(points[i].checked_at)} · {label}</button></li>)}</ul></details>}
  </section>
}
