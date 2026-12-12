import { type CSSProperties, useCallback, useEffect, useRef, useState } from 'react'
import { PlayerGame, RosterPosition, TeamAvatar } from './RosterLayout'
import { ProjectionFreshness } from './ProjectionFreshness'
import { MatchupTimeline } from './MatchupTimeline'
import { viewCache, viewKey } from '../lib/viewCache'
import { PlayerScore, LiveScoreNote } from './PlayerScore'
import { useLiveScores } from '../lib/useLiveScores'
import { useScoringPlays } from '../lib/useScoringPlays'
import { matchupPlays } from '../lib/matchupPlays'
import { currentRosterPoints, isMatchupStarter, liveWinChance, scoreDisplay, teamScoreDisplay } from '../lib/scoreDisplay'
import { lineupChanged, matchupOptions } from '../lib/matchupOptions'

import {
  getLocalMatchup,
  getMatchup,
  getScoreboard,
} from '../lib/api'
import type {
  ESPNLeague,
  ESPNTeamSummary,
  MatchupResponse,
  RosterProjection,
  TeamProjectionResponse,
  LivePlayerScore,
  ScoreboardResponse,
} from '../types/api'

type MatchupViewProps = {
  league: ESPNLeague
  connectionMode: 'public' | 'local'
  selectedTeamId: number
  week: number
  onTeamChange: (teamId: number) => void
  onWeekChange: (week: number) => void
}

const weeks = Array.from({ length: 18 }, (_, index) => index + 1)

const starterSlotOrder = [
  'QB',
  'RB',
  'WR',
  'TE',
  'RB/WR/TE',
  'RB/WR',
  'WR/TE',
  'FLEX',
  'OP',
  'D/ST',
  'K',
]

function displayLineupSlot(slot: string): string {
  if (['RB/WR/TE', 'RB/WR', 'WR/TE'].includes(slot)) {
    return 'FLEX'
  }

  return slot
}

function sortStarters(players: RosterProjection[]): RosterProjection[] {
  return [...players].sort((left, right) => {
    const leftIndex = starterSlotOrder.indexOf(left.lineup_slot)
    const rightIndex = starterSlotOrder.indexOf(right.lineup_slot)

    return (
      (leftIndex < 0 ? 99 : leftIndex)
      - (rightIndex < 0 ? 99 : rightIndex)
    )
  })
}

const points = (value: number | null | undefined) => value?.toFixed(1) ?? '—'
const percent = (value: number | null | undefined) => value == null ? '—' : `${value.toFixed(1)}%`
const oddsChange = (live: number | undefined, pregame: number | null) => {
  if (live == null || pregame == null) return '—'
  const change = Math.round((live - pregame) * 10) / 10
  return `${change > 0 ? '+' : ''}${change.toFixed(1)} pp`
}

function ComparisonRow({ label, away, home, emphasis = false }: {
  label: string; away: string; home: string; emphasis?: boolean
}) {
  return <tr className="border-t border-slate-100">
    <td className={`py-2.5 pl-4 text-left font-bold tabular-nums sm:pl-7 ${emphasis ? 'text-lg text-emerald-700 dark:text-emerald-300' : ''}`}>{away}</td>
    <th scope="row" className="px-1 text-center text-xs font-semibold text-slate-500">{label}</th>
    <td className={`py-2.5 pr-4 text-right font-bold tabular-nums sm:pr-7 ${emphasis ? 'text-lg text-emerald-700 dark:text-emerald-300' : ''}`}>{home}</td>
  </tr>
}

function MatchupPlayer({ player, live }: { player: RosterProjection; live?: LivePlayerScore }) {
  const showInjury = player.availability !== 'healthy'
  const fallbackLabel = player.projection_method === 'recent_average'
    ? `${player.history_games ?? 0}-game avg`
    : player.projection_method === 'position_average'
      ? 'Position avg'
      : null
  const injuryContextLabel = (
    player.injury_context_used
    && player.unavailable_teammates > 0
  )
    ? `${player.unavailable_teammates} teammate out`
    : null

  return (
    <div className="grid min-h-28 grid-cols-[auto_minmax(0,1fr)_5.5rem] items-center gap-2 border-t border-slate-100 px-3 py-3 sm:min-h-25 sm:grid-cols-[auto_minmax(0,1fr)_7rem] sm:gap-3 sm:px-5">
      <div className="flex flex-col items-center gap-1">
        <RosterPosition position={player.position} showOnMobile />
        {displayLineupSlot(player.lineup_slot).replace('D/ST', 'DST') !== player.position.replace('D/ST', 'DST') &&
          <span className="text-[10px] font-bold text-slate-500">{displayLineupSlot(player.lineup_slot)}</span>}
      </div>
      <div className="min-w-0">
        <p className="break-words text-sm font-extrabold leading-snug text-slate-950">
          {player.player_name}
          {!showInjury && player.roster_designation === 'Starting kicker' && (
            <span className="ml-2 inline-flex rounded bg-emerald-100 px-1.5 py-0.5 align-middle text-[9px] font-black uppercase text-emerald-800 dark:bg-emerald-950 dark:text-emerald-200">Starting kicker</span>
          )}
          {player.is_on_bye && (
            <span className="ml-2 inline-flex rounded bg-sky-100 px-1.5 py-0.5 align-middle text-[9px] font-black uppercase tracking-wide text-sky-800 dark:bg-sky-950 dark:text-sky-200">
              BYE
            </span>
          )}
          {showInjury && (
            <span
              title={player.injury_type ?? player.adjustment_reason ?? undefined}
              className={`ml-2 inline-flex rounded px-1.5 py-0.5 align-middle text-[9px] font-black uppercase tracking-wide ${
                player.availability === 'unavailable'
                  ? 'bg-rose-100 text-rose-800 dark:bg-rose-950 dark:text-rose-200'
                  : player.availability === 'doubtful'
                    ? 'bg-orange-100 text-orange-800 dark:bg-orange-950 dark:text-orange-200'
                    : 'bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-200'
              }`}
            >
              {player.roster_designation ?? player.injury_status ?? 'Injury'}
            </span>
          )}
          {fallbackLabel && (
            <span
              title={
                player.projection_method === 'recent_average'
                  ? 'Limited-history fallback projection'
                  : 'No-history position-average projection'
              }
              className="ml-2 inline-flex rounded bg-amber-100 px-1.5 py-0.5 align-middle text-[9px] font-black uppercase tracking-wide text-amber-800 dark:bg-amber-950 dark:text-amber-200"
            >
              {fallbackLabel}
            </span>
          )}
          {injuryContextLabel && (
            <span
              title="The model included unavailable-teammate opportunity context."
              className="ml-2 inline-flex rounded bg-sky-100 px-1.5 py-0.5 align-middle text-[9px] font-black uppercase tracking-wide text-sky-800 dark:bg-sky-950 dark:text-sky-200"
            >
              {injuryContextLabel}
            </span>
          )}
        </p>
        <PlayerGame player={player} live={live} />
      </div>
      <PlayerScore player={player} live={live} showLiveProjection />
    </div>
  )
}

function emptyRosterRows(count: number) {
  return Array.from({ length: count }, (_, index) => (
    <div key={index} aria-hidden="true" className="hidden min-h-25 border-t border-slate-100 lg:block" />
  ))
}

function MatchupRoster({
  projection,
  team,
  connectionMode,
  liveScores,
  starterPoints,
  starterRows,
  benchRows,
  benchesOpen,
  benchControls,
  onToggleBenches,
}: {
  projection: TeamProjectionResponse
  team: ESPNTeamSummary | undefined
  connectionMode: 'public' | 'local'
  liveScores: Map<number, LivePlayerScore>
  starterPoints: number | null
  starterRows: number
  benchRows: number
  benchesOpen: boolean
  benchControls: string
  onToggleBenches: () => void
}) {
  const starters = sortStarters(
    projection.players.filter(
      (player) => isMatchupStarter(player.lineup_slot),
    ),
  )
  const bench = projection.players
    .filter((player) => !isMatchupStarter(player.lineup_slot))
    .sort((left, right) => {
      const leftIsIr = left.lineup_slot === 'IR' ? 1 : 0
      const rightIsIr = right.lineup_slot === 'IR' ? 1 : 0
      return leftIsIr - rightIsIr
    })
  const benchScores = bench.map((player) => scoreDisplay(player, liveScores.get(player.espn_id)))
  const benchPoints = currentRosterPoints(benchScores)
  const eligible = benchScores.filter((score) => !score.bye)
  const forecasts = eligible.flatMap((score) => score.prediction === null ? [] : [score.prediction])
  const projected = forecasts.length || !eligible.length ? forecasts.reduce((sum, value) => sum + value, 0) : null

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm lg:grid lg:grid-rows-subgrid lg:[grid-row:1/span_var(--lineup-rows)]">
      <div className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-3 border-b border-slate-200 bg-slate-50/70 p-3 sm:gap-4 sm:p-5">
        <TeamAvatar team={team} connectionMode={connectionMode} />
        <div className="min-w-0">
          <h2 className="break-words text-lg font-black leading-tight text-slate-950">
            {projection.team_name}
          </h2>
          <p className="mt-1 text-xs font-bold uppercase tracking-wider text-slate-400">
            Starting lineup · {starters.length} {starters.length === 1 ? 'player' : 'players'}
          </p>
        </div>
        <div className="text-right">
          <p className="text-[10px] font-bold uppercase tracking-wide text-slate-500">Starter total</p>
          <p className="text-2xl font-black tabular-nums text-emerald-700 dark:text-emerald-300">{points(starterPoints)}</p>
        </div>
      </div>
      {starters.map((player) => (
        <MatchupPlayer key={player.espn_id} player={player} live={liveScores.get(player.espn_id)} />
      ))}
      {emptyRosterRows(starterRows - starters.length)}

      <button type="button" aria-expanded={benchesOpen} aria-controls={benchControls}
        onClick={onToggleBenches} className="flex w-full items-center justify-between gap-2 border-t border-slate-200 bg-slate-50/70 px-4 py-3 text-xs font-bold text-slate-600 focus-visible:outline-emerald-500">
        <span>Bench · {bench.length} {bench.length === 1 ? 'player' : 'players'}</span>
        <span>{benchesOpen ? 'Hide both benches' : 'Show both benches'}</span>
      </button>
      <div id={`matchup-bench-${projection.team_id}`} hidden={!benchesOpen}
        className={benchesOpen ? 'lg:grid lg:grid-rows-subgrid lg:[grid-row:span_var(--bench-section-rows)]' : undefined}>
        {bench.map((player) => (
          <MatchupPlayer key={player.espn_id} player={player} live={liveScores.get(player.espn_id)} />
        ))}
        {emptyRosterRows(benchRows - bench.length)}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-200 bg-slate-50/70 px-4 py-4 sm:px-5">
          <h3 className="text-sm font-extrabold text-slate-950">Bench total</h3>
          <dl className="flex items-end gap-5 text-right tabular-nums">
            <div>
              <dt className="text-xs font-semibold text-slate-500">AI pregame{forecasts.length < eligible.length && ` · ${forecasts.length}/${eligible.length}`}</dt>
              <dd className="font-bold text-slate-600">{points(projected)}</dd>
            </div>
            <div>
              <dt className="text-xs font-semibold text-slate-500">Points scored</dt>
              <dd className="text-xl font-black text-emerald-700 dark:text-emerald-300">{points(benchPoints)}</dd>
            </div>
          </dl>
        </div>
      </div>
    </section>
  )
}

export function MatchupView({
  league,
  connectionMode,
  selectedTeamId,
  week,
  onTeamChange,
  onWeekChange,
}: MatchupViewProps) {
  const cacheKey = viewKey('matchup', connectionMode, league.league_id, league.season, week, selectedTeamId)
  const [matchup, setMatchup] = useState<MatchupResponse | null>(() => viewCache.read(cacheKey))
  const [isLoading, setIsLoading] = useState(false)
  const [benchesOpen, setBenchesOpen] = useState(true)
  const toggleBenches = () => setBenchesOpen((open) => !open)
  const benchControls = matchup ? `matchup-bench-${matchup.away.team_id} matchup-bench-${matchup.home.team_id}` : ''
  const [error, setError] = useState<string | null>(null)
  const requestVersion = useRef(0)
  const requestPending = useRef(false)
  const lastPoll = useRef<ScoreboardResponse | null>(null)
  const [isRefreshingData, setIsRefreshingData] = useState(false)
  const [scoreboardState, setScoreboardState] = useState<{
    key: string; data: ScoreboardResponse | null; error: string | null
  } | null>(null)
  const scoreboardKey = JSON.stringify([connectionMode, league.league_id, league.season, week, selectedTeamId])
  const currentScoreboard = scoreboardState?.key === scoreboardKey ? scoreboardState : null

  useEffect(() => {
    let cancelled = false
    let pending = false
    async function update() {
      if (pending || document.hidden) return
      pending = true
      try {
        const data = await getScoreboard({ league_id: league.league_id, season: league.season, week }, connectionMode, selectedTeamId)
        if (!cancelled) setScoreboardState({ key: scoreboardKey, data, error: null })
      } catch (caught) {
        if (!cancelled) setScoreboardState((previous) => ({
          key: scoreboardKey,
          data: previous?.key === scoreboardKey ? previous.data : null,
          error: caught instanceof Error ? caught.message : 'Scoreboard could not be updated.',
        }))
      } finally {
        pending = false
      }
    }
    void update()
    const timer = window.setInterval(() => { void update() }, 30_000)
    const visible = () => { if (!document.hidden) void update() }
    document.addEventListener('visibilitychange', visible)
    return () => {
      cancelled = true
      window.clearInterval(timer)
      document.removeEventListener('visibilitychange', visible)
    }
  }, [connectionMode, league.league_id, league.season, week, selectedTeamId, scoreboardKey])

  const loadMatchup = useCallback(async (refresh = false, background = false) => {
    const version = ++requestVersion.current
    requestPending.current = true
    const saved = refresh ? null : viewCache.read<MatchupResponse>(cacheKey)
    if (!background) {
      if (!refresh) setMatchup(saved)
      setIsRefreshingData(refresh)
      setIsLoading(true)
      setError(null)
    }

    try {
      const result = connectionMode === 'local'
        ? await getLocalMatchup({ team_id: selectedTeamId, week, refresh })
        : await getMatchup({
            league_id: league.league_id,
            season: league.season,
            team_id: selectedTeamId,
            week,
            refresh,
          })
      if (version !== requestVersion.current) return
      if (refresh) viewCache.clear()
      viewCache.write(cacheKey, result)
      setMatchup(result)
      setError(null)
    } catch (caughtError) {
      if (version !== requestVersion.current) return
      if (!refresh && !saved && !background) setMatchup(null)
      setError(
        caughtError instanceof Error
          ? caughtError.message
          : 'The matchup could not be loaded.',
      )
    } finally {
      if (version === requestVersion.current) {
        requestPending.current = false
        setIsLoading(false)
      }
    }
  }, [cacheKey, connectionMode, league.league_id, league.season, selectedTeamId, week])

  useEffect(() => {
    const timer = window.setTimeout(() => { void loadMatchup() }, 0)
    return () => {
      window.clearTimeout(timer)
      requestVersion.current += 1
      requestPending.current = false
    }
  }, [loadMatchup])

  const live = useLiveScores(league.league_id, league.season, week, connectionMode,
    matchup?.week === week ? [...matchup.home.players, ...matchup.away.players] : [])
  const selectedGame = currentScoreboard?.data?.week === matchup?.week
    ? currentScoreboard?.data?.scoreboard.find((entry) => entry.home_team_id === matchup?.home.team_id
      && entry.away_team_id === matchup?.away.team_id) : undefined
  const game = currentScoreboard?.error ? undefined : selectedGame
  const poll = currentScoreboard?.data
  useEffect(() => {
    if (!poll || lastPoll.current === poll) return
    lastPoll.current = poll
    if (requestPending.current || document.hidden || !matchup || !game || matchup.week !== week
      || matchup.league_id !== league.league_id || matchup.season !== league.season
      || (game.home_team_id !== selectedTeamId && game.away_team_id !== selectedTeamId)) return
    if (!lineupChanged(matchup, game)) return
    const timer = window.setTimeout(() => {
      if (!requestPending.current && !document.hidden) void loadMatchup(false, true)
    }, 0)
    return () => window.clearTimeout(timer)
  }, [poll, game, matchup, week, league.league_id, league.season, selectedTeamId, loadMatchup])
  const home = teamScoreDisplay(matchup?.home.players ?? [], live.scores, matchup?.starter_variances, game?.home_score)
  const away = teamScoreDisplay(matchup?.away.players ?? [], live.scores, matchup?.starter_variances, game?.away_score)
  const inPlay = home.started || away.started
  const finished = home.final && away.final
  const activeStarters = (matchup?.week === week ? [...matchup.home.players, ...matchup.away.players] : [])
    .filter(p => isMatchupStarter(p.lineup_slot) && ['live', 'final'].includes(live.scores.get(p.espn_id)?.game_state ?? ''))
  const activeTeams = activeStarters.flatMap(p => p.team && /^[A-Z]{2,3}$/.test(p.team) ? [p.team] : [])
  const scoring = useScoringPlays(league.season, week, activeTeams, finished)
  const odds = liveWinChance(home, away)
  const scoreboardTime = game ? currentScoreboard?.data?.checked_at : undefined
  const liveTime = live.data?.checked_at
  const timelineUpdate = odds && liveTime && !live.error && home.currentPoints !== null && away.currentPoints !== null
    ? { checked_at: scoreboardTime && Date.parse(scoreboardTime) > Date.parse(liveTime) ? scoreboardTime : liveTime,
        home_score: home.currentPoints, away_score: away.currentPoints, home_pct: odds.home, away_pct: odds.away,
        home_projected_final: home.projectedFinal, away_projected_final: away.projectedFinal,
        final: finished, scoring_basis: 'espn_league_v1' }
    : undefined
  const snapshot = matchup?.pregame_snapshot
  const homePregamePct = snapshot?.home_win_pct ?? matchup?.home_win_pct ?? null
  const awayPregamePct = snapshot?.away_win_pct ?? matchup?.away_win_pct ?? null
  const homeBar = inPlay ? odds?.home : homePregamePct
  const awayBar = inPlay ? odds?.away : awayPregamePct

  const homeTeam = league.teams.find(
    (team) => team.team_id === matchup?.home.team_id,
  )
  const awayTeam = league.teams.find(
    (team) => team.team_id === matchup?.away.team_id,
  )
  const options = matchupOptions(
    league.teams,
    week,
    currentScoreboard?.data?.opponents_by_team
      ?? (matchup?.week === week ? matchup.opponents_by_team : undefined),
  )
  const selectedMatchup = options.find(
    (option) => option.teamId === selectedTeamId || option.opponentId === selectedTeamId,
  )
  const scoreboardGames = currentScoreboard?.data?.scoreboard ?? []
  const lineups = matchup ? [matchup.away, matchup.home] : []
  const starterCounts = lineups.map(({ players }) => players.filter((p) => isMatchupStarter(p.lineup_slot)).length)
  const starterRows = Math.max(0, ...starterCounts)
  const benchRows = Math.max(0, ...lineups.map(({ players }, i) => players.length - starterCounts[i]))

  return (
    <>
      {(error || currentScoreboard?.error || live.error) && <div className="sticky top-3 z-30 mb-5 space-y-2">
        {live.error && <div role="alert" className="rounded-2xl border border-amber-200 bg-amber-50 px-5 pb-3 pt-1 shadow-lg dark:border-amber-900 dark:bg-amber-950"><LiveScoreNote data={live.data} error={live.error} /></div>}
        {error && <div role="alert" className="rounded-2xl border border-rose-200 bg-rose-50 px-5 py-4 text-sm text-rose-800 shadow-lg">
          {error}
          {matchup && <span> Showing previous results.</span>}
          <button type="button" disabled={isLoading} onClick={() => void loadMatchup(true)} className="ml-3 font-bold underline">Retry</button>
        </div>}
        {currentScoreboard?.error && <p role="alert" className="rounded-2xl border border-amber-200 bg-amber-50 px-5 py-4 text-sm text-amber-800 shadow-lg dark:border-amber-900 dark:bg-amber-950 dark:text-amber-200">
          {currentScoreboard.error} {currentScoreboard.data ? 'Showing last received scores; they may be stale.' : 'League scores are unavailable.'}
        </p>}
      </div>}
      <section className="rounded-3xl border border-slate-200 bg-white p-5 shadow-sm sm:p-7">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div>
            <p className="text-xs font-black uppercase tracking-[0.14em] text-emerald-700 dark:text-emerald-300">
              {league.season} season · {league.league_name}
            </p>
            <h1 className="mt-2 text-3xl font-black tracking-tight text-slate-950">
              Week {week} matchup
            </h1>
            {matchup?.week === week && matchup.matchup_weeks && matchup.matchup_weeks.length > 1 && (
              <p className="mt-2 text-sm text-slate-500">
                This matchup spans Weeks {matchup.matchup_weeks.join(' and ')}.
                Scores, projections and win chances cover Week {week} only.
              </p>
            )}
          </div>

          <div className="grid min-w-0 grid-cols-2 items-end gap-3 sm:grid-cols-[minmax(0,1fr)_7rem_auto] lg:w-3/5">
            <label className="col-span-2 min-w-0 sm:col-span-1">
              <span className="mb-1.5 block text-xs font-bold text-slate-500">Fantasy matchup</span>
              <select
                value={selectedMatchup?.teamId ?? selectedTeamId}
                disabled={isLoading}
                onChange={(event) => onTeamChange(Number(event.target.value))}
                aria-label="Fantasy matchup"
                title={selectedMatchup?.label}
                className="h-11 w-full min-w-0 rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-bold outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/40"
              >
                {options.map((option) => (
                  <option key={option.teamId} value={option.teamId} disabled={option.disabled}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="min-w-0">
              <span className="mb-1.5 block text-xs font-bold text-slate-500">NFL week</span>
              <select
                value={week}
                disabled={isLoading}
                onChange={(event) => onWeekChange(Number(event.target.value))}
                aria-label="NFL week"
                className="h-11 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 text-sm font-bold outline-none focus:border-emerald-500 focus:ring-2 focus:ring-emerald-500/40"
              >
                {weeks.map((weekNumber) => (
                  <option key={weekNumber} value={weekNumber}>
                    Week {weekNumber}
                  </option>
                ))}
              </select>
            </label>
            <button
              type="button"
              onClick={() => void loadMatchup(true)}
              disabled={isLoading}
              className="h-11 rounded-xl bg-emerald-600 px-5 text-sm font-black text-white hover:bg-emerald-500 disabled:opacity-60"
            >
              {isLoading ? 'Loading…' : 'Refresh'}
            </button>
          </div>
        </div>
        {isLoading && (
          <p role="status" className="mt-3 text-sm text-slate-500">
            {matchup
              ? isRefreshingData
                ? 'Refreshing NFL data and both lineups. Previous results remain visible.'
                : 'Checking for matchup updates. Showing saved results.'
              : 'Loading both lineups. The first request can take longer while data and models load.'}
          </p>
        )}
      </section>

      {isLoading && !matchup && (
        <div className="mt-5 rounded-2xl border border-slate-200 bg-white px-6 py-16 text-center">
          <div className="mx-auto size-8 animate-spin rounded-full border-4 border-slate-200 border-t-emerald-600" />
          <p className="mt-4 text-sm font-bold text-slate-600">Projecting both lineups…</p>
        </div>
      )}

      {matchup && (
        <>
          <section aria-label="Matchup score and projections" className="mt-5 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
            <div className="relative grid grid-cols-2 divide-x divide-white/10 bg-slate-900 text-white">
              {([{ team: awayTeam, name: matchup.away.team_name, score: away, pregame: snapshot?.away_points ?? away.prediction, side: 'Away' },
                { team: homeTeam, name: matchup.home.team_name, score: home, pregame: snapshot?.home_points ?? home.prediction, side: 'Home' }] as const).map(({ team, name, score, pregame, side }) => (
                <div key={side} className={`flex min-w-0 flex-col gap-3 px-4 py-5 sm:px-7 sm:py-6 ${side === 'Home' ? 'items-end text-right' : 'items-start'}`}>
                  <div className={`flex min-w-0 max-w-full flex-col gap-2 sm:items-center sm:gap-3 ${side === 'Home' ? 'items-end sm:flex-row-reverse' : 'items-start sm:flex-row'}`}>
                    <div className="shrink-0"><TeamAvatar team={team} connectionMode={connectionMode} /></div>
                    <div className="min-w-0">
                      <p className="text-[10px] font-black uppercase tracking-widest text-slate-300">{side}</p>
                      <h2 className="break-words text-base font-black leading-tight tracking-tight sm:text-xl">{name}</h2>
                    </div>
                  </div>
                  <div className="mt-auto">
                    <p className="text-4xl font-black tracking-tight text-lime-300 tabular-nums sm:text-5xl">{points(inPlay ? score.actual : pregame)}</p>
                    <p className="mt-1 text-xs font-bold text-slate-300">{inPlay ? score.final ? 'Final · ESPN' : score.started ? 'Live · ESPN' : 'Yet to play' : 'AI pregame projection'}</p>
                    <p className="mt-2 text-xs leading-5 text-slate-200" aria-label="Starter status">
                      {[`${score.counts.playing} playing`, `${score.counts.upcoming} yet to play`, `${score.counts.final} final`,
                        score.counts.bye && `${score.counts.bye} on bye`, score.counts.out && `${score.counts.out} out`,
                        score.counts.postponed && `${score.counts.postponed} postponed`,
                        score.counts.unknown && `${score.counts.unknown} status unknown`].filter(Boolean).join(' · ')}
                    </p>
                    {!inPlay && pregame == null && score.missingForecasts.length > 0 && (
                      <ul className="mt-1 text-xs text-amber-200">{score.missingDetails.map(detail => <li key={detail}>{detail}</li>)}</ul>
                    )}
                  </div>
                </div>
              ))}
            </div>
            <table className="w-full table-fixed text-sm">
              <caption className="sr-only">Matchup comparison</caption>
              <thead className="sr-only"><tr><th scope="col">{matchup.away.team_name}</th><th scope="col">Metric</th><th scope="col">{matchup.home.team_name}</th></tr></thead>
              <tbody>
                {inPlay && !finished && <ComparisonRow label="AI projected final" away={points(away.projectedFinal)} home={points(home.projectedFinal)} emphasis />}
                {finished && odds && <ComparisonRow label="Result" away={odds.tied ? 'Tied' : odds.away === 100 ? 'Won' : 'Lost'} home={odds.tied ? 'Tied' : odds.home === 100 ? 'Won' : 'Lost'} emphasis />}
                {!finished && <ComparisonRow label={inPlay ? 'Live win chance' : 'Pregame win chance'} away={percent(awayBar)} home={percent(homeBar)} emphasis />}
                {homeBar != null && awayBar != null && !finished && <tr><td colSpan={3} className="px-4 pb-3 sm:px-7">
                  <div className="flex h-2 overflow-hidden rounded-full bg-slate-200" role="img"
                    aria-label={`${inPlay ? 'Live' : 'Pregame'} win chance: ${matchup.away.team_name} ${awayBar}%, ${matchup.home.team_name} ${homeBar}%`}>
                    <div className="bg-emerald-500" style={{ width: `${awayBar}%` }} />
                    <div className="bg-slate-400" style={{ width: `${homeBar}%` }} />
                  </div>
                </td></tr>}
                {inPlay && !finished && odds && snapshot?.scoring_basis !== 'app' && <ComparisonRow label="Change since pregame" away={oddsChange(odds.away, awayPregamePct)} home={oddsChange(odds.home, homePregamePct)} />}
                {inPlay && <ComparisonRow label="AI pregame projection" away={points(snapshot?.away_points ?? away.prediction)} home={points(snapshot?.home_points ?? home.prediction)} />}
                {(inPlay || finished) && <ComparisonRow label="Pregame win chance" away={percent(awayPregamePct)} home={percent(homePregamePct)} />}
              </tbody>
            </table>
            <div className="border-t border-slate-100 px-4 py-3 text-xs leading-5 text-slate-500 sm:px-7">
              {inPlay && !snapshot && <p>Pregame figures use the current starters. No full matchup snapshot was saved before kickoff.</p>}
              {snapshot?.scoring_basis === 'app' && <p>The saved pregame totals and odds for this matchup used the original app scoring.</p>}
              {inPlay && !finished && !odds && <p>Waiting for complete starter forecasts, scores and game clocks to calculate live odds.</p>}
              <details>
                <summary className="cursor-pointer font-semibold focus-visible:outline-emerald-500">Projection details and update times</summary>
                <p className="mt-2">Projected finals combine ESPN points earned and the share of the AI forecast left on the game clock. D/ST blends the two because defensive bonuses can fall during play. Win chance uses each starter’s scoring variability and time remaining.</p>
                {week < league.current_week
                  ? <p>Week {week} lineups from ESPN · Saved pregame forecasts only</p>
                  : <ProjectionFreshness generatedAt={matchup.home.generated_at} />}
                {!live.error && <LiveScoreNote data={live.data} error={null} />}
              </details>
            </div>
          </section>
          <MatchupTimeline key={`${matchup.league_id}-${matchup.season}-${matchup.week}-${matchup.home.team_id}-${matchup.away.team_id}`}
            home={matchup.home.team_name} away={matchup.away.team_name} points={selectedGame?.timeline ?? matchup.timeline}
            liveUpdate={timelineUpdate}
            plays={matchupPlays(scoring?.plays ?? [], activeStarters)} incompletePlays={scoring?.incomplete}
            finished={finished} started={inPlay} pregame={snapshot} retryAt={selectedGame?.timeline_retry_at}
            checkedAt={currentScoreboard?.data?.checked_at ?? live.data?.checked_at}
            missingLiveForecasts={odds ? [] : lineups.flatMap(team => team.players.filter(player => {
              if (!isMatchupStarter(player.lineup_slot)) return false
              const score = scoreDisplay(player, live.scores.get(player.espn_id))
              return score.state === 'live' && score.prediction === null && score.pointsLeft === null
            }).map(player => player.player_name))} />
        </>
      )}
      {scoreboardGames.length > 0 && (
        <section className="mt-5" aria-labelledby="league-scoreboard-heading">
          <div className="mb-3 flex items-end justify-between gap-4">
            <div>
              <h2 id="league-scoreboard-heading" className="mt-1 text-lg font-black text-slate-950 dark:text-white">
                League scoreboard
              </h2>
            </div>
            <p className="text-xs font-semibold text-slate-500 dark:text-slate-400">ESPN scores</p>
          </div>
          <div className="grid auto-cols-[min(80%,17rem)] grid-flow-col gap-3 overflow-x-auto p-1 sm:auto-cols-auto sm:grid-flow-row sm:grid-cols-2 xl:grid-cols-4">
            {scoreboardGames.map((game) => {
              const isSelected = game.home_team_id === selectedTeamId || game.away_team_id === selectedTeamId

              return (
                <button
                  key={`${game.away_team_id}-${game.home_team_id}`}
                  type="button"
                  disabled={isLoading}
                  onClick={() => onTeamChange(game.home_team_id)}
                  aria-current={isSelected ? 'true' : undefined}
                  className={`min-w-0 rounded-2xl border p-3 text-left shadow-sm transition focus:outline-none focus:ring-4 focus:ring-emerald-100 disabled:cursor-wait dark:focus:ring-emerald-950 ${
                    isSelected
                      ? 'border-lime-400 bg-lime-50 ring-1 ring-lime-300 dark:border-lime-400 dark:bg-lime-950/40'
                      : 'border-slate-200 bg-white hover:border-emerald-300 hover:shadow-md dark:border-slate-700 dark:bg-slate-900 dark:hover:border-emerald-600'
                  }`}
                >
                  <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-2 text-sm">
                    <span className="truncate font-bold text-slate-700 dark:text-slate-200">{game.away_team_name}</span>
                    <span className="font-black tabular-nums text-slate-950 dark:text-white">{game.away_score?.toFixed(1) ?? '—'}</span>
                    <span className="truncate font-bold text-slate-700 dark:text-slate-200">{game.home_team_name}</span>
                    <span className="font-black tabular-nums text-slate-950 dark:text-white">{game.home_score?.toFixed(1) ?? '—'}</span>
                  </div>
                  <p className={`mt-3 text-[10px] font-black uppercase tracking-[0.14em] ${
                    isSelected
                      ? 'text-emerald-700 dark:text-lime-300'
                      : 'text-slate-400'
                  }`}>
                    {isSelected ? 'Selected' : 'View matchup'}
                  </p>
                </button>
              )
            })}
          </div>
        </section>
      )}

      {matchup && (
        <>
          <div className="mt-5 grid gap-5 lg:grid-cols-2 lg:gap-y-0" style={{
            '--bench-section-rows': benchRows + 1,
            '--lineup-rows': 1 + starterRows + 1 + (benchesOpen ? benchRows + 1 : 0),
          } as CSSProperties}>
            <MatchupRoster
              projection={matchup.away}
              team={awayTeam}
              connectionMode={connectionMode}
              liveScores={live.scores}
              starterPoints={away.currentPoints}
              starterRows={starterRows}
              benchRows={benchRows}
              benchesOpen={benchesOpen}
              benchControls={benchControls}
              onToggleBenches={toggleBenches}
            />
            <MatchupRoster
              projection={matchup.home}
              team={homeTeam}
              connectionMode={connectionMode}
              liveScores={live.scores}
              starterPoints={home.currentPoints}
              starterRows={starterRows}
              benchRows={benchRows}
              benchesOpen={benchesOpen}
              benchControls={benchControls}
              onToggleBenches={toggleBenches}
            />
          </div>
        </>
      )}
    </>
  )
}
