import type { ReactNode } from 'react'
import type { ESPNTeamSummary, RosterProjection, LivePlayerScore } from '../types/api'
import { gameMatchup } from '../lib/gameMatchup'
import { getTeamLogoUrl } from '../lib/api'
import type { ConnectionMode } from './LeagueDashboard'

const positionStyles: Record<string, string> = {
  QB: 'bg-violet-100 text-violet-700 dark:bg-violet-950 dark:text-violet-200',
  RB: 'bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-200',
  WR: 'bg-sky-100 text-sky-700 dark:bg-sky-950 dark:text-sky-200',
  TE: 'bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-200',
  K: 'bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-200',
  'D/ST': 'bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-100',
}

export function RosterPosition({ position, showOnMobile = false }: { position: string; showOnMobile?: boolean }) {
  const label = position === 'DST' ? 'D/ST' : position
  return <span className={`${showOnMobile ? 'inline-flex' : 'hidden sm:inline-flex'} w-11 shrink-0 justify-center rounded-lg px-2 py-1 text-xs font-black ${positionStyles[label] ?? 'bg-slate-100 text-slate-700'}`}>{label}</span>
}

const kickoffFormat = new Intl.DateTimeFormat(undefined, {
  weekday: 'short', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
})

export function KickoffTime({ player, live }: {
  player: Pick<RosterProjection, 'is_on_bye' | 'kickoff_at'>
  live?: LivePlayerScore
}) {
  const kickoff = live?.kickoff_at ?? player.kickoff_at
  if (!kickoff || player.is_on_bye || live?.game_state === 'bye') return null
  const scheduled = Date.parse(kickoff)
  if (!Number.isFinite(scheduled)) return null
  return <time className="block text-[11px] font-normal leading-4 text-slate-500" dateTime={kickoff}>{kickoffFormat.format(scheduled)}</time>
}

export function PlayerGame({ player, live, showVenue = false }: {
  player: Pick<RosterProjection, 'team' | 'opponent_team' | 'game_context' | 'is_on_bye' | 'kickoff_at'>
  live?: LivePlayerScore
  showVenue?: boolean
}) {
  const matchup = gameMatchup(player, live)
  return <div className="text-xs leading-5 text-slate-500">
    <span className="font-semibold">{matchup.label}</span>
    {matchup.icon && <span className="ml-1.5" role="img" aria-label={matchup.description} title={matchup.description}>{matchup.icon}</span>}
    <KickoffTime player={player} live={live} />
    {showVenue && !player.is_on_bye && player.game_context?.venue && <span className="block text-[11px]">{player.game_context.venue}</span>}
  </div>
}

export function TeamAvatar({
  team,
  connectionMode,
}: {
  team: ESPNTeamSummary | undefined
  connectionMode: ConnectionMode
}) {
  const logoUrl = team
    ? getTeamLogoUrl(team.team_id, team.logo_url, connectionMode)
    : null
  return (
    <div className="relative grid size-16 place-items-center overflow-hidden rounded-full bg-slate-900 text-lg font-black tracking-wider text-lime-300 ring-2 ring-white shadow-sm dark:ring-slate-700">
      <span>{team?.abbreviation?.slice(0, 3) ?? 'FF'}</span>
      {logoUrl && (
        <img
          src={logoUrl}
          alt=""
          referrerPolicy="no-referrer"
          onError={(event) => {
            event.currentTarget.style.display = 'none'
          }}
          className="absolute inset-0 size-full bg-white object-cover"
        />
      )}
    </div>
  )
}

export function RosterTable({ title, subtitle, count, scoreLabel = 'Score / AI', children }: {
  title: string; subtitle: string; count: number; scoreLabel?: string; children: ReactNode
}) {
  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm">
      <div className="flex items-end justify-between border-b border-slate-200 bg-slate-50/70 px-4 py-4 sm:px-6">
        <div>
          <h2 className="font-black tracking-tight text-slate-950">{title}</h2>
          <p className="mt-1 text-xs text-slate-500">{subtitle}</p>
        </div>
        <p className="text-xs font-bold text-slate-400">{count} {count === 1 ? 'player' : 'players'}</p>
      </div>

      <div className="hidden grid-cols-[70px_minmax(0,1fr)_150px_90px_100px] gap-3 border-b border-slate-100 px-6 py-2 text-[10px] font-black uppercase tracking-[0.14em] text-slate-400 sm:grid">
        <span>Slot</span>
        <span>Player</span>
        <span>Matchup</span>
        <span>Status</span>
        <span className="text-right">{scoreLabel}</span>
      </div>
      {children}
    </section>
  )
}
