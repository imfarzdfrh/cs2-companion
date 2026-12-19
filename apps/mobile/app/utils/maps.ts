/** Only use bundled, explicitly mapped assets; unknown maps retain their neutral fallback. */
export function mapBanner(map?: string | null): string | null {
  const key = (map || '').toLowerCase().replace(/[^a-z0-9]/g, '').replace(/^de/, '')
  if (key === 'dust2' || key === 'dustii') return '/banners/dust2.jpg'
  if (key === 'mirage') return '/banners/mirage.webp'
  return null
}
