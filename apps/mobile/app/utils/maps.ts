const mapNames: Record<string, string> = {
  dust2: 'Dust II', dustii: 'Dust II', mirage: 'Mirage', inferno: 'Inferno',
  ancient: 'Ancient', anubis: 'Anubis', nuke: 'Nuke', overpass: 'Overpass',
  train: 'Train', vertigo: 'Vertigo', cache: 'Cache', office: 'Office', italy: 'Italy',
}
const images: Record<string, string> = {
  dust2: 'dust2.jpg', dustii: 'dust2.jpg', mirage: 'mirage.webp', inferno: 'inferno.webp',
  ancient: 'ancient.webp', anubis: 'anubis.webp', nuke: 'nuke.webp',
  overpass: 'overpass.webp', train: 'train.webp', vertigo: 'vertigo.webp', cache: 'cache.webp',
}
function mapKey(map?: string | null): string {
  return (map || '').toLowerCase().replace(/[^a-z0-9]/g, '').replace(/^(de|cs)(?=[a-z])/, '')
}
export function mapBanner(map?: string | null): string | null {
  const image = images[mapKey(map)]
  return image ? `/banners/${image}` : null
}
export function mapName(map?: string | null): string {
  if (!map) return 'Map unavailable'
  return mapNames[mapKey(map)] || map.replace(/^(de|cs)_/i, '').replace(/_/g, ' ').replace(/\b\w/g, (letter) => letter.toUpperCase())
}
