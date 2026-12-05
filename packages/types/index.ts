export type Theme = 'system' | 'light' | 'dark'
export interface Preferences { theme: Theme; sync_alerts: boolean }
export interface Profile { id: number; nickname: string; avatar: string; steamId: string; faceitId: string | null; csrf: string; settings: Preferences }
export interface Stats { source: 'faceit' | 'demo'; elo: number | null; level: number | null; kd: number | null; winRate: number | null; hs: number | null; matches: number | null }
export interface Match { id: string; map: string | null; result: 'Victory' | 'Defeat' | null; status: string | null; date: number | null; score: Record<string, number> | null }
export interface MatchPage { items: Match[]; nextOffset: number | null }
export interface PlayerLine { id: string; nickname: string; map: string | null; kills: number | null; deaths: number | null; assists: number | null; kd: number | null }
export interface MatchDetail extends Match { players: PlayerLine[] }
export interface Snapshot { elo: number; date: string }
export interface CatalogItem { id: string; name: string; weapon: string; image: string }
export interface Notice { id: number; title: string; read: boolean; date: string }
