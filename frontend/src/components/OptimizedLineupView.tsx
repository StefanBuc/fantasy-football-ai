import { useCallback, useEffect, useRef, useState } from 'react'
import { getOptimizedLineup } from '../lib/api'
import { lineupSwaps, summarizeAdvice } from '../lib/lineupSwaps'
import { PlayerGame, RosterPosition, RosterTable, TeamAvatar } from './RosterLayout'
import type { ESPNLeague, OptimizedLineupResponse, OptimizerOutcome, OptimizerPlayer } from '../types/api'
import type { ConnectionMode } from './LeagueDashboard'

const weeks = Array.from({ length: 18 }, (_, index) => index + 1)
const points = (value: number | null) => value === null ? '\u2014' : value.toFixed(1)
const slotLabel = (value: string | null) => value === 'OP' ? 'Superflex' : value === 'RB/WR/TE' ? 'FLEX' : value ?? ''
const panel = 'rounded-2xl border border-slate-200 bg-white p-5 shadow-sm'
const control = 'h-11 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-bold focus:border-emerald-500'
const signedPoints = (value: number) => (value > 0 ? '+' : '') + value.toFixed(1)

function AdviceBreakdown({ outcomes }: { outcomes: OptimizerOutcome[] }) {
  const stats = summarizeAdvice(outcomes)
  return <>
    <div className="my-3 grid gap-3 sm:grid-cols-2">
      {(['bench', 'free_agent'] as const).map(source => {
        const group = stats[source]
        return <div key={source} className="rounded-xl border border-slate-200 p-3 dark:border-slate-700">
          <h3 className="font-bold">{source === 'bench' ? 'Starts from your bench' : 'Free-agent pickups'}</h3>
          <p>{group.graded ? `${signedPoints(group.points)} net pts · ${group.improved} of ${group.graded} improved the lineup` : 'No graded moves yet'}</p>
          {group.pending > 0 && <p className="text-sm text-slate-500">{group.pending} awaiting final points</p>}
        </div>
      })}
    </div>
    <p className="text-xs text-slate-500">Each distinct swap counts once per week in its group. Net points compare the incoming player with the starter who leaves the lineup.</p>
    {outcomes.some(row => row.moves == null) && <p className="mt-1 text-xs text-slate-500">Older recommendations have a lineup total only.</p>}
  </>
}

export function OptimizedPlayerName({ player }: { player: OptimizerPlayer }) {
  return <span className="font-extrabold text-slate-950 dark:text-white">{player.player_name}
    {player.is_free_agent && <span className="ml-1 text-xs font-bold text-emerald-700 dark:text-emerald-300">(Free agent)</span>}
  </span>
}

export function RecommendedChanges({ data }: { data: OptimizedLineupResponse }) {
  const swaps = lineupSwaps(data)
  return <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
    <div className="border-b border-slate-200 bg-slate-50/70 px-4 py-4 sm:px-6">
      <h2 className="font-black">Recommended changes</h2>
      {swaps.length > 0 && <p className="mt-1 text-xs text-slate-500">Projected points gained or lost in each starting slot.</p>}
    </div>
    {swaps.length === 0 ? <p className="p-5 text-sm text-slate-500">No changes recommended among players with available projections.</p> :
      <ul>{swaps.map(({ slot, before, after, action, difference }) => {
        const movedTo = before && data.changes.find((change) => change.action === 'move' && change.player.espn_id === before.espn_id)?.slot
        return <li key={`${slot}:${before?.espn_id}:${after?.espn_id}`} className="flex items-center justify-between gap-4 border-t border-slate-100 px-4 py-4 first:border-0 sm:px-6">
          <div className="min-w-0">
            <p className="mb-1 text-xs font-black uppercase text-slate-500">{slotLabel(slot)}</p>
            {after ? <p className="text-sm"><strong>{action === 'add' ? 'Add and start' : action === 'move' ? 'Move' : 'Start'}</strong>{' '}
              <OptimizedPlayerName player={after} />{action === 'move' && ` from ${slotLabel(after.current_slot)}`}</p> :
              <p className="text-sm font-bold">Leave slot empty</p>}
            {after && <PlayerGame player={after} />}
            <p className="mt-1 text-xs text-slate-500">{before
              ? movedTo ? `${before.player_name} moves to ${slotLabel(movedTo)}` : `Bench ${before.player_name}`
              : 'Fill an empty slot'}{before?.is_on_bye ? ' · BYE' : before && availabilityLabel(before)}</p>
          </div>
          <div className="shrink-0 text-right tabular-nums">
            <p className={`font-black ${difference === null || difference === 0 ? 'text-slate-500' : difference > 0 ? 'text-emerald-700 dark:text-emerald-300' : 'text-amber-700 dark:text-amber-300'}`}>
              {difference === null ? 'Gain unknown' : `${signedPoints(difference)} pts`}
            </p>
            <p className="mt-1 text-xs text-slate-500">{points(before ? before.predicted_points : 0)} → {points(after ? after.predicted_points : 0)}</p>
          </div>
        </li>
      })}</ul>}
  </section>
}

function availabilityLabel(player: OptimizerPlayer) {
  const label = player.roster_designation ?? player.injury_status
  return player.availability !== 'healthy' && label ? ` · ${label}` : ''
}

function OptimizerRow({ slot, player, status }: { slot: string; player: OptimizerPlayer | null; status: string }) {
  const actionStyle = status.startsWith('Add') || status.startsWith('Start') || status.startsWith('Move')
    ? 'bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200' : 'bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300'
  const badge = <span className={`inline-flex rounded-md px-2 py-1 text-[10px] font-bold ${actionStyle}`}>{status}</span>
  return <div className="grid min-h-20 grid-cols-[50px_minmax(0,1fr)_62px] items-center gap-3 border-t border-slate-100 px-4 py-3 first:border-t-0 sm:grid-cols-[70px_minmax(0,1fr)_150px_90px_100px] sm:px-6">
    <div className="flex flex-col items-start gap-1">{player && <RosterPosition position={player.position} showOnMobile />}
      {(!player || slot !== player.position) && <span className="text-[10px] font-bold uppercase text-slate-500">{slotLabel(slot)}</span>}</div>
    <div className="flex min-w-0 items-center gap-3">
      <div className="min-w-0 text-sm sm:text-base">
        {player ? <><OptimizedPlayerName player={player} />
          {availabilityLabel(player) && <span title={player.injury_type ?? undefined} className="ml-1 text-xs font-bold text-amber-700 dark:text-amber-300">{player.roster_designation ?? player.injury_status}</span>}
          <div className="sm:hidden"><PlayerGame player={player} showVenue /></div></> : <strong>Empty slot</strong>}
        <div className="mt-1 sm:hidden">{badge}</div>
      </div>
    </div>
    <div className="hidden sm:block">{player && <PlayerGame player={player} showVenue />}</div>
    <div className="hidden sm:block">{badge}</div>
    <div className="text-right tabular-nums">
      {player?.ceiling_points != null && <p className="text-[10px] font-bold text-slate-500">Ceiling {points(player.ceiling_points)}</p>}
      <p className="text-xl font-black">{points(player?.predicted_points ?? null)}</p>
      {player?.floor_points != null && <p className="text-[10px] font-bold text-slate-500">Floor {points(player.floor_points)}</p>}
    </div>
  </div>
}

type Props = { league: ESPNLeague; connectionMode: ConnectionMode; selectedTeamId: number; week: number;
  onTeamChange: (id: number) => void; onWeekChange: (week: number) => void }

export function OptimizedLineupView({ league, connectionMode, selectedTeamId, week, onTeamChange, onWeekChange }: Props) {
  const [includeFreeAgents, setIncludeFreeAgents] = useState(false)
  const [loaded, setLoaded] = useState<{ key: string; result: OptimizedLineupResponse | null; error: string | null } | null>(null)
  const [loadingKey, setLoadingKey] = useState<string | null>(null)
  const requestVersion = useRef(0)
  const pending = useRef(false)
  const key = JSON.stringify([league.league_id, league.season, connectionMode, selectedTeamId, week, includeFreeAgents])
  const data = loaded?.key === key ? loaded.result : null
  const team = league.teams.find((item) => item.team_id === selectedTeamId)
  const error = loaded?.key === key ? loaded.error : null
  const loading = loadingKey === key || loaded?.key !== key

  const load = useCallback(async (refresh = false) => {
    const version = ++requestVersion.current
    pending.current = true
    setLoadingKey(key)
    try {
      const result = await getOptimizedLineup({ league_id: league.league_id, season: league.season,
        team_id: selectedTeamId, week, include_free_agents: includeFreeAgents, refresh }, connectionMode)
      if (version === requestVersion.current) setLoaded({ key, result, error: null })
    } catch (caught) {
      if (version === requestVersion.current) setLoaded((previous) => ({ key,
        result: previous?.key === key ? previous.result : null,
        error: caught instanceof Error ? caught.message : 'Could not optimize this lineup.' }))
    } finally {
      if (version === requestVersion.current) { pending.current = false; setLoadingKey(null) }
    }
  }, [key, league.league_id, league.season, selectedTeamId, week, includeFreeAgents, connectionMode])

  useEffect(() => {
    const timer = window.setTimeout(() => { void load() }, 0)
    return () => { window.clearTimeout(timer); requestVersion.current += 1 }
  }, [load])

  useEffect(() => {
    if (!data) return
    // Recheck recommended moves when a kickoff passes; never retain an actionable
    // cached pregame recommendation for a now-locked player.
    const timer = window.setInterval(() => {
      const checked = new Date(data.generated_at).getTime()
      const upcoming = [...data.lineup.filter((slot) => !slot.locked).map((slot) => slot.player),
        ...data.changes.map((change) => change.player)]
      if (!pending.current && upcoming.some((player) => player?.kickoff_at
        && new Date(player.kickoff_at).getTime() > checked && new Date(player.kickoff_at).getTime() <= Date.now())) void load()
    }, 30_000)
    return () => window.clearInterval(timer)
  }, [data, load])

  return <div className="space-y-5">
    {error && <div role="alert" className="sticky top-3 z-30 rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 shadow-lg">{error}<button type="button" onClick={() => void load()} className="ml-2 font-bold underline">Retry</button></div>}
    <section className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
      <div className="flex flex-wrap items-center justify-between gap-6">
        <div className="flex items-center gap-4">
          <TeamAvatar team={team} connectionMode={connectionMode} />
          <div><p className="text-xs font-black uppercase tracking-wider text-emerald-700">{league.season} season · Week {week}</p>
            <h1 className="mt-1 text-2xl font-black tracking-tight text-slate-950 sm:text-3xl">Optimized lineup</h1>
            <p className="mt-1 text-sm text-slate-500">{team?.team_name}</p></div>
        </div>
        <div className="flex flex-wrap gap-3">
          <label className="grid gap-1 text-xs font-bold text-slate-500">Fantasy team
            <select className={control} value={selectedTeamId} onChange={(event) => onTeamChange(Number(event.target.value))}>
              {league.teams.map((team) => <option key={team.team_id} value={team.team_id}>{team.team_name}</option>)}
            </select></label>
          <label className="grid gap-1 text-xs font-bold text-slate-500">Week
            <select className={control} value={week} onChange={(event) => onWeekChange(Number(event.target.value))}>
              {weeks.map((value) => <option key={value} value={value}>Week {value}</option>)}
            </select></label>
          <button type="button" disabled={loading} onClick={() => void load()} className="h-11 self-end rounded-xl bg-emerald-600 px-5 text-sm font-black text-white disabled:opacity-50">{loading ? 'Optimizing...' : 'Optimize again'}</button>
        </div>
      </div>
      <label className="mt-5 flex cursor-pointer items-center gap-3 rounded-xl border border-slate-200 p-4">
        <input type="checkbox" checked={includeFreeAgents} onChange={(event) => setIncludeFreeAgents(event.target.checked)} className="size-5 accent-emerald-600" />
        <span><span className="block text-sm font-bold">Include free agents</span>
          <span className="mt-1 block text-xs text-slate-500">{includeFreeAgents ? 'Compare your roster with available players and waiver options.' : 'Only use players already on this team.'}</span></span>
      </label>
      {data && <p className="mt-3 text-xs text-slate-500">Checked {new Date(data.generated_at).toLocaleString()}. Recommendations do not change your ESPN roster.</p>}
    </section>

    {loading && <p role="status" className={`${panel} text-center text-sm text-slate-500`}>Checking your lineup{includeFreeAgents ? ' and the available-player pool' : ''}...</p>}
    {data && <>
      <div className="grid gap-3 sm:grid-cols-3">
        {([['Current projected points', data.current_points], ['Optimized projected points', data.optimized_points], ['Projected improvement', data.improvement]] as const).map(([label, value]) =>
          <div key={label} className={panel}><p className="text-xs font-bold text-slate-500">{label}</p><p className="mt-2 text-3xl font-black tabular-nums">{label === 'Projected improvement' && value !== null && value > 0 ? '+' : ''}{points(value)} <span className="text-sm font-bold text-slate-400">pts</span></p></div>)}
      </div>
      <RecommendedChanges data={data} />
      <details className={panel}>
        <summary className="cursor-pointer font-black">Did the optimizer’s advice pay off?</summary>
        <p className="mt-3 text-sm text-slate-500">The latest 20 distinct recommendations for this team and season. Each compares the original projected gain with the points you would have gained or lost by making all the suggested changes.</p>
        {!!data.outcomes?.length && <AdviceBreakdown outcomes={data.outcomes} />}
        {data.outcomes?.length ? <ul className="mt-2 divide-y divide-slate-200 dark:divide-slate-700">
          {data.outcomes.map(row => <li key={JSON.stringify([row.week, row.starts, row.benches])} className="py-3 text-sm">
            <p className="font-bold">Week {row.week} · Projected {row.projected === null ? '—' : signedPoints(row.projected)} · {row.actual === null ? 'Awaiting final points' : `Actual ${signedPoints(row.actual)}`}</p>
            {!!row.starts.length && <p>Start {row.starts.join(', ')}</p>}
            {!!row.benches.length && <p>Bench {row.benches.join(', ')}</p>}
          </li>)}
        </ul> : <p className="mt-3 text-sm">{data.outcomes == null ? 'Recommendation history unavailable.' : 'No pregame changes recorded yet.'}</p>}
      </details>
      <RosterTable title="Recommended starting lineup" subtitle={`Starting slots for Week ${week}`}
        count={data.lineup.filter((entry) => entry.player).length} scoreLabel="Projected pts">
        {data.lineup.map((entry, index) => <OptimizerRow key={`${entry.slot}:${index}`} slot={entry.slot} player={entry.player}
          status={entry.locked ? 'Locked' : entry.action === 'keep' ? 'Keep in lineup' : entry.action === 'add' ? 'Add and start' :
            entry.action === 'move' ? `Move from ${slotLabel(entry.player?.current_slot ?? null)}` : entry.action === 'start' ? 'Start from bench' : 'No eligible player'} />)}
      </RosterTable>
      <RosterTable title="Recommended bench" subtitle="Rostered players outside the optimized starting lineup" count={data.bench.length} scoreLabel="Projected pts">
        {data.bench.length ? data.bench.map((player) => <OptimizerRow key={player.espn_id} slot="BE" player={player}
          status={data.changes.some((change) => change.action === 'bench' && change.player.espn_id === player.espn_id) ? 'Bench' : 'Keep on bench'} />)
          : <p className="p-5 text-sm text-slate-500">No bench players in this recommendation.</p>}
      </RosterTable>
      <section className={panel}><h2 className="text-sm font-black">Lineup notes</h2><ul className="mt-2 space-y-2 text-xs leading-5 text-slate-500">{data.notes.map((note) => <li key={note}>{note}</li>)}</ul></section>
    </>}
  </div>
}
