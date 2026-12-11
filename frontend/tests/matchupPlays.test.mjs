import test from 'node:test'
import assert from 'node:assert/strict'
import { matchupPlays } from '../src/lib/matchupPlays.ts'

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
