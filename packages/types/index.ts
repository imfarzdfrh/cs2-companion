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

/**
 * Market data & pricing (Phase 03.1 / 03.1.1). Nothing renders these yet —
 * Phase 03.2 (Market UI) will. Mirrors the `/v1/market/*` OpenAPI contract in
 * docs/openapi.json.
 *
 * Rules the backend guarantees and the UI must respect:
 * - Money is integer **minor units** (`...Minor`, cents) and is `null` when the
 *   provider did not supply the value. Never treat `null` as 0.
 * - `variantAmbiguous` means the requested key names a family whose prices are
 *   variant-specific (Doppler phases, gems). No generic quote is substituted.
 * - `status` is `fresh`, `stale` (last known good, aged) or `unavailable`.
 *   A disabled provider never returns points at all — it returns MarketError.
 * - Sales history is rolling 24h/7d/30d/90d aggregates, never a time series.
 */
export type MarketProviderState = 'disabled' | 'unauthorized' | 'misconfigured' | 'active'
export type MarketPriceStatus = 'fresh' | 'stale' | 'unavailable'

export interface MarketCapabilities {
  provider: string
  state: MarketProviderState
  enabled: boolean
  defaultCurrency: string
  /**
   * Currencies enabled by this deployment. This release serves exactly one;
   * a second enabled currency reports `state: 'misconfigured'` instead of
   * letting one currency starve the other's refresh pacing.
   */
  supportedCurrencies: string[]
  catalogRefreshSeconds: number
  salesRefreshSeconds: number
  maxStaleSeconds: number
  lastSyncAt: string | null
  itemCount: number
  lastSalesSyncAt: string | null
  salesItemCount: number
  /** Snapshots are held in process memory only in this phase. */
  storageMode: 'memory'
  /**
   * Where the shared provider quota lives. `persistent` is required when the
   * provider is active; `memory` would let every worker spend the quota again.
   */
  limiterMode: 'persistent' | 'memory'
  /** False when the Brotli decoder is missing, so prices cannot be fetched. */
  decoderAvailable: boolean
  note: string | null
}

export interface MarketPricePoint {
  /** `market_hash_name` or `market_hash_name::variant-slug`. */
  skinKey: string
  marketHashName: string
  variant: string | null
  variantAmbiguous: boolean
  provider: string
  currency: string
  status: MarketPriceStatus
  listingMinMinor: number | null
  listingMaxMinor: number | null
  listingMeanMinor: number | null
  listingMedianMinor: number | null
  suggestedPriceMinor: number | null
  quantity: number | null
  isStatTrak: boolean
  isSouvenir: boolean
  exterior: string | null
  weapon: string | null
  /** Server-validated marketplace URLs, or null when the provider sent none. */
  itemPage: string | null
  marketPage: string | null
  /** Provider-side timestamp of the underlying numbers. */
  sourceUpdatedAt: string | null
  /** Optional, server-authorized CS2Cap artwork and verified rarity color. */
  imageUrl?: string | null
  rarityColor?: string | null
  /** When this server fetched the snapshot the point came from. */
  fetchedAt: string | null
}

export interface MarketCatalog {
  provider: string
  currency: string
  status: MarketPriceStatus
  page: number
  pageSize: number
  total: number
  lastSyncAt: string | null
  items: MarketPricePoint[]
}

export interface MarketSalesPeriod {
  minMinor: number | null
  maxMinor: number | null
  avgMinor: number | null
  medianMinor: number | null
  volume: number | null
}

export interface MarketSalesHistory {
  skinKey: string
  marketHashName: string
  variant: string | null
  variantAmbiguous: boolean
  provider: string
  currency: string
  status: MarketPriceStatus
  /** Always true: these are period aggregates, not individual sales. */
  isAggregatedOnly: true
  last24Hours: MarketSalesPeriod | null
  last7Days: MarketSalesPeriod | null
  last30Days: MarketSalesPeriod | null
  last90Days: MarketSalesPeriod | null
  fetchedAt: string | null
}

export interface MarketBatchRequest {
  /** 1–100 validated skin keys. */
  keys: string[]
  currency?: string
}

export interface MarketBatchResponse {
  provider: string
  currency: string
  status: MarketPriceStatus
  lastSyncAt: string | null
  items: Record<string, MarketPricePoint>
}

/** Typed error body used by every `/v1/market/*` failure. */
export interface MarketErrorBody {
  detail: string
  code: string
  retryAfter: number | null
}
