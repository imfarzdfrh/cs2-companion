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
  /** False when no valid Steam persona name has ever been observed. */
  profileAvailable?: boolean
  /** ISO timestamp of the last successful Steam profile sync, or null. */
  profileSyncedAt?: string | null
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
export type InventoryCategory =
  | 'weapon'
  | 'knife'
  | 'glove'
  | 'agent'
  | 'sticker'
  | 'case'
  | 'capsule'
  | 'key'
  | 'music_kit'
  | 'graffiti'
  | 'charm'
  | 'patch'
  | 'collectible'
  | 'tool'
  | 'pass'
  | 'other'
export interface InventoryTag {
  category: string
  categoryName: string | null
  internalName: string | null
  name: string | null
  color: string | null
}
/** One owned Steam asset. `null` always means Steam did not send the value. */
export interface InventoryItem {
  assetId: string
  classId: string | null
  instanceId: string | null
  name: string | null
  marketHashName: string | null
  itemType: string | null
  category: InventoryCategory
  weaponType: string | null
  imageUrl: string | null
  imageUrlLarge: string | null
  rarity: string | null
  rarityColor: string | null
  rarityRank: number | null
  exterior: string | null
  statTrak: boolean | null
  souvenir: boolean | null
  tradable: boolean | null
  marketable: boolean | null
  quantity: number
  descriptions: { text: string; color: string | null }[]
  tags: InventoryTag[]
  wearRating: number | null
  patternTemplate: number | null
  inspectLink: string | null
  marketUrl: string | null
}
export interface Inventory {
  source: 'steam-community'
  steamId: string
  status: 'complete' | 'partial'
  partialReason: string | null
  /** True when this server capped a complete upstream inventory on purpose. */
  truncated: boolean
  stale: boolean
  syncedAt: string
  refreshAvailableIn: number
  reportedCount: number | null
  hiddenCount: number
  lastError: { code: string; message: string; retryAfter: number | null } | null
  summary: {
    uniqueAssets: number
    totalQuantity: number
    undescribedAssets: number
    categories: Partial<Record<InventoryCategory, { assets: number; quantity: number }>>
  }
  items: InventoryItem[]
}
