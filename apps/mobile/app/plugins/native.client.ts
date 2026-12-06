import { Capacitor } from '@capacitor/core'
import { App } from '@capacitor/app'
export default defineNuxtPlugin(() => {
  if (!Capacitor.isNativePlatform()) return
  document.documentElement.classList.add('native-shell')
  const router = useRouter()
  function open(url: string) {
    // Only the explicit, non-authentication notification route is supported.
    if (url === 'cs2companion://open/notifications') void router.push('/notifications')
  }
  void App.addListener('backButton', ({ canGoBack }) => {
    if (canGoBack) router.back()
    else void App.minimizeApp()
  })
  void App.addListener('appUrlOpen', ({ url }) => open(url))
  void App.getLaunchUrl().then(result => { if (result?.url) open(result.url) }).catch(() => { /* optional launch URL */ })
})
