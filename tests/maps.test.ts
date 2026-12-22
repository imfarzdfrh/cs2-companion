import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mapBanner, mapName, mapStatGroups } from '../apps/mobile/app/utils/maps.ts'
import { statNumber, statPercent, statText } from '../apps/mobile/app/utils/stats.ts'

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

const segment = (label: string, mode: string | undefined, stats: Record<string, unknown>) => ({
  type: 'Map',
  mode,
  label,
  stats,
})

test('5v5 map segments are preferred and kept apart from other modes', () => {
  const groups = mapStatGroups([
    segment('de_inferno', 'Wingman', { Matches: '99' }),
    segment('de_nuke', '5v5', { Matches: '4' }),
    segment('de_mirage', '5v5', {
      Matches: '12',
      'Win Rate %': '58',
      'Average K/D Ratio': '1.20',
    }),
    { type: 'Other', label: 'ignored', stats: {} },
    { type: 'Map', label: 'no-stats' },
  ])
  assert.deepEqual(groups, [
    {
      mode: '5v5',
      rows: [
        { name: 'Mirage', matches: 12, winRate: 58, kd: '1.20' },
        { name: 'Nuke', matches: 4, winRate: null, kd: null },
      ],
    },
  ])
  assert.deepEqual(mapStatGroups(undefined), [])
})

test('without 5v5 every mode is its own group, most played first', () => {
  const groups = mapStatGroups([
    segment('de_nuke', undefined, { Matches: '1' }),
    segment('de_inferno', 'Wingman', { Matches: '7' }),
    segment('de_mirage', 'Wingman', { Matches: '3' }),
  ])
  assert.deepEqual(
    groups.map((group) => [group.mode, group.rows.map((row) => row.name)]),
    [
      ['Wingman', ['Inferno', 'Mirage']],
      [null, ['Nuke']],
    ]
  )
})

test('a repeated map segment is kept as sent, not summed', () => {
  const [group] = mapStatGroups([
    segment('de_mirage', '5v5', { Matches: '2' }),
    segment('de_mirage', '5v5', { Matches: '5' }),
  ])
  assert.deepEqual(
    group!.rows.map((row) => row.matches),
    [5, 2]
  )
})

test('blank and non-numeric statistics are missing, never zero', () => {
  for (const value of ['', '   ', null, undefined, 'n/a', Number.NaN, {}, []]) {
    assert.equal(statNumber(value), null)
    assert.equal(statPercent(value), null)
  }
  assert.equal(statNumber('0'), 0)
  assert.equal(statPercent(0), '0%')
  assert.equal(statPercent(' 48.5 '), '48.5%')
  assert.equal(statText('   '), null)
  assert.equal(statText('1.20'), '1.20')
  const [group] = mapStatGroups([
    segment('de_nuke', '5v5', { Matches: '', 'Win Rate %': ' ', 'Average K/D Ratio': '' }),
  ])
  assert.deepEqual(group!.rows, [{ name: 'Nuke', matches: null, winRate: null, kd: null }])
})
