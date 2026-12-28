import type { Page } from '@playwright/test'
import type { Inventory, InventoryItem } from '../../../packages/types'

// Test data only. The application never ships or falls back to any item.
const IMAGE = 'https://community.fastly.steamstatic.com/economy/image/'

export function inventoryItem(id: number, extra: Partial<InventoryItem> = {}): InventoryItem {
  return {
    assetId: String(id),
    classId: String(1000 + id),
    instanceId: '0',
    name: 'AK-47 | Redline',
    marketHashName: 'AK-47 | Redline (Field-Tested)',
    itemType: 'Classified Rifle',
    category: 'weapon',
    weaponType: 'AK-47',
    imageUrl: IMAGE + 'ak47-redline/360fx360f',
    imageUrlLarge: IMAGE + 'ak47-redline/512fx512f',
    rarity: 'Classified',
    rarityColor: '#d32ce6',
    rarityRank: 5,
    exterior: 'Field-Tested',
    statTrak: false,
    souvenir: false,
    tradable: true,
    marketable: true,
    quantity: 1,
    descriptions: [{ text: 'Exterior: Field-Tested', color: null }],
    tags: [
      { category: 'ItemSet', categoryName: 'Collection', internalName: 'set', name: 'The Phoenix Collection', color: null },
    ],
    wearRating: 0.2305,
    patternTemplate: 125,
    inspectLink: 'steam://run/730//+csgo_econ_action_preview%207B6BE8F3',
    marketUrl: 'https://steamcommunity.com/market/listings/730/AK-47%20%7C%20Redline%20%28Field-Tested%29',
    ...extra,
  }
}

const plain = {
  weaponType: null,
  exterior: null,
  wearRating: null,
  patternTemplate: null,
  inspectLink: null,
  marketUrl: null,
}

export const mixedItems: InventoryItem[] = [
  inventoryItem(1),
  inventoryItem(2, {
    name: 'StatTrak™ M4A1-S | Printstream',
    marketHashName: 'StatTrak™ M4A1-S | Printstream (Minimal Wear)',
    itemType: 'StatTrak™ Covert Rifle',
    weaponType: 'M4A1-S',
    rarity: 'Covert',
    rarityColor: '#eb4b4b',
    rarityRank: 6,
    exterior: 'Minimal Wear',
    statTrak: true,
    tradable: false,
    imageUrl: IMAGE + 'm4a1s-printstream/360fx360f',
  }),
  inventoryItem(3, {
    name: 'Souvenir AWP | Asiimov',
    marketHashName: 'Souvenir AWP | Asiimov (Battle-Scarred)',
    itemType: 'Covert Sniper Rifle',
    weaponType: 'AWP',
    rarity: 'Covert',
    rarityColor: '#eb4b4b',
    rarityRank: 6,
    exterior: 'Battle-Scarred',
    souvenir: true,
    imageUrl: IMAGE + 'awp-asiimov/360fx360f',
  }),
  ...[4, 5, 6].map((id) =>
    inventoryItem(id, {
      ...plain,
      classId: '77',
      name: 'Fracture Case',
      marketHashName: 'Fracture Case',
      itemType: 'Base Grade Container',
      category: 'case',
      rarity: 'Base Grade',
      rarityColor: '#b0c3d9',
      rarityRank: 1,
      statTrak: false,
      imageUrl: IMAGE + 'missing/360fx360f',
    })
  ),
  inventoryItem(7, {
    ...plain,
    name: '2020 Service Medal',
    marketHashName: '2020 Service Medal',
    itemType: 'Extraordinary Collectible',
    category: 'collectible',
    rarity: 'Extraordinary',
    rarityColor: '#eb4b4b',
    rarityRank: 6,
    tradable: false,
    marketable: false,
    imageUrl: null,
    imageUrlLarge: null,
    descriptions: [{ text: '<img src=x onerror=alert(1)>', color: null }],
  }),
  inventoryItem(8, {
    ...plain,
    name: null,
    marketHashName: null,
    itemType: null,
    category: 'other',
    rarity: null,
    rarityColor: null,
    rarityRank: null,
    statTrak: null,
    souvenir: null,
    tradable: null,
    marketable: null,
    imageUrl: null,
    imageUrlLarge: null,
    descriptions: [],
    tags: [],
  }),
]

export function inventoryBody(items: InventoryItem[], extra: Partial<Inventory> = {}): Inventory {
  return {
    source: 'steam-community',
    steamId: '76561198000000001',
    status: 'complete',
    partialReason: null,
    truncated: false,
    stale: false,
    syncedAt: new Date().toISOString(),
    refreshAvailableIn: 0,
    reportedCount: items.length,
    hiddenCount: 0,
    lastError: null,
    summary: {
      uniqueAssets: items.length,
      totalQuantity: items.reduce((sum, item) => sum + item.quantity, 0),
      undescribedAssets: 0,
      categories: {},
    },
    items,
    ...extra,
  }
}

/** Answers Steam's image host locally so no test touches the network. */
export async function mockSteamImages(page: Page) {
  await page.route('https://community.fastly.steamstatic.com/**', (route) => {
    const name = new URL(route.request().url()).pathname.split('/')[3]
    return name === 'missing'
      ? route.fulfill({ status: 404 })
      : route.fulfill({ path: `apps/mobile/public/skins/${name}.png` })
  })
}
