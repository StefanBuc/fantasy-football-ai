import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { lineupSwaps, summarizeAdvice } from '../src/lib/lineupSwaps.ts'

test('breakdown counts unique weekly swaps, including ties, losses and pending results', () => {
  const bench = { source: 'bench', starter: 2, replaced: 1, actual: 3 }
  const pickup = { source: 'free_agent', starter: 3, replaced: 4, actual: -2 }
  assert.deepEqual(summarizeAdvice([
    { week: 13, moves: [bench, pickup] }, { week: 13, moves: [bench] }, { week: 12 },
    { week: 14, moves: [{ ...bench, actual: 0 }, { ...pickup, actual: null }] },
  ]), { bench: { improved: 1, graded: 2, points: 3, pending: 0 },
    free_agent: { improved: 0, graded: 1, points: -2, pending: 1 } })
})

const require = createRequire(import.meta.url)
async function componentUrl(name, rosterLayout) {
  const source = await readFile(new URL(`../src/components/${name}.tsx`, import.meta.url), 'utf8')
  const compiled = ts.transpileModule(source, { compilerOptions: {
    jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2023,
  }}).outputText.replaceAll('react/jsx-runtime', pathToFileURL(require.resolve('react/jsx-runtime')).href)
    .replaceAll("from 'react'", `from '${pathToFileURL(require.resolve('react')).href}'`)
    .replaceAll('../lib/api', new URL('../src/lib/api.ts', import.meta.url).href)
    .replaceAll('../lib/lineupSwaps', new URL('../src/lib/lineupSwaps.ts', import.meta.url).href)
    .replaceAll('../lib/gameMatchup', new URL('../src/lib/gameMatchup.ts', import.meta.url).href)
    .replaceAll('./RosterLayout', rosterLayout ?? '')
  return `data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`
}
const { OptimizedPlayerName, OptimizedLineupView, RecommendedChanges } = await import(
  await componentUrl('OptimizedLineupView', await componentUrl('RosterLayout')))

test('outside players are visibly marked as Free agent, while owned players are not', () => {
  const render = (is_free_agent) => renderToStaticMarkup(createElement(OptimizedPlayerName, {
    player: { player_name: 'Recommended Player', is_free_agent },
  }))
  assert.match(render(true), /Recommended Player.*\(Free agent\)/)
  assert.ok(!render(false).includes('(Free agent)'))
})

test('optimizer initially offers a roster-only lineup and a free-agent checkbox', () => {
  const markup = renderToStaticMarkup(createElement(OptimizedLineupView, {
    league: { league_id: 1, season: 2026, teams: [{ team_id: 1, team_name: 'My team' }] },
    connectionMode: 'public', selectedTeamId: 1, week: 13,
    onTeamChange() {}, onWeekChange() {},
  }))
  assert.match(markup, /Optimized lineup/)
  assert.match(markup, /Include free agents/)
  assert.match(markup, /Only use players already on this team/)
  assert.ok(!markup.includes('checked=""'))
})

const player = (espn_id, current_slot, predicted_points) => ({
  espn_id, current_slot, predicted_points, player_name: `Player ${espn_id}`,
})

test('paired recommendations explain a FLEX move and count its gain once', () => {
  const rb = player(1, 'RB', 20), flex = player(2, 'FLEX', 18)
  const add = { ...player(3, null, 19.5), is_free_agent: true, team: 'TEN', opponent_team: 'WAS',
    kickoff_at: '2026-12-06T18:00:00Z', game_context: { away_team: 'TEN', home_team: 'WAS', indoor: false, wind_mph: 19 } }
  const data = {
    lineup: [{ slot: 'RB', action: 'add', player: add }, { slot: 'RB/WR/TE', action: 'move', player: rb }],
    changes: [{ action: 'bench', player: flex }, { action: 'move', player: rb, slot: 'RB/WR/TE' }, { action: 'add', player: add }],
  }
  const swaps = lineupSwaps(data)
  assert.deepEqual(swaps.map((s) => s.difference), [-0.5, 2])
  assert.equal(swaps.reduce((sum, s) => sum + s.difference, 0), 1.5)
  const html = renderToStaticMarkup(createElement(RecommendedChanges, { data }))
  for (const label of ['-0.5 pts', '+2.0 pts', 'Player 1 moves to FLEX', 'Bench Player 2', '(Free agent)']) assert.ok(html.includes(label), label)
  for (const label of ['TEN @ WAS', 'Wind 19 mph', '2026-12-06T18:00:00Z']) assert.ok(html.includes(label), label)
})

test('repeated slots preserve retained starters, empty slots score zero and missing scores stay unknown', () => {
  const lineup = [{ slot: 'RB', action: 'keep', player: player(1,'RB',16) },
    { slot: 'RB', action: 'start', player: player(2,'BE',10) }, { slot: 'RB', action: 'start', player: player(3,'BE',12) },
    { slot: 'K', action: 'empty', player: null }, { slot: 'WR', action: 'start', player: player(4,'BE',8) },
    { slot: 'QB', action: 'locked', locked: true, player: player(7,'QB',null) }]
  const changes = [player(5,'RB',8),player(6,'K',-2),player(8,'WR',null)].map((p) => ({ action:'bench',player:p }))
  const swaps = lineupSwaps({lineup,changes})
  assert.deepEqual(swaps.map((s) => [s.before?.espn_id,s.after?.espn_id,s.difference]),
    [[5,3,4],[undefined,2,10],[6,undefined,2],[8,4,null]])
})
