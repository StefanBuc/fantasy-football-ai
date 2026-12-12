import test from 'node:test'
import assert from 'node:assert/strict'
import { matchupPlays, timelinePositions } from '../src/lib/matchupPlays.ts'

test('overnight gaps leave the active timeline and its scoring plays spread out', () => {
  const minutes = [...Array.from({ length: 39 }, (_, i) => i * 5), 1096]
  const positions = timelinePositions(minutes.map(minute => minute * 60_000))
  assert.equal(positions[0], 0)
  assert.ok(positions[38] > 0.9)
  assert.equal(positions.at(-1), 1)
  assert.ok((positions[28] - positions[21]) * 300 > 36)
  assert.deepEqual(timelinePositions([0, 60_000, 240_000]), [0, 0.25, 1])
  assert.deepEqual(timelinePositions([0]), [0.5])
})

test('attribution follows the selected starters, including conversions and defensive TDs', () => {
  const kicker = { espn_id: 3, position: 'K', team: 'NE', player_name: 'Kicker' }
  const defense = { espn_id: -1, position: 'D/ST', team: 'NE', player_name: 'Patriots D/ST' }
  const fg = { kind: 'field-goal', team: 'NE', athlete_ids: [3], conversion_ids: [] }
  const td = { kind: 'touchdown', team: 'NE', athlete_ids: [8, 10], conversion_ids: [3] }
  assert.equal(matchupPlays([fg], [defense]).length, 0)
  assert.equal(matchupPlays([fg], [kicker])[0].matchup_credit, 'Kicker')
  assert.equal(matchupPlays([td], [kicker])[0].conversion_only, true)
  assert.equal(matchupPlays([td], [defense]).length, 0)
  assert.equal(matchupPlays([{ ...td, defense_score: true }], [defense])[0].matchup_credit, 'Patriots D/ST')
})
