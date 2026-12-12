import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const require = createRequire(import.meta.url)
const source = await readFile(new URL('../src/components/PublicSite.tsx', import.meta.url), 'utf8')
let compiled = ts.transpileModule(source, { compilerOptions: {
  jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2023,
}}).outputText
compiled = compiled.replaceAll('react/jsx-runtime', pathToFileURL(require.resolve('react/jsx-runtime')).href)
  .replaceAll("from 'react'", `from '${pathToFileURL(require.resolve('react')).href}'`)
  .replaceAll('../lib/navigation', new URL('../src/lib/navigation.ts', import.meta.url).href)
  .replaceAll('../lib/publicPerformance', new URL('../src/lib/publicPerformance.ts', import.meta.url).href)
  .replaceAll('../lib/publicPreview', new URL('../src/lib/publicPreview.ts', import.meta.url).href)
const { PublicSite, PerformanceTiles, PublicHeader, ForecastCard } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)

test('public home clearly labels sample data and offers login with disabled signup', () => {
  const markup = renderToStaticMarkup(createElement(PublicSite, {}))
  for (const text of ['Your next move.', 'Backed by data.', 'Explore the preview',
    'SAMPLE DATA', 'real NFL players, illustrative numbers', 'Joe Burrow', 'Christian McCaffrey',
    'Davante Adams', 'Josh Allen', 'Bijan Robinson', 'Justin Jefferson',
    'Real saved pregame forecasts', 'Model performance', 'How it works', 'Signups currently closed']) {
    assert.ok(markup.includes(text), text)
  }
  assert.match(markup, /<button[^>]*disabled=""[^>]*>Sign up<\/button>/)
  assert.match(markup, /href="\/login"/)
  assert.ok(!markup.includes('ESPN SWID'))
  assert.ok(!markup.includes('manage_owner'))
})

const forecasts = {
  season: 2026, week: 12, scoring: 'Full PPR', checked_at: '2026-11-28T17:00:00Z', stale: false,
  players: [
    { name: 'Joe Burrow', position: 'QB', status: 'available', team: 'CIN', opponent: 'BAL',
      points: 0, floor: -5, ceiling: 7, method: 'model', generated_at: '2026-11-28T16:30:00Z' },
    { name: 'Christian McCaffrey', position: 'RB', status: 'available', points: 18.3, floor: 12, ceiling: 26.8 },
    { name: 'Davante Adams', position: 'WR', status: 'available', points: 13.2, floor: 5, ceiling: 22 },
  ],
}

test('featured forecasts display real saved values, scoring, week and timestamps with ceiling above floor', () => {
  const markup = renderToStaticMarkup(createElement(ForecastCard, { data: forecasts }))
  for (const text of ['2026 · Week 12 · Full PPR', '31.5', 'CIN vs BAL', 'Ceiling 7.0', 'Floor -5.0',
    'Forecast Nov', 'Last checked', 'SAVED FORECASTS', '>0.0<']) assert.ok(markup.includes(text), text)
  assert.ok(markup.indexOf('Ceiling 7.0') < markup.indexOf('>0.0<'))
  assert.ok(markup.indexOf('>0.0<') < markup.indexOf('Floor -5.0'))
  assert.ok(!markup.includes('SAMPLE DATA'))
  assert.ok(!markup.includes('49.4'))
})

test('missing and bye forecasts are excluded while the total shows the forecasts available', () => {
  const data = { ...forecasts, players: [forecasts.players[0],
    { name: 'Christian McCaffrey', position: 'RB', status: 'bye', team: 'SF' },
    { name: 'Davante Adams', position: 'WR', status: 'unavailable' }] }
  const markup = renderToStaticMarkup(createElement(ForecastCard, { data }))
  assert.match(markup, /SF · Bye week/)
  assert.match(markup, /No saved forecast/)
  assert.match(markup, /Ceiling —/)
  assert.match(markup, /1 of 3 players included/)
  assert.match(markup, />0.0</) // A genuine zero-point forecast is still included.
  assert.ok(!markup.includes('31.5'))
  const empty = renderToStaticMarkup(createElement(ForecastCard, { data: null, error: true }))
  assert.match(empty, /temporarily unavailable/)
  assert.ok(!empty.includes('>0.0<'))
})

test('out and reserve players have clear labels and do not hide the available total', () => {
  for (const availability of ['out', 'reserve', 'inactive']) {
    const data = { ...forecasts, players: [
      { ...forecasts.players[0], points: 18.9 }, { ...forecasts.players[1], points: 16.2 },
      { ...forecasts.players[2], availability, points: null, floor: null, ceiling: null, status: 'unavailable' },
    ] }
    const markup = renderToStaticMarkup(createElement(ForecastCard, { data }))
    for (const text of ['35.1', '2 of 3 players included', availability.toUpperCase(),
      'Not on the active roster', 'Excluded', 'Total includes available forecasts only']) assert.ok(markup.includes(text), text)
  }
})

test('inactive players with an older saved forecast are excluded and an all-bye card can show zero', () => {
  const data = { ...forecasts, players: forecasts.players.map((player, index) => index === 2 ? { ...player, availability: 'reserve' } : player) }
  const markup = renderToStaticMarkup(createElement(ForecastCard, { data }))
  assert.match(markup, /18.3/)
  assert.ok(!markup.includes('31.5'))
  assert.ok(!markup.includes('13.2'))
  const bye = renderToStaticMarkup(createElement(ForecastCard, { data: { ...forecasts,
    players: forecasts.players.map((player) => ({ ...player, status: 'bye', points: null })) } }))
  assert.match(bye, />0.0</)
  assert.match(bye, /0 of 3 players included/)
})

test('stale and failed refreshes keep saved forecasts visible with an honest notice', () => {
  const stale = renderToStaticMarkup(createElement(ForecastCard, { data: { ...forecasts, stale: true } }))
  assert.match(stale, /background updates are delayed/)
  assert.match(stale, /31.5/)
  const failed = renderToStaticMarkup(createElement(ForecastCard, { data: forecasts, error: true }))
  assert.match(failed, /refresh is temporarily unavailable/)
  assert.match(failed, /31.5/)
})

test('direct signup page is closed and has no account creation form', () => {
  const markup = renderToStaticMarkup(createElement(PublicSite, { page: '/signup' }))
  assert.match(markup, /Registration is closed/)
  assert.ok(!markup.includes('<form'))
  assert.ok(!markup.includes('<input'))
})

test('authenticated public navigation points to the dashboard', () => {
  const markup = renderToStaticMarkup(createElement(PublicHeader, { authenticated: true }))
  assert.match(markup, /href="\/app"/)
  assert.match(markup, /Open dashboard/)
})

test('performance shows measured error, threshold, and sample size without claiming an accuracy percentage', () => {
  const markup = renderToStaticMarkup(createElement(PerformanceTiles, { loading: false, error: null, data: {
    state: 'ready', season: 2026, saved: 10, compared: 2, pending: 1, did_not_play: 3, unresolved: 4, mae: 7, within_five_pct: 50,
    last_result_update: '2026-11-25T15:00:00Z', latest_week: 12,
  }}))
  for (const value of ['7.00 pts', '50.0%', 'Within 5 points', 'Forecasts graded', 'Last graded week 12',
    '1 pending', '3 did not play', '4 unresolved']) assert.ok(markup.includes(value), value)
  assert.ok(!markup.includes('accuracy %'))
})

test('empty/error states do not invent performance scores', () => {
  const empty = renderToStaticMarkup(createElement(PerformanceTiles, { loading: false, error: null,
    data: { state: 'collecting', saved: 0, compared: 0, mae: null, within_five_pct: null, last_result_update: null } }))
  assert.match(empty, /Collecting results/)
  assert.ok(!empty.includes('0.00 pts'))
  assert.ok(!empty.includes('0.0%'))
  const failed = renderToStaticMarkup(createElement(PerformanceTiles, { data: null, loading: false, error: 'database failed' }))
  assert.match(failed, /temporarily unavailable/)
  assert.ok(!failed.includes('database failed'))
})
