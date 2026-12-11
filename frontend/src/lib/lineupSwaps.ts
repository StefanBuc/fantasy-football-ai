import type { OptimizedLineupResponse, OptimizerOutcome, OptimizerPlayer } from '../types/api'

export function summarizeAdvice(outcomes: OptimizerOutcome[]) {
  const stats = {
    bench: { improved: 0, graded: 0, points: 0, pending: 0 },
    free_agent: { improved: 0, graded: 0, points: 0, pending: 0 },
  }
  const seen = new Set<string>()
  for (const outcome of outcomes) {
    for (const move of outcome.moves ?? []) {
      const key = JSON.stringify([outcome.week, move.source, move.starter, move.replaced])
      if (seen.has(key)) continue
      seen.add(key)
      const group = stats[move.source]
      if (move.actual === null) {
        group.pending++
      } else {
        group.graded++
        if (move.actual > 0) group.improved++
        group.points += move.actual
      }
    }
  }
  return stats
}

const slotAliases: Record<string, string> = { FLEX: 'RB/WR/TE', SUPERFLEX: 'OP', DST: 'D/ST' }

type SlotChange = {
  slot: string
  before: OptimizerPlayer | null
  after: OptimizerPlayer | null
  action: string
  difference: number | null
}

export function lineupSwaps(data: Pick<OptimizedLineupResponse, 'changes' | 'lineup'>): SlotChange[] {
  const swaps: SlotChange[] = []
  const changedSlots = data.lineup.filter((entry) => !entry.locked && entry.action !== 'keep')
  const projectionOrder = (player: OptimizerPlayer | null) => player?.predicted_points ?? -Infinity
  for (const slot of new Set(changedSlots.map((entry) => entry.slot))) {
    // Unchanged starters (including locked ones) already occupy their slots.
    // Pair repeated RB/WR slots strongest-to-strongest among the remaining players.
    const outgoing = data.changes
      .filter((change) => {
        const current = change.player.current_slot ?? ''
        return (change.action === 'bench' || change.action === 'move') && (slotAliases[current] ?? current) === slot
      })
      .map((change) => change.player)
      .sort((a, b) => projectionOrder(b) - projectionOrder(a))
    const incoming = changedSlots.filter((entry) => entry.slot === slot)
      .sort((a, b) => projectionOrder(b.player) - projectionOrder(a.player))
    incoming.forEach((entry, index) => {
      const before = outgoing[index] ?? null
      const after = entry.player
      if (!before && !after) return
      const previous = before ? before.predicted_points : 0
      const next = after ? after.predicted_points : 0
      swaps.push({ slot, before, after, action: entry.action,
        difference: previous === null || next === null ? null : next - previous })
    })
  }
  return swaps
}
