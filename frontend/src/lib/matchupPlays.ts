import type { RosterProjection, ScoringPlay } from '../types/api'

type Starter = Pick<RosterProjection, 'espn_id' | 'position' | 'team' | 'player_name'>

export const snapshotGapMs = 15 * 60_000

// Keep active game time proportional while giving overnight breaks limited space.
export function timelinePositions(times: number[]) {
  let elapsed = 0
  const offsets = times.map((time, i) => {
    if (i > 0) elapsed += Math.min(time - times[i - 1], snapshotGapMs)
    return elapsed
  })
  return offsets.map(offset => elapsed ? offset / elapsed : 0.5)
}

export function matchupPlays(plays: ScoringPlay[], starters: Starter[]) {
  return plays.flatMap(play => {
    const credits = starters.filter(p => play.athlete_ids?.includes(p.espn_id) ||
      (play.defense_score && p.team && p.team === play.team && ['D/ST', 'DST'].includes(p.position)))
    const extra = starters.filter(p => play.conversion_ids?.includes(p.espn_id))
    if (!credits.length && !extra.length) return []
    const names = [...new Set([...credits, ...extra].map(p => p.player_name))]
    return [{ ...play, matchup_credit: names.join(', '), conversion_only: credits.length === 0 }]
  })
}
