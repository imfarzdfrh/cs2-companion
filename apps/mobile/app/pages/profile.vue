<script setup lang="ts">
import { ChevronRight, ExternalLink, LogOut, Radio, ShieldCheck } from 'lucide-vue-next'
import { ApiError } from '../../../../packages/api-client'
const store = useCompanion(),
  sound = ref(true),
  vibration = ref(true),
  busy = ref(false)
async function connect() {
  busy.value = true
  try {
    await store.api('/v1/accounts/faceit', 'POST')
    if (await store.refreshProfile()) {
      store.message('FACEIT public account linked using your verified SteamID')
    } else {
      // Refresh discarded because the session changed while it was in
      // flight (e.g. signed out) — do not claim the link succeeded.
      store.message(
        'FACEIT link was not confirmed because the session changed. Please sign in again.'
      )
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) {
      store.message(
        'No FACEIT CS2 account found for this Steam account. Check the account linked in FACEIT and try again.'
      )
    } else if (e instanceof ApiError && e.status === 503) {
      store.message(
        'FACEIT is not configured or is temporarily unavailable. Check the server configuration and try again.'
      )
    } else {
      store.message((e as Error).message || 'Could not connect FACEIT. Please try again.')
    }
  } finally {
    busy.value = false
  }
}
// Unlinking hides stats and match history, so it takes a second, explicit tap.
const confirmingUnlink = ref(false)
const unlinking = ref(false)
const connectButton = ref<HTMLButtonElement>()
const unlinkButton = ref<HTMLButtonElement>()
const cancelButton = ref<HTMLButtonElement>()
async function askUnlink() {
  confirmingUnlink.value = true
  await nextTick()
  cancelButton.value?.focus()
}
async function cancelUnlink() {
  confirmingUnlink.value = false
  await nextTick()
  unlinkButton.value?.focus()
}
async function disconnect() {
  unlinking.value = true
  try {
    await store.api('/v1/accounts/faceit', 'DELETE')
    confirmingUnlink.value = false
    await store.refreshProfile()
    await nextTick()
    connectButton.value?.focus()
  } catch (e) {
    store.message((e as Error).message)
  } finally {
    unlinking.value = false
  }
}
// The linked FACEIT nickname is only returned by /v1/stats. It is optional:
// if the lookup fails, the row still says an account is linked.
const faceitName = ref<string | null>(null)
const nameLoading = ref(false)
let nameVersion = 0
async function loadFaceitName() {
  const version = ++nameVersion
  faceitName.value = null
  nameLoading.value = !!store.profile?.faceitId
  if (!store.profile?.faceitId) return
  try {
    const stats = await store.stats()
    if (version === nameVersion) faceitName.value = stats.nickname || null
  } catch {
    // Intentionally silent; see above.
  } finally {
    if (version === nameVersion) nameLoading.value = false
  }
}
watch(() => store.profile?.faceitId, loadFaceitName)
async function save() {
  try {
    await store.api('/v1/settings', 'PUT', {
      sound: sound.value,
      vibration: vibration.value,
      sync_alerts: true,
      theme: store.theme,
    })
    store.message('Preferences saved')
  } catch (e) {
    store.message((e as Error).message)
  }
}
function syncPreferences() {
  const raw: unknown = store.profile?.settings
  const prefs: { sound?: unknown; vibration?: unknown } =
    raw && typeof raw === 'object' && !Array.isArray(raw)
      ? (raw as { sound?: unknown; vibration?: unknown })
      : {}
  sound.value = prefs.sound !== false
  vibration.value = prefs.vibration !== false
}
onMounted(() => {
  syncPreferences()
  void loadFaceitName()
})
watch(() => store.profile?.settings, syncPreferences)
</script>
<template>
  <section class="page profile-page">
    <h1>Your profile</h1>
    <div class="profile-card panel identity">
      <div class="avatar large">
        <img v-if="store.profile?.avatar" :src="store.profile.avatar" alt="Steam avatar" /><span
          v-else
          >{{ (store.profile?.nickname || 'S').charAt(0).toUpperCase() }}</span
        >
      </div>
      <div>
        <h2>{{ store.profile?.nickname }}</h2>
        <p class="steam-id">SteamID {{ store.profile?.steamId }}</p>
        <span class="pill">STEAM VERIFIED</span>
      </div>
    </div>

    <div class="section-title"><h2>Connected accounts</h2></div>
    <div class="panel accounts">
      <div class="settings-row">
        <ShieldCheck aria-hidden="true" />
        <div>
          <strong>Steam</strong
          ><small>{{ store.profile ? 'Connected securely' : 'Not connected' }}</small>
        </div>
      </div>
      <div>
        <div class="settings-row">
          <span class="faceit-mark" aria-hidden="true">F</span>
          <div>
            <strong>FACEIT</strong
            ><small>{{
              store.profile?.faceitId ? 'Public account associated' : 'Connect using your SteamID'
            }}</small>
          </div>
          <button
            v-if="store.profile && !store.profile.faceitId"
            ref="connectButton"
            type="button"
            class="row-action connect"
            :disabled="busy"
            @click="connect"
          >
            {{ busy ? '…' : 'Connect' }}
          </button>
          <button
            v-else-if="store.profile?.faceitId && !confirmingUnlink"
            ref="unlinkButton"
            type="button"
            class="row-action"
            @click="askUnlink"
          >
            Unlink
          </button>
        </div>
        <div v-if="store.profile?.faceitId" class="faceit-identity">
          <div>
            <small>Linked account</small>
            <strong>{{ faceitName ?? (nameLoading ? 'Loading…' : 'Name unavailable') }}</strong>
          </div>
          <a
            v-if="faceitName"
            :href="'https://www.faceit.com/en/players/' + encodeURIComponent(faceitName)"
            target="_blank"
            rel="noopener noreferrer"
            >View on FACEIT <ExternalLink :size="14" aria-hidden="true"
          /></a>
        </div>
        <div
          v-if="confirmingUnlink"
          class="confirm-unlink"
          role="group"
          aria-label="Confirm unlinking FACEIT"
          @keydown.esc="cancelUnlink"
        >
          <p>Unlink FACEIT? Your stats and match history stay hidden until you connect again.</p>
          <div class="confirm-actions">
            <button ref="cancelButton" type="button" class="button secondary" @click="cancelUnlink">
              Cancel
            </button>
            <button type="button" class="button danger" :disabled="unlinking" @click="disconnect">
              Unlink FACEIT
            </button>
          </div>
        </div>
      </div>
    </div>
    <p class="account-hint">
      FACEIT data is matched using your verified Steam ID. This is a public data lookup, not a
      FACEIT sign-in.
    </p>

    <div class="section-title"><h2>Appearance</h2></div>
    <div class="segmented" role="group" aria-label="Theme">
      <button
        v-for="t in ['dark', 'light', 'system']"
        :key="t"
        type="button"
        :class="{ active: store.theme === t }"
        :aria-pressed="store.theme === t"
        @click="store.setTheme(t)"
      >
        {{ t }}
      </button>
    </div>

    <div class="panel">
      <div class="panel-heading"><h2>Notification preferences</h2></div>
      <label class="settings-row"><span>Sound</span><input v-model="sound" type="checkbox" /></label
      ><label class="settings-row"
        ><span>Vibration</span><input v-model="vibration" type="checkbox"
      /></label>
      <p class="fine-print">Preferences are saved. Device push delivery is not configured.</p>
      <button class="button secondary" type="button" @click="save">Save preferences</button>
    </div>

    <div class="link-list">
      <NuxtLink to="/companion">
        <Radio :size="20" aria-hidden="true" />
        <span><strong>Match companion capabilities</strong></span>
        <ChevronRight :size="16" aria-hidden="true" />
      </NuxtLink>
    </div>

    <div v-if="store.sessionUncertain" class="panel error" role="alert">
      <p>
        Sign-out status unconfirmed — the server may already have ended this session. Nothing was
        cleared on this device. Use Sign out below to retry confirmation.
      </p>
    </div>
    <button
      class="button secondary sign-out"
      type="button"
      :disabled="store.loggingOut"
      @click="store.logout()"
    >
      <LogOut :size="18" aria-hidden="true" /> Sign out
    </button>
    <p class="fine-print centered">CS2 COMPANION · FOUNDATION 0.1.0</p>
  </section>
</template>
