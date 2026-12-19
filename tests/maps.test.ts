import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mapBanner, mapName } from '../apps/mobile/app/utils/maps.ts'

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
