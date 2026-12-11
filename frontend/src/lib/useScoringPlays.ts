import { useEffect, useState } from 'react'
import { sendJson } from './api'
import type { ScoringPlay } from '../types/api'

type PlayFeed = { plays: ScoringPlay[]; incomplete: boolean }

export function useScoringPlays(season: number, week: number, teams: string[], finished: boolean) {
  const query = new URLSearchParams({ season: String(season), week: String(week),
    teams: [...new Set(teams)].sort().join(',') }).toString()
  const enabled = teams.length > 0
  const [loaded, setLoaded] = useState<(PlayFeed & { query: string }) | null>(null)
  useEffect(() => {
    if (!enabled) return
    let cancelled = false
    let timer: number
    let busy = false
    async function update() {
      if (busy || document.hidden) return
      busy = true
      window.clearTimeout(timer)
      let retry = !finished
      try {
        const feed = await sendJson<PlayFeed>(`/api/espn/scoring-plays?${query}`, undefined, 'GET')
        retry ||= feed.incomplete
        if (!cancelled) setLoaded({ ...feed, query })
      } catch {
        retry = true
        if (!cancelled) setLoaded(old => ({ query, plays: old?.query === query ? old.plays : [], incomplete: true }))
      } finally {
        busy = false
        if (!cancelled && retry) timer = window.setTimeout(() => void update(), 30_000)
      }
    }
    void update()
    document.addEventListener('visibilitychange', update)
    return () => { cancelled = true; window.clearTimeout(timer); document.removeEventListener('visibilitychange', update) }
  }, [query, enabled, finished])
  return enabled && loaded?.query === query ? loaded : null
}
