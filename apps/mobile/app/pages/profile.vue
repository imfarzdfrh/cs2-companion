<script setup lang="ts">
import type { Theme } from '../../../../packages/types'
const session = useSession()
const busy = ref(false)
const message = ref('')
const error = ref('')
const syncAlerts = ref(session.profile?.settings.sync_alerts ?? true)
if (session.state === 'demo') {
  try { syncAlerts.value = JSON.parse(localStorage.getItem('cs2-v2-preferences') || '{}').sync_alerts !== false } catch { /* default */ }
}
const selected = ref<Theme>(session.theme)
async function perform(action: () => Promise<void>, success: string) {
  if (busy.value) return
  busy.value = true
  message.value = ''
  error.value = ''
  try { await action(); message.value = success }
  catch (cause) { error.value = (cause as Error).message }
  finally { busy.value = false }
}
</script>
<template>
  <section class="stack">
    <span class="eyebrow">Account & settings</span><h1>Profile</h1>
    <div class="panel stack"><h2>{{ session.profile?.nickname || 'Demo player' }}</h2><small>{{ session.profile?.steamId || 'No real account connected' }}</small>
      <template v-if="session.state === 'live'"><p>FACEIT: {{ session.profile?.faceitId || 'Not associated' }}</p>
        <button :disabled="busy" @click="perform(() => session.linkFaceit(!session.profile?.faceitId), 'Account association updated')">{{ session.profile?.faceitId ? 'Unlink FACEIT' : 'Associate FACEIT' }}</button>
        <small>Public SteamID association, not FACEIT OAuth authorization.</small>
      </template>
      <button v-else-if="!session.native" class="primary" @click="session.beginLogin()">Connect Steam</button>
    </div>
    <div class="panel stack"><h2>Preferences</h2><label>Theme<select v-model="selected"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></label>
      <label class="row">In-app sync notices<input v-model="syncAlerts" type="checkbox" /></label>
      <button :disabled="busy" @click="perform(() => session.savePreferences({ theme: selected, sync_alerts: syncAlerts }), 'Preferences saved')">Save preferences</button>
    </div>
    <div class="panel stack"><h2>Capabilities</h2><small>Native login, device push, real inventory and remote match acceptance are not available.</small></div>
    <p v-if="error" role="alert" class="error">{{ error }}</p><p v-if="message" role="status">{{ message }}</p>
    <button :disabled="busy" @click="perform(session.logout, 'Signed out')">{{ session.state === 'demo' ? 'Exit demo' : 'Sign out' }}</button>
  </section>
</template>
