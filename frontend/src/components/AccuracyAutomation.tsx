import type { AutomationJob, AutomationStatus } from '../types/api'

function time(value: string | null) {
  return value ? new Date(value).toLocaleString() : 'Not yet'
}

function JobStatus({ title, job }: { title: string; job: AutomationJob | null }) {
  return <div className="rounded-xl border border-slate-200 p-4">
    <h3 className="text-sm font-black">{title}{job?.state === 'running' && <span role="status" className="ml-2 text-emerald-600 dark:text-emerald-300">Running...</span>}</h3>
    <p className="mt-2 text-xs text-slate-500">Last success: <span className="font-bold">{time(job?.last_success_at ?? null)}</span></p>
    {job?.last_finished_at && <p className="mt-1 text-xs text-slate-500">Last attempt finished: {time(job.last_finished_at)}</p>}
    {job?.state === 'success' && job.result && <p className="mt-2 text-xs text-slate-500">
      {'player_count' in job.result ? `${job.result.team_count} teams and ${job.result.player_count} players cached for Week ${job.result.week ?? job.week}.`
        : 'saved_count' in job.result ? `${job.result.saved_count} pregame predictions saved${job.week ? ` for Week ${job.week}` : ''}.`
        : `${job.result.checked_count} predictions compared; ${job.result.updated_count} results added or corrected.`}
    </p>}
    {job?.state === 'error' && job.next_run_at && <p className="mt-1 text-xs text-slate-500">Retry due: {time(job.next_run_at)}</p>}
  </div>
}

export function AccuracyAutomation({ status }: { status: AutomationStatus | null }) {
  return <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm" aria-label="Automatic tracking status">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <h2 className="font-black">Automatic tracking</h2>
      <span className="text-xs font-bold text-slate-500">{status ? status.enabled ? 'Enabled' : 'Disabled' : 'Status unavailable'}</span>
    </div>
    {status && <>
      <p className="mt-2 text-xs leading-5 text-slate-500">{status.note}</p>
      {status.capture_enabled && <p className="mt-1 text-xs leading-5 text-slate-500">Captures every {status.capture_interval_minutes} minutes during the {status.capture_window_hours} hours before kickoff, including league rosters and available players. Weekly history covers all six positions. Results sync from 8 a.m. Eastern the following day, at least 12 hours after kickoff, then every {status.sync_interval_hours} hours for two weeks.</p>}
      {status.precompute_enabled && <p className="mt-1 text-xs leading-5 text-slate-500">Current-week team and player projections are prepared in the background on startup and checked every {status.precompute_interval_minutes} minutes, even when the app is closed.</p>}
      <p className="mt-2 text-xs text-slate-500">Last scheduler check: {time(status.last_checked_at)}. Status and history refresh every minute while this page is open.</p>
      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <JobStatus title="Pregame capture" job={status.capture} />
        <JobStatus title="Results sync" job={status.sync} />
        {(status.precompute_enabled || status.precompute) && <JobStatus title="Projection warmup" job={status.precompute} />}
      </div>
    </>}
  </section>
}

export function AccuracyAlerts({ error, automationError, status, retryLabel, onRetry, disabled }: {
  error: string | null; automationError: string | null; status: AutomationStatus | null;
  retryLabel: string; onRetry: () => void; disabled: boolean
}) {
  const warnings = [
    automationError,
    status?.worker_error,
    ...([['Pregame capture', status?.capture], ['Results sync', status?.sync], ['Projection warmup', status?.precompute]] as const)
      .filter(([, job]) => job?.state === 'error' && job.last_error)
      .map(([title, job]) => `${title}: ${job!.last_error}${job?.next_run_at ? ` Retry due: ${time(job.next_run_at)}.` : ''}`),
  ].filter((message): message is string => Boolean(message))
  if (!error && !warnings.length) return null
  return <section role="alert" aria-label="Page errors" className="sticky top-3 z-30 max-h-[50vh] space-y-2 overflow-y-auto rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-800 shadow-lg dark:border-rose-900 dark:bg-rose-950 dark:text-rose-200">
    {error && <p>{error} <button type="button" disabled={disabled} onClick={onRetry} className="ml-2 font-bold underline disabled:opacity-50">{retryLabel}</button></p>}
    {warnings.length > 0 && <ul className="space-y-1">{warnings.map((warning) => <li key={warning}>{warning}</li>)}</ul>}
  </section>
}
