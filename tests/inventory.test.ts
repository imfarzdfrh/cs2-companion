import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  activeFilterCount,
  defaultFilters,
  describeFailure,
  filterEntries,
  filterOptions,
  formatAgo,
  formatWait,
  groupChips,
  safeInspectLink,
  safeSteamUrl,
  sortEntries,
  stackItems,
  type InventoryFilters,
  type InventorySort,
} from '../apps/mobile/app/utils/inventory.ts'
import { inventoryItem, mixedItems } from './e2e/support/inventory.ts'

const entries = stackItems(mixedItems)
const find = (filters: Partial<InventoryFilters>) =>
  filterEntries(entries, { ...defaultFilters(), ...filters }).map((entry) => entry.key)
const sorted = (sort: InventorySort) => sortEntries(entries, sort).map((entry) => entry.key)

test('only interchangeable assets are stacked', () => {
  assert.equal(entries.length, 6)
  const cases = entries.find((entry) => entry.item.name === 'Fracture Case')!
  assert.deepEqual([cases.quantity, cases.assetIds], [3, ['4', '5', '6']])
  // Same skin, different wear: two cards.
  const skins = [inventoryItem(1, { classId: '1' }), inventoryItem(2, { classId: '1' })]
  assert.equal(stackItems(skins).length, 2)
  const unknown = [inventoryItem(1, { name: null }), inventoryItem(2, { name: null, classId: '1001' })]
  assert.equal(stackItems(unknown).length, 2)
  assert.equal(stackItems([inventoryItem(1, { quantity: 9 })])[0]!.quantity, 9)
})

test('chip counts add up to the total and lose nothing', () => {
  const chips = Object.fromEntries(groupChips(entries).map((chip) => [chip.id, chip.count]))
  assert.equal(chips.all, 8)
  assert.deepEqual(
    [chips.weapons, chips.cases, chips.collectibles, chips.other, chips.knives],
    [3, 3, 1, 1, 0]
  )
  const { all, ...rest } = chips
  assert.equal(Object.values(rest).reduce((sum, count) => sum + count, 0), all)
})

test('search ignores case, order, symbols and separators', () => {
  assert.deepEqual(find({ query: 'redline ak-47' }), ['1'])
  assert.deepEqual(find({ query: 'StatTrak M4A1-S Printstream' }), ['2'])
  assert.deepEqual(find({ query: '  CASE ' }), ['4'])
  assert.deepEqual(find({ query: '.*' }), [])
})

test('filters combine, and unknown values match neither yes nor no', () => {
  assert.deepEqual(find({ group: 'cases' }), ['4'])
  assert.deepEqual(find({ rarity: 'Covert' }), ['2', '3'])
  assert.deepEqual(find({ rarity: 'Covert', statTrak: true }), ['2'])
  assert.deepEqual(find({ souvenir: true }), ['3'])
  assert.deepEqual(find({ exterior: 'Field-Tested' }), ['1'])
  assert.deepEqual(find({ tradable: 'no' }), ['2', '7'])
  assert.deepEqual(find({ marketable: 'no' }), ['7'])
  assert.ok(!find({ tradable: 'yes' }).includes('8'))
  assert.equal(activeFilterCount({ ...defaultFilters(), query: 'x', rarity: 'Covert', souvenir: true }), 2)
})

test('sorting is stable, keeps nameless items last and never mutates its input', () => {
  const before = entries.map((entry) => entry.key)
  assert.deepEqual(sorted('default'), before)
  assert.deepEqual(sorted('name-asc'), ['7', '1', '4', '3', '2', '8'])
  assert.deepEqual(sorted('name-desc'), ['2', '3', '4', '1', '7', '8'])
  assert.deepEqual(sorted('rarity'), ['7', '3', '2', '1', '4', '8'])
  assert.equal(sorted('quantity')[0], '4')
  assert.deepEqual(sorted('category'), ['1', '3', '2', '4', '7', '8'])
  assert.deepEqual(entries.map((entry) => entry.key), before)
})

test('filter options come from the inventory, best rarity and best wear first', () => {
  const { rarities, exteriors } = filterOptions(entries)
  assert.deepEqual(rarities, ['Covert', 'Extraordinary', 'Classified', 'Base Grade'])
  assert.deepEqual(exteriors, ['Minimal Wear', 'Field-Tested', 'Battle-Scarred'])
})

test('only complete Steam links reach an href or src', () => {
  const good = 'steam://run/730//+csgo_econ_action_preview%20AB12'
  assert.equal(safeInspectLink(good), good)
  for (const bad of ['javascript:alert(1)', good + ';quit', good + '%20+quit', good.replace('730', '440'), null]) {
    assert.equal(safeInspectLink(bad), null)
  }
  assert.ok(safeSteamUrl('https://steamcommunity.com/market/listings/730/X', 'market'))
  assert.ok(safeSteamUrl('https://community.fastly.steamstatic.com/economy/image/x', 'image'))
  for (const bad of [
    'http://steamcommunity.com/market/listings/730/X',
    'https://steamcommunity.com.evil.test/market/listings/730/X',
    'https://steamcommunity.com/login',
    'nonsense',
  ]) {
    assert.equal(safeSteamUrl(bad, 'market'), null)
  }
  assert.equal(safeSteamUrl('https://evilsteamstatic.com/economy/image/x', 'image'), null)
})

test('every failure has its own text and unknown codes fall back', () => {
  assert.match(describeFailure('inventory_private').text, /privacy/)
  assert.match(describeFailure('steam_rate_limited').title, /limiting/)
  assert.match(describeFailure('provider_disabled').title, /turned off/)
  assert.match(describeFailure('inventory_refused_unknown').title, /refused/)
  assert.match(describeFailure('steam_payload_too_large').title, /oversized/)
  assert.match(describeFailure('daily_budget_exhausted').title, /budget/)
  assert.equal(describeFailure('__proto__').code, 'unknown')
})

test('times read naturally', () => {
  assert.equal(formatAgo(0, 30_000), 'just now')
  assert.equal(formatAgo(0, 5 * 60_000), '5 min ago')
  assert.equal(formatAgo(0, 3 * 3_600_000), '3 h ago')
  assert.equal(formatAgo(0, 50 * 3_600_000), '2 d ago')
  // A phone clock that runs behind must not show a negative age.
  assert.equal(formatAgo(60_000, 0), 'just now')
  assert.deepEqual([formatWait(12.2), formatWait(120.4)], ['13 s', '2 min'])
})

test('thousands of items are filtered and sorted quickly', () => {
  const many = stackItems(Array.from({ length: 10_000 }, (_, n) => inventoryItem(n)))
  const started = performance.now()
  sortEntries(filterEntries(many, { ...defaultFilters(), query: 'redline' }), 'rarity')
  assert.ok(performance.now() - started < 1000)
})
