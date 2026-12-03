import assert from 'node:assert/strict'
import { test } from 'node:test'
import { gameMatchup } from '../src/lib/gameMatchup.ts'

const game = { away_team: 'TEN', home_team: 'WAS', venue: 'Test Field', indoor: false }
const away = { team: 'TEN', opponent_team: 'WAS', game_context: game }

test('each player sees their own team first with the same game conditions', () => {
  for (const [team, label] of [['TEN', 'TEN @ WAS'], ['WAS', 'WAS vs TEN'], ['WSH', 'WAS vs TEN']]) {
    assert.deepEqual(gameMatchup({ ...away, team }, { game_context: { ...game, weather: 'Light rain', temperature_f: 42 } }), {
      label, icon: '🌧️', description: 'Test Field · Outdoors · Light rain · 42°F',
    })
  }
})

test('closed roofs suppress outdoor weather and neutral games identify the venue', () => {
  const scheduled = { ...away, game_context: { ...game, indoor: true } }
  assert.deepEqual(gameMatchup(scheduled, { game_context: { ...game, neutral_site: true, weather: 'Snow' } }), {
    label: 'TEN vs WAS', icon: '🏟️', description: 'Test Field · Neutral site · Indoors',
  })
})

test('outdoor games show the reported hazard before ordinary sky conditions', () => {
  for (const [weather, wind_mph, icon] of [
    ['Thunderstorms', 22, '⛈️'], ['Snow flurries', 20, '❄️'], ['Cloudy', 15, '🌬️'],
    ['Overcast', 0, '☁️'], [null, null, '🌳'],
  ]) {
    assert.equal(gameMatchup({ ...away, game_context: { ...game, weather, wind_mph } }).icon, icon)
  }
})

test('missing data, conflicting games, and byes never inherit an invented condition', () => {
  assert.equal(gameMatchup({ ...away, game_context: null }).label, 'TEN vs WAS')
  assert.deepEqual(gameMatchup(away, { game_state: 'bye' }), { label: 'TEN · BYE', icon: null, description: '' })
  assert.deepEqual(gameMatchup(away, { game_context: { away_team: 'SEA', home_team: 'TEN' } }), {
    label: 'TEN vs SEA', icon: null, description: '',
  })
})
