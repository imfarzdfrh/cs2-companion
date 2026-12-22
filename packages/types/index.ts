export type MatchCompanionStatus =
  | 'disconnected'
  | 'connected'
  | 'waiting'
  | 'match_found'
  | 'notification_sent'
  | 'accept_available'
  | 'accepted'
  | 'expired'
  | 'unsupported'
export interface Profile {
  id: number
  nickname: string
  avatar: string
  steamId: string
  faceitId: string | null
  csrf: string
  settings: Record<string, unknown>
}
export interface Stats {
  source: 'faceit'
  kd: string | null
  winRate: string | null
  hs: string | null
  elo: number | null
  level: number | null
  matches?: string | null
  streak?: string | null
  /** FACEIT nickname of the linked account, as returned by `/v1/stats`. */
  nickname?: string | null
  /**
   * Raw FACEIT lifetime segments (e.g. per-map breakdowns). The segment
   * shape is provider-defined and not contractually typed here: render only
   * scalar fields that are actually present, never synthesize missing ones.
   * See docs/FEATURE_PLANNING_FA.md.
   */
  maps?: Array<Record<string, unknown>>
}
export interface Match {
  id: string
  map?: string | null
  result?: 'Victory' | 'Defeat' | null
  score: string | Record<string, number> | null
  date: number | null
  url?: string
  status?: string
  /**
   * The key of `score` that belongs to the signed-in player, from team
   * membership. Null when the provider data does not establish it.
   */
  playerSide?: 'faction1' | 'faction2' | null
}
/** `GET /v1/accounts/faceit`: the linked account's public identity. */
export interface FaceitAccount {
  faceitId: string
  nickname: string | null
}
export interface CatalogItem {
  id: string
  name: string
  weapon: string
  rarity: string
  exterior: string
  image: string
  owned: boolean
  price: number | null
}
export interface Notice {
  id: number
  title: string
  read: boolean
  date: string
}
