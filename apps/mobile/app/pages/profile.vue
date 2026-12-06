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
const confirmDeletion = ref(false)
const confirmation = ref('')
async function exportData() {
  const data = await session.api<unknown>('/account/export')
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }))
  const anchor = document.createElement('a')
  anchor.href = url
  anchor.download = 'cs2-companion-account.json'
  document.body.appendChild(anchor)
  anchor.click()
  anchor.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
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
  <section class="stack page-stack">
    <div class="page-intro"><span class="eyebrow">Account & settings</span><h1>Profile</h1></div>
    <div class="panel stack"><div class="profile-top"><div class="avatar"><img v-if="session.profile?.avatar" :src="session.profile.avatar" alt="" /><span v-else>{{ (session.profile?.nickname || 'D').slice(0,1).toUpperCase() }}</span></div><div><h2>{{ session.profile?.nickname || 'Demo player' }}</h2><small>{{ session.profile?.steamId || 'No real account connected' }}</small></div></div>
      <template v-if="session.state === 'live'"><div class="account-line"><div><strong>FACEIT</strong><p class="muted">{{ session.profile?.faceitId ? 'Associated' : 'Not associated' }}</p></div>
        <button :disabled="busy" @click="perform(() => session.linkFaceit(!session.profile?.faceitId), 'Account association updated')">{{ session.profile?.faceitId ? 'Unlink FACEIT' : 'Associate FACEIT' }}</button></div>
        <small>Public SteamID association, not FACEIT OAuth authorization.</small>
      </template>
      <button v-else-if="!session.native" class="primary" @click="session.beginLogin()">Connect Steam</button>
    </div>
    <div class="panel stack"><span class="eyebrow">Personalize</span><h2>Preferences</h2><div class="stack"><label for="profile-theme">Theme</label><select id="profile-theme" v-model="selected"><option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option></select></div>
      <label class="row">In-app sync notices<input v-model="syncAlerts" type="checkbox" /></label>
      <button :disabled="busy" @click="perform(() => session.savePreferences({ theme: selected, sync_alerts: syncAlerts }), 'Preferences saved')">Save preferences</button>
    </div>
    <div v-if="session.state === 'live'" class="panel stack"><span class="eyebrow">Privacy</span><h2>Your data</h2><p class="muted">Export local companion data or permanently delete this account and its stored records. Your Steam and FACEIT accounts are unaffected.</p><button :disabled="busy" @click="perform(exportData, 'Export prepared')">Export account data</button><button class="danger-button" :disabled="busy" @click="confirmDeletion = !confirmDeletion; confirmation = ''">{{ confirmDeletion ? 'Cancel deletion' : 'Delete account' }}</button><div v-if="confirmDeletion" class="stack"><label>Type DELETE to confirm<input v-model="confirmation" autocomplete="off" /></label><button class="danger-button" :disabled="busy || confirmation !== 'DELETE'" @click="perform(session.deleteAccount, 'Account deleted')">Permanently delete account</button></div></div><div class="panel stack"><h2>Capabilities</h2><small>Native login, device push, real inventory and remote match acceptance are not available.</small></div>
    <p v-if="error" role="alert" class="error">{{ error }}</p><p v-if="message" role="status">{{ message }}</p>
    <button :disabled="busy" @click="perform(session.logout, 'Signed out')">{{ session.state === 'demo' ? 'Exit demo' : 'Sign out' }}</button>
  </section>
</template>
