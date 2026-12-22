import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mapBanner, mapName, mapStatRows } from '../apps/mobile/app/utils/maps.ts'

test('known FACEIT map identifiers resolve to actual images and readable names', () => {
  assert.equal(mapName('de_inferno'), 'Inferno')
  assert.equal(mapName('de_dust2'), 'Dust II')
  assert.equal(mapName('de_mirage'), 'Mirage')
  assert.equal(mapBanner('de_inferno'), '/banners/inferno.webp')
  assert.equal(mapBanner('de_ancient'), '/banners/ancient.webp')
})
test('unknown maps never receive a misleading picture', () => {
  assert.equal(mapBanner('de_future'), null)
  assert.equal(mapName(null), 'Map unavailable')
  assert.equal(mapName('de_future'), 'Future')
})

test('map segments become rows with only the values FACEIT sent', () => {
  const rows = mapStatRows([
    { type: 'Map', mode: '5v5', label: 'de_nuke', stats: { Matches: '4' } },
    {
      type: 'Map',
      mode: '5v5',
      label: 'de_mirage',
      stats: { Matches: '12', 'Win Rate %': '58', 'Average K/D Ratio': '1.20' },
    },
    { type: 'Map', mode: 'Wingman', label: 'de_inferno', stats: { Matches: '99' } },
    { type: 'Other', label: 'ignored', stats: {} },
    { type: 'Map', label: 'no-stats' },
  ])
  assert.deepEqual(rows, [
    { name: 'Mirage', matches: 12, winRate: 58, kd: '1.20' },
    { name: 'Nuke', matches: 4, winRate: null, kd: null },
  ])
  assert.deepEqual(mapStatRows(undefined), [])
})
