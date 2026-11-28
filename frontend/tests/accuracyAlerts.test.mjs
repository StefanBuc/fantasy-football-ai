import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFile } from 'node:fs/promises'
import { pathToFileURL } from 'node:url'
import ts from 'typescript'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

const require = createRequire(import.meta.url)
const compiled = ts.transpileModule(await readFile(new URL('../src/components/AccuracyAutomation.tsx', import.meta.url), 'utf8'), {
  compilerOptions: { jsx: ts.JsxEmit.ReactJSX, module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2023 },
}).outputText.replaceAll('react/jsx-runtime', pathToFileURL(require.resolve('react/jsx-runtime')).href)
const { AccuracyAlerts, AccuracyAutomation } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString('base64')}`)
const base = { error: null, automationError: null, status: null, retryLabel: 'Retry history', onRetry() {}, disabled: false }

test('healthy tracking does not show an error banner', () => {
  assert.equal(renderToStaticMarkup(createElement(AccuracyAlerts, base)), '')
})

test('worker and job failures appear together in a persistent accessible banner with retry times', () => {
  const status = { enabled: true, worker_error: 'NFL schedule unavailable; checking again in 15 minutes.',
    sync: { state: 'error', last_error: 'Results sync failed.', next_run_at: '2026-11-28T20:10:00Z' },
    capture: { state: 'success', last_error: 'Old failure must not reappear' }, precompute: null }
  const markup = renderToStaticMarkup(createElement(AccuracyAlerts, { ...base, status }))
  for (const text of ['role="alert"', 'aria-label="Page errors"', 'sticky top-3', 'NFL schedule unavailable',
    'Results sync: Results sync failed.', 'Retry due:']) assert.ok(markup.includes(text), text)
  assert.ok(!markup.includes('Old failure must not reappear'))
  const details = renderToStaticMarkup(createElement(AccuracyAutomation, { status }))
  assert.ok(!details.includes('Results sync failed.')) // One announcement at the top.
})

test('failed manual sync exposes the sync retry action and disables it while busy', () => {
  const markup = renderToStaticMarkup(createElement(AccuracyAlerts, { ...base,
    error: 'Results could not be synced. Saved predictions are preserved.', retryLabel: 'Retry sync', disabled: true }))
  assert.match(markup, /Saved predictions are preserved/)
  assert.match(markup, /<button[^>]*disabled=""[^>]*>Retry sync<\/button>/)
  assert.ok(!markup.includes('Retry history'))
})

test('an unavailable automation status does not hide a history fetch error', () => {
  const markup = renderToStaticMarkup(createElement(AccuracyAlerts, { ...base,
    error: 'History unavailable.', automationError: 'Tracking status unavailable.' }))
  assert.match(markup, /History unavailable/)
  assert.match(markup, /Tracking status unavailable/)
  assert.match(markup, /Retry history/)
})
