import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { currentRosterPoints, liveWinChance, scoreDisplay, teamScoreDisplay } from '../src/lib/scoreDisplay.ts'

const player = { predicted_points: 20, pregame_predicted_points: 18, prediction_saved: true,
  floor_points: 8, ceiling_points: 29, kickoff_at: '2026-11-08T18:00:00Z' }
const live = { espn_id: 501, game_state: 'live', live_points: 4.2, prediction_saved: true,
  pregame_predicted_points: 18, kickoff_at: player.kickoff_at, game_detail: 'Q2 3:20' }

test('progress counts distinguish starter states and exclude all reserve slots', () => {
  const states = ['live', 'pregame', 'final', 'bye', 'pregame', 'postponed', 'unknown', 'live', 'final']
  const roster = states.map((_, i) => ({ ...player, espn_id: i, kickoff_at: null,
    availability: i === 4 ? 'unavailable' : 'healthy', lineup_slot: i === 7 ? 'BE' : i === 8 ? 'IR' : 'WR' }))
  const scores = new Map(states.map((state, i) => [i, { ...live, kickoff_at: null, game_state: state }]))
  assert.deepEqual(teamScoreDisplay(roster, scores).counts,
    { playing: 1, upcoming: 1, final: 1, bye: 1, out: 1, postponed: 1, unknown: 1 })
})

test('pregame range surrounds the saved projection; live points replace it after kickoff', () => {
  const pregame = scoreDisplay(player, undefined, Date.parse('2026-11-08T17:00:00Z'))
  assert.equal(pregame.started, false)
  assert.equal(pregame.prediction, 18)
  assert.equal(pregame.floor, 8)
  assert.equal(pregame.ceiling, 29)
  const current = scoreDisplay({ ...player, predicted_points: 999 }, live)
  assert.equal(current.actual, 4.2)
  assert.equal(current.prediction, 18)
  assert.equal(current.floor, null)
})

test('missing scores and unsaved pregame forecasts stay unavailable, including a late first visit', () => {
  const current = scoreDisplay({ predicted_points: 99 }, { ...live, live_points: null,
    prediction_saved: false, pregame_predicted_points: null })
  assert.equal(current.actual, null)
  assert.equal(current.prediction, null)
  const unknown = scoreDisplay({ predicted_points: 99, kickoff_at: player.kickoff_at }, undefined,
    Date.parse('2026-11-08T19:00:00Z'))
  assert.equal(unknown.started, true)
  assert.equal(unknown.prediction, null)
})

test('zero and negative real scores remain valid and final state stays final', () => {
  assert.equal(scoreDisplay(player, { ...live, live_points: 0 }).actual, 0)
  assert.equal(scoreDisplay(player, { ...live, game_state: 'final', live_points: -3 }).actual, -3)
})

test('team totals exclude bench and do not turn missing starter scores into zero', () => {
  const roster = [{ ...player, espn_id: 501, lineup_slot: 'QB' },
    { ...player, espn_id: 502, lineup_slot: 'BE' }]
  const current = teamScoreDisplay(roster, new Map([[501, live], [502, { ...live, live_points: 100 }]]))
  assert.equal(current.actual, 4.2)
  assert.equal(current.prediction, 18)
  assert.equal(teamScoreDisplay(roster, new Map([[501, { ...live, live_points: null }]])).actual, null)
  assert.equal(teamScoreDisplay([], new Map()).prediction, null)
})

test('current totals count earned points, including negative scores, and wait for missing results', () => {
  const upcoming = scoreDisplay(player, { ...live, game_state: 'pregame' })
  const bye = scoreDisplay({ ...player, is_on_bye: true })
  const playing = scoreDisplay(player, live)
  const final = scoreDisplay(player, { ...live, game_state: 'final', live_points: -2 })
  assert.equal(currentRosterPoints([]), 0)
  assert.equal(currentRosterPoints([upcoming, bye]), 0)
  assert.equal(currentRosterPoints([playing, upcoming, bye, final]), 2.2)
  const missing = scoreDisplay(player, { ...live, live_points: null })
  assert.equal(currentRosterPoints([playing, missing]), null)
})

test('practice squad starters contribute zero pregame and genuine gaps name the missing player', () => {
  const kicker = { player_name: 'Practice squad kicker', espn_id: 1, lineup_slot: 'K', predicted_points: 0,
    availability: 'unavailable', roster_designation: 'Practice squad' }
  const starter = { player_name: 'Starter', espn_id: 2, lineup_slot: 'QB', predicted_points: 18 }
  const team = teamScoreDisplay([kicker, starter], new Map())
  assert.equal(team.prediction, 18)
  assert.deepEqual(team.missingForecasts, [])
  assert.deepEqual(teamScoreDisplay([kicker, { ...starter, predicted_points: null }], new Map()).missingForecasts, ['Starter'])
  const playing = { game_state: 'live', remaining_fraction: 0.5, live_points: null }
  assert.equal(scoreDisplay(kicker, playing).pointsLeft, 0)
  assert.equal(scoreDisplay(kicker, playing).actual, null)
  assert.equal(scoreDisplay(kicker, { ...playing, live_points: 3 }).pointsLeft, null)
})

test('rendered layout has Ceiling above the prediction and Floor below; final score above pregame', async () => {
  const source = await readFile(new URL('../src/components/PlayerScore.tsx', import.meta.url), 'utf8')
  const require = createRequire(import.meta.url)
  let compiled = ts.transpileModule(source, { compilerOptions: {
    jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2023,
  }}).outputText
  compiled = compiled.replaceAll('react/jsx-runtime', pathToFileURL(require.resolve('react/jsx-runtime')).href)
    .replaceAll('../lib/scoreDisplay', new URL('../src/lib/scoreDisplay.ts', import.meta.url).href)
  const { PlayerScore } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
  const future = { ...player, kickoff_at: '2099-11-08T18:00:00Z' }
  const pre = renderToStaticMarkup(createElement(PlayerScore, { player: future }))
  assert.ok(pre.indexOf('Ceiling') < pre.indexOf('18.0'))
  assert.ok(pre.indexOf('18.0') < pre.indexOf('Floor'))
  const final = renderToStaticMarkup(createElement(PlayerScore, { player, live: { ...live, game_state: 'final' } }))
  assert.ok(final.includes('Final'))
  assert.ok(final.indexOf('4.2') < final.indexOf('AI pregame'))
  assert.ok(!final.includes('Ceiling'))
  const midgame = renderToStaticMarkup(createElement(PlayerScore, { player, showLiveProjection: true,
    live: { ...live, remaining_fraction: .5 } }))
  for (const label of ['4.2', 'Projected final', '13.2', 'AI pregame', '18.0']) assert.ok(midgame.includes(label))
})

test('timeline bridges long recording gaps only when both snapshots use the same scoring rules', async () => {
  const source = await readFile(new URL('../src/components/MatchupTimeline.tsx', import.meta.url), 'utf8')
  const require = createRequire(import.meta.url)
  const compiled = ts.transpileModule(source, { compilerOptions: {
    jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext,
  }}).outputText.replaceAll('react/jsx-runtime', pathToFileURL(require.resolve('react/jsx-runtime')).href)
    .replace("from 'react'", `from '${pathToFileURL(require.resolve('react')).href}'`)
    .replace('../lib/matchupPlays', new URL('../src/lib/matchupPlays.ts', import.meta.url).href)
  const { MatchupTimeline } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
  const first = { checked_at: '2026-12-11T03:19:44Z', home_pct: 81.7, away_pct: 18.3, home_score: 16,
    away_score: 9, scoring_basis: 'espn_league_v1' }
  const render = (time, basis = first.scoring_basis, liveUpdate, plays) => renderToStaticMarkup(createElement(MatchupTimeline, {
    home: 'Home', away: 'Away', missingLiveForecasts: [], started: true, finished: false,
    points: [first, { ...first, checked_at: time, scoring_basis: basis, home_pct: 82, away_pct: 18 }], liveUpdate, plays,
  }))
  const gap = render('2026-12-11T03:41:11Z')
  const play = { id: '1:2', at: '2026-12-11T03:25:00Z', kind: 'field-goal', team: 'NE', period: 3, clock: '7:04', description: 'Andy Borregales 47 Yd Field Goal' }
  const markers = render('2026-12-11T03:41:11Z', first.scoring_basis, undefined, [play])
  const overnight = render('2026-12-11T03:41:11Z', first.scoring_basis,
    { ...first, checked_at: '2026-12-11T19:36:00Z' }, [play, { ...play, id: '1:3', at: '2026-12-11T03:40:00Z' }])
  assert.equal(overnight.match(/<button/g)?.length, 2)
  assert.ok(markers.includes('Andy Borregales 47 Yd Field Goal') && markers.includes('/scoring/field-goal.png') && markers.includes('Q3 7:04'))
  for (const [fields, expected] of [
    [{ kind: 'touchdown' }, '/scoring/touchdown.png'],
    [{ kind: 'touchdown', touchdown_type: 'passing' }, '/scoring/passing-touchdown.png'],
    [{ kind: 'touchdown', touchdown_type: 'rushing' }, '/scoring/rushing-touchdown.png'],
    [{ kind: 'touchdown', touchdown_type: 'rushing', conversion_only: true, conversion_points: 1 }, '/scoring/extra-point.png'],
    [{ kind: 'touchdown', conversion_only: true, conversion_points: 2 }, '+2'],
  ]) {
    assert.ok(render('2026-12-11T03:41:11Z', first.scoring_basis, undefined, [{ ...play, ...fields }]).includes(expected))
  }
  const coordinates = markers.match(/style="left:([\d.]+)%;top:([\d.]+)%"/)
  assert.ok(coordinates && Number(coordinates[1]) > 20 && Number(coordinates[1]) < 30)
  assert.ok(Number(coordinates[2]) > 21 && Number(coordinates[2]) < 22)
  const update = { ...first, checked_at: '2026-12-11T03:44:01Z', home_score: 21.3 }
  const current = render('2026-12-11T03:41:11Z', first.scoring_basis, update)
  assert.ok(current.includes('Live update') && current.includes('21.3'))
  const historical = render('2026-12-11T03:45:11Z', first.scoring_basis, update)
  assert.ok(historical.includes('Saved snapshot') && !historical.includes('21.3'))
  assert.ok(!gap.includes('stroke-dasharray'))
  assert.match(gap, /d="M6 [\d.]+ L594 24" fill="none"/)
  assert.ok(gap.includes('linearGradient') && gap.includes('▴ Home') && gap.includes('▾ Away'))
  assert.match(render('2026-12-11T03:41:11Z', 'app'), /d="M6 [\d.]+ M594 24" fill="none"/)
})

test('projected finishes use the saved forecast, official clock and actual points', () => {
  const half = { ...live, remaining_fraction: .5 }
  assert.equal(scoreDisplay(player, half).projectedFinal, 13.2)
  assert.equal(scoreDisplay({ ...player, position: 'D/ST' }, { ...half, live_points: -2 }).projectedFinal, 8)
  assert.equal(scoreDisplay(player, { ...half, live_points: 0 }).projectedFinal, 9)
  assert.equal(scoreDisplay(player, live).projectedFinal, null)
  assert.equal(scoreDisplay(player, { ...half, live_points: null }).projectedFinal, null)
  assert.equal(scoreDisplay(player, { ...half, game_state: 'postponed' }).projectedFinal, null)
})

test('live odds react to scoring and time, and settle wins and ties only with final scores', () => {
  const roster = [{ ...player, espn_id: 501, lineup_slot: 'QB' },
    { ...player, espn_id: 502, lineup_slot: 'BE' }, { ...player, espn_id: 503, lineup_slot: 'ER' }]
  const side = (overrides) => teamScoreDisplay(roster, new Map([[501, { ...live, ...overrides }]]), { 501: 64 })
  const pre = side({ game_state: 'pregame' })
  assert.equal(liveWinChance(pre, pre), null)
  const ahead = side({ live_points: 15, remaining_fraction: .5 })
  assert.equal(ahead.projectedFinal, 24)
  assert.equal(ahead.remainingVariance, 32)
  const odds = liveWinChance(ahead, pre)
  assert.ok(odds.home > 50 && odds.home < 100)
  assert.equal(odds.home + odds.away, 100)
  assert.ok(liveWinChance(side({ live_points: 0, remaining_fraction: .05 }), pre).home < 50)
  assert.equal(liveWinChance(side({ live_points: null, remaining_fraction: .5 }), pre), null)
  const final = side({ game_state: 'final', live_points: 19 })
  assert.equal(final.projectedFinal, 19)
  assert.deepEqual(liveWinChance(final, side({ game_state: 'final', live_points: 18 })), { home: 100, away: 0, tied: false })
  assert.equal(liveWinChance(final, final).tied, true)
})

test('official weekly team score covers a missing individual actual when remaining points are known', () => {
  const roster = [{ ...player, position: 'QB', espn_id: 501, lineup_slot: 'QB' }]
  const scores = new Map([[501, { ...live, remaining_fraction: .5, live_points: null }]])
  assert.equal(teamScoreDisplay(roster, scores, { 501: 64 }, 27).projectedFinal, 36)
  assert.equal(teamScoreDisplay(roster, scores, { 501: 64 }, 0).projectedFinal, 9)
  const lagging = new Map([[501, { ...live, remaining_fraction: .5, live_points: 16.3 }]])
  const fresh = teamScoreDisplay(roster, lagging, { 501: 64 }, 21.3)
  assert.equal(fresh.currentPoints, 21.3)
  assert.equal(fresh.projectedFinal, 30.3)
  assert.equal(scoreDisplay(roster[0], scores.get(501)).projectedFinal, null)
  assert.equal(teamScoreDisplay([{ ...roster[0], position: 'D/ST' }], scores, {}, 27).projectedFinal, null)
})
