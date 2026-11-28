import { sendJson } from './api.ts'

export type PreviewPlayer = {
  name: string
  position: string
  status: 'available' | 'bye' | 'unavailable'
  availability?: 'active' | 'out' | 'reserve' | 'inactive' | null
  team?: string | null
  opponent?: string | null
  points?: number | null
  floor?: number | null
  ceiling?: number | null
  method?: string | null
  generated_at?: string | null
  kickoff?: string | null
}

export type PublicPreview = {
  season: number
  week: number | null
  scoring: string
  checked_at: string | null
  stale: boolean
  players: PreviewPlayer[]
}

export const featuredPlayers: PreviewPlayer[] = [
  { name: 'Joe Burrow', position: 'QB', status: 'unavailable' },
  { name: 'Christian McCaffrey', position: 'RB', status: 'unavailable' },
  { name: 'Davante Adams', position: 'WR', status: 'unavailable' },
]

export const getPublicPreview = () => sendJson<PublicPreview>('/api/public/preview', undefined, 'GET')
