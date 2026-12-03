import type { GameContext, LivePlayerScore, RosterProjection } from '../types/api'

const teamAliases: Record<string, string> = { WSH: 'WAS', LAR: 'LA' }

function conditionIcon(indoor: boolean | null | undefined, weather: string, wind?: number | null) {
  if (indoor) return '🏟️'
  if (/thunder|lightning/i.test(weather)) return '⛈️'
  if (/snow|flurr|sleet|freezing rain|wintry|blizzard|ice pellet/i.test(weather)) return '❄️'
  if (/rain|shower|drizzle/i.test(weather)) return '🌧️'
  if ((wind != null && wind >= 15) || /windy|breezy|gust/i.test(weather)) return '🌬️'
  if (/fog|mist|haze/i.test(weather)) return '🌫️'
  if (/cloud|overcast/i.test(weather)) return '☁️'
  if (/sunny|sunshine/i.test(weather)) return '☀️'
  if (indoor === false || weather) return '🌳'
  return null
}

export function gameMatchup(
  player: Pick<RosterProjection, 'team' | 'opponent_team' | 'is_on_bye' | 'game_context'>,
  live?: Pick<LivePlayerScore, 'game_context' | 'game_state'>,
) {
  const team = player.team ?? '—'
  if (live?.game_state === 'bye' || (player.is_on_bye && !live?.game_context)) {
    return { label: `${team} · BYE`, icon: null, description: '' }
  }
  const latest = live?.game_context
  let scheduled: GameContext | null | undefined = player.game_context
  if (latest && (latest.home_team !== scheduled?.home_team || latest.away_team !== scheduled?.away_team)) {
    scheduled = undefined
  }
  const game = latest ?? scheduled
  if (!game) {
    return { label: player.opponent_team ? `${team} vs ${player.opponent_team}` : team, icon: null, description: '' }
  }

  const neutral = latest?.neutral_site ?? scheduled?.neutral_site
  const isHomeTeam = (teamAliases[team] ?? team) === game.home_team
  const label = isHomeTeam
    ? `${game.home_team} vs ${game.away_team}`
    : `${game.away_team} ${neutral ? 'vs' : '@'} ${game.home_team}`
  // A game-specific roof setting takes precedence over the stadium's usual configuration.
  const indoor = scheduled?.indoor ?? latest?.indoor
  const venue = latest?.venue ?? scheduled?.venue
  const weather = latest?.weather ?? scheduled?.weather ?? ''
  const temp = latest?.temperature_f ?? scheduled?.temperature_f
  const wind = latest?.wind_mph ?? scheduled?.wind_mph
  const icon = conditionIcon(indoor, weather, wind) ?? (venue || neutral ? '📍' : null)
  const details = [venue, neutral ? 'Neutral site' : null, indoor ? 'Indoors' : indoor === false ? 'Outdoors' : null]
  if (!indoor) details.push(weather, temp != null ? `${temp}°F` : null, wind != null ? `Wind ${wind} mph` : null)
  return { label, icon, description: details.filter(Boolean).join(' · ') }
}
