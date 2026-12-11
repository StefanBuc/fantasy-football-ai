import type { ProjectionDisplay, LivePlayerScore, RosterProjection } from '../types/api'

type PlayerScore = ProjectionDisplay & { predicted_points: number | null; is_on_bye?: boolean; position?: string;
  reason?: string | null; projection_reason?: string | null; availability?: string; opponent_team?: string | null }

export function missingProjectionReason(player: PlayerScore, started: boolean) {
  if (started) return 'No league forecast was saved before kickoff.'
  if (player.reason || player.projection_reason) return player.reason || player.projection_reason
  if (player.availability === 'unavailable') return 'Player is listed as unavailable.'
  if (player.opponent_team === null) return 'No scheduled opponent is available for this week.'
  return 'No weekly forecast was returned for this player.'
}

export function scoreDisplay(player: PlayerScore, live?: LivePlayerScore, now = Date.now()) {
  const kickoff = live?.kickoff_at ?? player.kickoff_at
  const startedByClock = !!kickoff && new Date(kickoff).getTime() <= now
  const state = live?.game_state ?? 'unknown'
  const started = ['live', 'final', 'postponed'].includes(state)
    || state === 'unknown' && startedByClock
  const frozen = live?.prediction_saved ? live : player.prediction_saved ? player : null
  const prediction = started ? frozen?.pregame_predicted_points ?? null
    : frozen?.pregame_predicted_points ?? player.predicted_points
  const bye = player.is_on_bye || state === 'bye'
  const actual = state === 'live' || state === 'final' ? live?.live_points ?? null : null
  const remaining = bye || state === 'final' ? 0 : state === 'live' ? live?.remaining_fraction ?? null
    : state === 'pregame' || (!started && kickoff && new Date(kickoff).getTime() > now) ? 1 : null
  let pointsLeft: number | null = null
  if (bye || remaining === 0) pointsLeft = 0
  else if (remaining === 1 && !started) pointsLeft = prediction
  else if (state === 'live' && prediction === null && player.roster_designation === 'Practice squad'
    && (actual === null || actual === 0)) pointsLeft = 0
  else if (state === 'live' && prediction !== null && remaining !== null) {
    // D/ST can lose provisional points-allowed bonuses already on the board.
    const defense = player.position === 'DST' || player.position === 'D/ST'
    if (!defense) pointsLeft = prediction * remaining
    else if (actual !== null) pointsLeft = (prediction - actual) * remaining
  }
  const earned = bye || !started ? 0 : actual
  const projectedFinal = earned !== null && pointsLeft !== null ? earned + pointsLeft : null
  return {
    started,
    state,
    prediction,
    actual, remaining, pointsLeft, projectedFinal,
    floor: started ? null : frozen ? frozen.floor_points ?? null : player.floor_points ?? null,
    ceiling: started ? null : frozen ? frozen.ceiling_points ?? null : player.ceiling_points ?? null,
    rangeNote: frozen?.range_note ?? player.range_note,
    bye,
  }
}

export const isMatchupStarter = (slot: string) => !['BE', 'IR', 'ER', 'Rookie', ''].includes(slot)

export function currentRosterPoints(scores: ReturnType<typeof scoreDisplay>[], officialPoints?: number | null) {
  let total = 0
  for (const score of scores) {
    if (score.bye || (!score.started && score.remaining === 1)) continue
    if (score.actual === null) return officialPoints ?? null
    total += score.actual
  }
  return total
}

export function teamScoreDisplay(players: RosterProjection[], live: Map<number, LivePlayerScore>,
  variances?: Record<number, number>, officialPoints?: number | null) {
  const starters = players.filter((player) => isMatchupStarter(player.lineup_slot))
  const scores = starters.map((player) => scoreDisplay(player, live.get(player.espn_id)))
  const counts = { playing: 0, upcoming: 0, final: 0, bye: 0, out: 0, postponed: 0, unknown: 0 }
  for (const [i, score] of scores.entries()) {
    if (score.bye) counts.bye++
    else if (score.state === 'final') counts.final++
    else if (score.state === 'postponed') counts.postponed++
    else if (starters[i].availability === 'unavailable') counts.out++
    else if (score.state === 'live') counts.playing++
    else if (score.remaining === 1) counts.upcoming++
    else counts.unknown++
  }
  const started = scores.some((score) => score.started)
  const currentPoints = started && officialPoints != null ? officialPoints : currentRosterPoints(scores)
  const actual = started ? currentPoints : null
  const earned = started ? actual : 0
  const projectedFinal = scores.length > 0 && earned !== null && scores.every((score) => score.pointsLeft !== null)
    ? earned + scores.reduce((sum, score) => sum + score.pointsLeft!, 0) : null
  let remainingVariance: number | null = 0
  for (const [index, score] of scores.entries()) {
    if (score.remaining === 0) continue
    const variance = variances?.[starters[index].espn_id]
    if (score.remaining === null || variance == null) {
      remainingVariance = null
      break
    }
    remainingVariance += score.remaining * variance
  }
  const missingForecasts = starters.filter((_, i) => !scores[i].bye && scores[i].prediction === null)
  return { started, counts, missingForecasts: missingForecasts.map(player => player.player_name),
    missingDetails: starters.flatMap((player, i) => !scores[i].bye && scores[i].prediction === null
      ? [`${player.player_name} · ${missingProjectionReason(player, scores[i].started)}`] : []),
    projectedFinal, remainingVariance,
    actual, currentPoints,
    prediction: scores.length > 0 && scores.every((score) => score.prediction !== null || score.bye)
      ? scores.reduce((sum, score) => sum + (score.bye ? 0 : score.prediction ?? 0), 0) : null,
    final: scores.length > 0 && scores.every((score) => score.state === 'final' || score.bye),
  }
}

export function liveWinChance(home: ReturnType<typeof teamScoreDisplay>, away: ReturnType<typeof teamScoreDisplay>) {
  if ((!home.started && !away.started) || home.projectedFinal === null || away.projectedFinal === null) return null
  const margin = home.projectedFinal - away.projectedFinal
  if (home.final && away.final) {
    const tied = Math.abs(margin) < 1e-8
    return { home: tied ? 0 : margin > 0 ? 100 : 0, away: tied ? 0 : margin < 0 ? 100 : 0, tied }
  }
  if (home.remainingVariance === null || away.remainingVariance === null) return null
  const variance = home.remainingVariance + away.remainingVariance
  // Normal CDF (Abramowitz–Stegun), matching the backend's independent-starter approximation.
  const z = variance > 0 ? Math.abs(margin) / Math.sqrt(variance) : Infinity
  const t = 1 / (1 + 0.2316419 * z)
  const tail = Math.exp(-z * z / 2) / Math.sqrt(2 * Math.PI) * t *
    (0.319381530 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))))
  const probability = margin === 0 ? 0.5 : margin > 0 ? 1 - tail : tail
  const homePct = Math.min(99.9, Math.max(0.1, Math.round(1000 * probability) / 10))
  return { home: homePct, away: Math.round((100 - homePct) * 10) / 10, tied: false }
}
