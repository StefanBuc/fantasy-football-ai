import { useState } from 'react'
import type { AccuracyReport } from '../types/api'

type Rows = NonNullable<AccuracyReport['matchup_accuracy']>

export function MatchupAccuracyPanel({ rows, className }: { rows: Rows; className: string }) {
  const [selection, setSelection] = useState('Sunday 4:30 PM ET')
  const checkpoints = rows.filter(row => row.bands)
  const selected = checkpoints.find(row => row.label === selection) ?? checkpoints[0]
  return <section className={className}>
    <h2 className="font-black">Matchup win-chance accuracy</h2>
    <p className="mt-2 text-sm text-slate-500">Each matchup counts once per forecast after a decisive final score. Brier measures how close the predicted chance was to the outcome. Lower is better, and a 50/50 call scores 0.250.</p>
    <details className="mt-2 text-sm text-slate-500"><summary className="cursor-pointer font-semibold">How to read these scores</summary>
      <p className="mt-1">A 70% favorite earns a Brier score of 0.09 if it wins or 0.49 if it loses. The card shows the average across graded matchups. Pregame and first live use the matchups with a saved forecast at each stage, so their counts can differ.</p>
    </details>
    <div className="mt-4 grid gap-4 sm:grid-cols-2">
      {rows.filter(row => !row.bands).map(row => <div key={row.label}>
        <h3 className="font-bold">{row.label}</h3>
        <p className="text-sm">{row.graded ? `${row.brier?.toFixed(3)} Brier · ${row.graded} graded` : 'Waiting for a forecast and final score'}</p>
        {row.favorites > 0 && <p className="text-sm text-slate-500">Favorite won {row.favorite_wins} of {row.favorites}</p>}
      </div>)}
    </div>
    {selected && <div className="mt-5 border-t border-slate-200 pt-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h3 className="font-bold">How often did the live favorite win?</h3>
        <label className="text-xs font-bold">Checkpoint <select className="ml-1 rounded-lg border border-slate-200 bg-white px-2 py-1.5" value={selected.label} onChange={e => setSelection(e.target.value)}>
          {checkpoints.map(row => <option key={row.label}>{row.label}</option>)}
        </select></label>
      </div>
      <p className="mt-2 text-sm text-slate-500">Uses the last saved odds in the 15 minutes up to each checkpoint. A 70% favorite should win about 7 in 10 over time.</p>
      {selected.favorites > 0 ? <div className="mt-3 overflow-x-auto">
        <table className="w-full text-right text-sm tabular-nums">
          <caption className="pb-2 text-left text-xs text-slate-500">{selected.favorites} matchups with a favorite · {selected.brier?.toFixed(3)} Brier across {selected.graded} graded</caption>
          <thead className="text-xs text-slate-500"><tr><th className="py-2 text-left">Favorite’s chance</th><th>Avg forecast</th><th>Actual win rate</th><th>Wins / matchups</th></tr></thead>
          <tbody>{selected.bands?.map(band => <tr key={band.lower_pct} className="border-t border-slate-100">
            <th className="py-2 text-left">{band.lower_pct}–{band.lower_pct === 90 ? '100' : `<${band.lower_pct + 10}`}%</th>
            <td>{band.mean_forecast_pct == null ? '—' : `${band.mean_forecast_pct.toFixed(1)}%`}</td>
            <td>{band.count ? `${(100 * band.wins / band.count).toFixed(1)}%` : '—'}</td><td>{band.wins} / {band.count}</td>
          </tr>)}</tbody>
        </table>
      </div> : <p className="mt-3 text-sm">{selected.graded ? 'Every graded matchup at this checkpoint had even odds.' : 'No completed matchup has a saved forecast in this checkpoint window yet.'}</p>}
    </div>}
  </section>
}
