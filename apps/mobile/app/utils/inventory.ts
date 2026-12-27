import type { InventoryCategory, InventoryItem } from '../../../../packages/types'

export const CATEGORY_LABELS: Readonly<Record<InventoryCategory, string>> = {
  weapon: 'Weapon',
  knife: 'Knife',
  glove: 'Gloves',
  agent: 'Agent',
  sticker: 'Sticker',
  case: 'Case',
  capsule: 'Capsule',
  key: 'Key',
  music_kit: 'Music kit',
  graffiti: 'Graffiti',
  charm: 'Charm',
  patch: 'Patch',
  collectible: 'Collectible',
  tool: 'Tool',
  pass: 'Pass',
  other: 'Other',
}

interface Group {
  id: string
  label: string
  categories: readonly InventoryCategory[]
}

/** The category chips. "Other" is whatever no other chip covers. */
export const GROUPS: readonly Group[] = [
  { id: 'weapons', label: 'Weapons', categories: ['weapon'] },
  { id: 'knives', label: 'Knives', categories: ['knife'] },
  { id: 'gloves', label: 'Gloves', categories: ['glove'] },
  { id: 'cases', label: 'Cases', categories: ['case', 'capsule'] },
  { id: 'stickers', label: 'Stickers', categories: ['sticker'] },
  { id: 'agents', label: 'Agents', categories: ['agent'] },
  { id: 'music', label: 'Music Kits', categories: ['music_kit'] },
  { id: 'charms', label: 'Charms', categories: ['charm'] },
  { id: 'collectibles', label: 'Collectibles', categories: ['collectible'] },
]
const GROUP_BY_CATEGORY = new Map(
  GROUPS.flatMap((group) => group.categories.map((category) => [category, group.id] as const))
)

export function groupOf(category: InventoryCategory): string {
  return GROUP_BY_CATEGORY.get(category) ?? 'other'
}

/** One card: a single asset, or several that Steam describes identically. */
export interface InventoryEntry {
  key: string
  item: InventoryItem
  quantity: number
  assetIds: string[]
  search: string
}

/**
 * Combines interchangeable assets, such as twelve copies of one case. Anything
 * with its own wear, pattern or inspect data stays a separate card.
 */
export function stackItems(items: readonly InventoryItem[]): InventoryEntry[] {
  const entries: InventoryEntry[] = []
  const stacks = new Map<string, InventoryEntry>()
  for (const item of items) {
    const single = item.name === null || item.wearRating !== null || item.patternTemplate !== null
    const key = single
      ? item.assetId
      : [item.classId, item.instanceId, item.inspectLink ?? ''].join('/')
    const stack = stacks.get(key)
    if (stack) {
      stack.quantity += item.quantity
      stack.assetIds.push(item.assetId)
      continue
    }
    const entry = {
      key: item.assetId,
      item,
      quantity: item.quantity,
      assetIds: [item.assetId],
      search: normalizeSearch([item.name, item.marketHashName, item.itemType].join(' ')),
    }
    stacks.set(key, entry)
    entries.push(entry)
  }
  return entries
}

/** Lower case, without the ★ and ™ signs or separators people do not type. */
export function normalizeSearch(value: string): string {
  return value
    .toLowerCase()
    .replace(/[★™|()]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
}

export const SORTS = [
  { id: 'default', label: 'Steam order' },
  { id: 'name-asc', label: 'Name A–Z' },
  { id: 'name-desc', label: 'Name Z–A' },
  { id: 'rarity', label: 'Rarity' },
  { id: 'category', label: 'Category' },
  { id: 'quantity', label: 'Quantity' },
] as const
export type InventorySort = (typeof SORTS)[number]['id']

export interface InventoryFilters {
  group: string
  query: string
  rarity: string
  exterior: string
  tradable: '' | 'yes' | 'no'
  marketable: '' | 'yes' | 'no'
  statTrak: boolean
  souvenir: boolean
  sort: InventorySort
}

export function defaultFilters(): InventoryFilters {
  return {
    group: 'all',
    query: '',
    rarity: '',
    exterior: '',
    tradable: '',
    marketable: '',
    statTrak: false,
    souvenir: false,
    sort: 'default',
  }
}

/** Filters set in the filter panel; search and category are visible anyway. */
export function activeFilterCount(filters: InventoryFilters): number {
  return [
    filters.rarity,
    filters.exterior,
    filters.tradable,
    filters.marketable,
    filters.statTrak,
    filters.souvenir,
  ].filter(Boolean).length
}

// An unknown value matches neither "yes" nor "no".
const matchesFlag = (value: boolean | null, wanted: '' | 'yes' | 'no') =>
  !wanted || value === (wanted === 'yes')

export function filterEntries(
  entries: readonly InventoryEntry[],
  filters: InventoryFilters
): InventoryEntry[] {
  const words = normalizeSearch(filters.query).split(' ').filter(Boolean)
  return entries.filter(
    ({ item, search }) =>
      (filters.group === 'all' || groupOf(item.category) === filters.group) &&
      words.every((word) => search.includes(word)) &&
      (!filters.rarity || item.rarity === filters.rarity) &&
      (!filters.exterior || item.exterior === filters.exterior) &&
      matchesFlag(item.tradable, filters.tradable) &&
      matchesFlag(item.marketable, filters.marketable) &&
      (!filters.statTrak || item.statTrak === true) &&
      (!filters.souvenir || item.souvenir === true)
  )
}

const collator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })
const CATEGORY_ORDER = Object.keys(CATEGORY_LABELS)

export function sortEntries(
  entries: readonly InventoryEntry[],
  sort: InventorySort
): InventoryEntry[] {
  if (sort === 'default') return [...entries]
  const sorted = entries.map((entry) => ({ entry, name: entry.item.name?.replace(/^★\s*/, '') }))
  sorted.sort((a, b) => {
    // Items without a name go last in either direction.
    if (!a.name || !b.name) return Number(!a.name) - Number(!b.name)
    const byName = collator.compare(a.name, b.name)
    const [x, y] = [a.entry, b.entry]
    if (sort === 'name-desc') return -byName
    if (sort === 'rarity') return (y.item.rarityRank ?? -1) - (x.item.rarityRank ?? -1) || byName
    if (sort === 'quantity') return y.quantity - x.quantity || byName
    if (sort === 'category') {
      const order = CATEGORY_ORDER.indexOf(x.item.category) - CATEGORY_ORDER.indexOf(y.item.category)
      return order || byName
    }
    return byName
  })
  return sorted.map(({ entry }) => entry)
}

export interface GroupChip {
  id: string
  label: string
  count: number
}

/** Chip counts are item quantities, so they add up to the total in the header. */
export function groupChips(entries: readonly InventoryEntry[]): GroupChip[] {
  const counts = new Map<string, number>()
  let total = 0
  for (const { item, quantity } of entries) {
    const id = groupOf(item.category)
    counts.set(id, (counts.get(id) ?? 0) + quantity)
    total += quantity
  }
  return [
    { id: 'all', label: 'All', count: total },
    ...[...GROUPS, { id: 'other', label: 'Other' }].map(({ id, label }) => ({
      id,
      label,
      count: counts.get(id) ?? 0,
    })),
  ]
}

const EXTERIORS = ['Factory New', 'Minimal Wear', 'Field-Tested', 'Well-Worn', 'Battle-Scarred']

export function filterOptions(entries: readonly InventoryEntry[]) {
  const rarities = new Map<string, number>()
  const exteriors = new Set<string>()
  for (const { item } of entries) {
    if (item.rarity) rarities.set(item.rarity, item.rarityRank ?? -1)
    if (item.exterior) exteriors.add(item.exterior)
  }
  const position = (name: string) => (EXTERIORS.indexOf(name) + 1 || 99)
  return {
    rarities: [...rarities].sort((a, b) => b[1] - a[1] || collator.compare(a[0], b[0])).map(([n]) => n),
    exteriors: [...exteriors].sort((a, b) => position(a) - position(b)),
  }
}

// The backend already checks these. Checking again keeps an unexpected response
// from ever putting another scheme or host into an href or src.
export function safeInspectLink(link: string | null): string | null {
  return link && /^steam:\/\/(run|rungame)\/730\/\d*\/\+csgo_econ_action_preview%20\w+$/.test(link)
    ? link
    : null
}

export function safeSteamUrl(value: string | null, kind: 'image' | 'market'): string | null {
  if (!value) return null
  try {
    const url = new URL(value)
    if (url.protocol !== 'https:') return null
    const valid =
      kind === 'market'
        ? url.hostname === 'steamcommunity.com' && url.pathname.startsWith('/market/listings/730/')
        : url.hostname.endsWith('.steamstatic.com') && url.pathname.startsWith('/economy/image/')
    return valid ? url.href : null
  } catch {
    return null
  }
}

export interface InventoryFailure {
  code: string
  title: string
  text: string
}

const FAILURES: Readonly<Record<string, [title: string, text: string]>> = {
  inventory_private: [
    'Steam didn’t share your inventory',
    'It is most likely not set to Public in your Steam privacy settings.',
  ],
  steam_rate_limited: [
    'Steam is limiting requests',
    'Too many inventories were requested from this server. Waiting is the only fix.',
  ],
  steam_unavailable: ['Steam is not available', 'Steam’s inventory service is not answering right now.'],
  steam_timeout: ['Steam is too slow', 'Steam did not answer in time.'],
  steam_invalid_response: ['Steam sent an unreadable answer', 'This is usually temporary.'],
  inventory_incomplete: [
    'Steam sent only part of your inventory',
    'The last complete version is shown instead.',
  ],
  server_busy: ['The server is busy', 'Too many inventories are loading at once.'],
  refresh_cooldown: ['Just refreshed', 'Your inventory was refreshed a moment ago.'],
  network: ['Can’t reach the server', 'Check your internet connection.'],
  unknown: ['Couldn’t load your inventory', 'Something went wrong on the server.'],
}

export function describeFailure(code: string): InventoryFailure {
  const known = Object.hasOwn(FAILURES, code) ? code : 'unknown'
  const [title, text] = FAILURES[known]!
  return { code: known, title, text }
}

export function formatAgo(from: number, now: number): string {
  const minutes = Math.floor(Math.max(0, now - from) / 60_000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.floor(minutes / 60)
  return hours < 24 ? `${hours} h ago` : `${Math.floor(hours / 24)} d ago`
}

export function formatWait(seconds: number): string {
  return seconds < 100 ? `${Math.ceil(seconds)} s` : `${Math.round(seconds / 60)} min`
}
