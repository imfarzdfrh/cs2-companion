import { Capacitor } from '@capacitor/core'
import { App } from '@capacitor/app'
export default defineNuxtPlugin(() => {
  if (!Capacitor.isNativePlatform()) return
  const router = useRouter()
  void App.addListener('backButton', ({ canGoBack }) => {
    if (canGoBack) router.back()
    else void App.minimizeApp()
  })
  void App.addListener('appUrlOpen', ({ url }) => {
    if (url === 'cs2companion://open/notifications') void router.push('/notifications')
  })
})
