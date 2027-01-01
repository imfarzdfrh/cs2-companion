<script setup lang="ts">
import { UsersRound, Plus, ChevronDown, Check } from 'lucide-vue-next'
import { avatarInitial } from '../utils/profile'
type Account = { steamId: string; nickname: string; avatar: string }
const store = useCompanion()
const route = useRoute()
const router = useRouter()
const expanded = ref(false)
const accounts = ref<Account[]>([])
const pending = ref('')
const error = ref('')
const disabled = computed(() => !!pending.value || store.loggingOut || store.sessionUncertain)
async function load() {
  const identity = store.profile?.steamId
  pending.value = 'list'
  error.value = ''
  try {
    const rows = await store.api<Account[]>('/v1/accounts/steam')
    if (identity === store.profile?.steamId && rows.some((row) => row.steamId === identity))
      accounts.value = rows
    else window.location.reload()
  } catch {
    error.value = 'Could not load accounts. Close and reopen to retry.'
  } finally {
    pending.value = ''
  }
}
function toggle() {
  expanded.value = !expanded.value
  if (expanded.value) void load()
}
async function choose(id?: string) {
  if (disabled.value) return
  pending.value = id || 'add'
  error.value = ''
  try {
    if (!id) {
      const { url } = await store.api<{ url: string }>('/v1/accounts/steam/add', 'POST')
      if (new URL(url).origin !== 'https://steamcommunity.com') throw new Error()
      window.location.assign(url)
    } else {
      await store.api('/v1/accounts/steam/' + id + '/switch', 'POST')
      notifySessionChange()
      window.location.reload()
    }
  } catch {
    pending.value = ''
    error.value = id
      ? 'Switch unconfirmed. Reload to check your active account.'
      : 'Could not open Steam. Try again.'
  }
}
function restore(event: PageTransitionEvent) {
  if (event.persisted) window.location.reload()
}
onMounted(() => {
  window.addEventListener('pageshow', restore)
  const result = route.query.account
  if (result === 'existing' || result === 'added') {
    notifySessionChange()
    store.message(
      result === 'added'
        ? 'Steam account added'
        : 'Already saved. To add another account, change accounts on Steam.'
    )
    void router.replace('/profile')
    toggle()
  }
})
onUnmounted(() => window.removeEventListener('pageshow', restore))
watch(
  () => store.profile?.steamId,
  () => {
    expanded.value = false
    accounts.value = []
  }
)
</script>
<template>
  <div class="panel switcher">
    <button
      class="trigger"
      type="button"
      :aria-expanded="expanded"
      aria-controls="steam-list"
      :disabled="disabled"
      @click="toggle"
    >
      <UsersRound :size="19" aria-hidden="true" />Switch account<ChevronDown
        :size="17"
        aria-hidden="true"
      />
    </button>
    <div v-show="expanded" id="steam-list">
      <p v-if="pending === 'list'" role="status">Loading accounts…</p>
      <template v-else>
        <button
          v-for="row in accounts"
          :key="row.steamId"
          type="button"
          class="steam-choice"
          :disabled="disabled || row.steamId === store.profile?.steamId"
          @click="choose(row.steamId)"
        >
          <span class="portrait" aria-hidden="true">
            {{ avatarInitial(row.nickname) || '•' }}
            <img
              v-if="row.avatar"
              :src="row.avatar"
              alt=""
              referrerpolicy="no-referrer"
              @error="row.avatar = ''"
            />
          </span>
          <span class="details"
            ><strong>{{ row.nickname || 'Steam account' }}</strong
            ><small>{{ row.steamId }}</small></span
          >
          <span v-if="row.steamId === store.profile?.steamId" class="active-label"
            ><Check :size="14" aria-hidden="true" />Active</span
          >
          <span v-else>{{ pending === row.steamId ? 'Switching…' : 'Switch' }}</span>
        </button>
        <button type="button" class="add" :disabled="disabled" @click="choose()">
          <Plus :size="17" aria-hidden="true" />{{
            pending === 'add' ? 'Opening Steam…' : 'Add Steam account'
          }}
        </button>
        <p>
          Choose another account on Steam. Anyone using this session can switch accounts. Signing
          out clears them all.
        </p>
      </template>
      <p v-if="error" role="alert">{{ error }}</p>
    </div>
  </div>
</template>
<style scoped>
.switcher {
  padding: 4px 16px;
}
.switcher button {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  min-height: 48px;
  color: var(--profile-gold);
  font-weight: 600;
  font-size: 15px;
}
.trigger svg:last-child {
  margin-left: auto;
}
.trigger[aria-expanded='true'] svg:last-child {
  transform: rotate(180deg);
}
.steam-choice,
.add {
  border-top: 1px solid var(--profile-line);
  padding: 12px 0;
}
.portrait {
  position: relative;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  overflow: hidden;
  border-radius: 50%;
  background: var(--profile-surface-2);
}
.portrait img {
  position: absolute;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.details {
  min-width: 0;
  flex: 1;
  text-align: left;
  color: var(--profile-text);
  overflow-wrap: anywhere;
}
.details small,
.switcher p {
  display: block;
  color: var(--profile-muted);
  font-size: 13px;
  font-weight: 400;
  line-height: 1.45;
}
.active-label {
  display: flex;
  align-items: center;
  gap: 3px;
  color: var(--profile-text);
}
.switcher p {
  margin: 0 0 12px;
}
.switcher [role='alert'] {
  color: var(--profile-gold);
}
</style>
