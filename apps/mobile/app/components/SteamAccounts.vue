<script setup lang="ts">
import { UsersRound, Plus, ChevronDown, Check, Trash2 } from 'lucide-vue-next'
import { avatarInitial } from '../utils/profile'
type Account = { steamId: string; nickname: string; avatar: string }
// Server-enforced bound (STEAM_ACCOUNTS_MAX_PER_SESSION), reported by
// GET /v1/accounts/steam as maxAccounts. The pre-load fallback only covers
// the first paint before the list arrives; the server value always wins.
const maxAccounts = ref(5)
const store = useCompanion()
const route = useRoute()
const router = useRouter()
const expanded = ref(false)
const accounts = ref<Account[]>([])
const pending = ref('')
const error = ref('')
const confirmingRemove = ref('')
const trigger = ref<HTMLButtonElement>()
const cancelRemove = ref<HTMLButtonElement>()
const disabled = computed(() => !!pending.value || store.loggingOut || store.sessionUncertain)
// Loading the list must not disable the trigger: a disabled button drops
// keyboard focus to <body>, which would strand Escape handling outside the
// switcher. Switching/removing still disables everything.
const triggerDisabled = computed(
  () =>
    store.loggingOut ||
    store.sessionUncertain ||
    (pending.value !== '' && pending.value !== 'list')
)
// Avatars come from the verified Steam profile; render only https images so a
// stored value can never become an active-content or credential URL.
function avatarUrl(row: Account) {
  return row.avatar.startsWith('https://') ? row.avatar : ''
}
async function load() {
  const identity = store.profile?.steamId
  pending.value = 'list'
  error.value = ''
  try {
    const result = await store.api<{ accounts: Account[]; maxAccounts?: number }>(
      '/v1/accounts/steam'
    )
    const rows = Array.isArray(result?.accounts) ? result.accounts : []
    if (typeof result?.maxAccounts === 'number' && result.maxAccounts > 0)
      maxAccounts.value = result.maxAccounts
    if (identity === store.profile?.steamId && rows.some((row) => row.steamId === identity))
      accounts.value = rows
    else window.location.reload()
  } catch {
    error.value = 'Could not load accounts. Close and reopen to retry.'
  } finally {
    if (pending.value === 'list') pending.value = ''
  }
}
function toggle() {
  expanded.value = !expanded.value
  confirmingRemove.value = ''
  if (expanded.value) void load()
}
function collapse() {
  expanded.value = false
  confirmingRemove.value = ''
  void nextTick(() => trigger.value?.focus())
}
function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Escape' && expanded.value) {
    event.preventDefault()
    collapse()
  }
}
async function choose(id?: string) {
  if (disabled.value) return
  pending.value = id || 'add'
  error.value = ''
  confirmingRemove.value = ''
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
async function askRemove(row: Account) {
  confirmingRemove.value = row.steamId
  await nextTick()
  cancelRemove.value?.focus()
}
function cancelRemoveAccount() {
  if (pending.value) return
  confirmingRemove.value = ''
  void nextTick(() => trigger.value?.focus())
}
async function removeAccount(row: Account) {
  if (disabled.value || confirmingRemove.value !== row.steamId) return
  pending.value = 'remove:' + row.steamId
  error.value = ''
  try {
    await store.api('/v1/accounts/steam/' + row.steamId, 'DELETE')
    notifySessionChange()
    window.location.reload()
  } catch {
    pending.value = ''
    error.value =
      'Removal unconfirmed. The account may still be saved — reload to check.'
  }
}
function restore(event: PageTransitionEvent) {
  if (event.persisted) window.location.reload()
}
onMounted(() => {
  window.addEventListener('pageshow', restore)
  const result = route.query.account
  if (result === 'existing' || result === 'added' || result === 'limit') {
    notifySessionChange()
    store.message(
      result === 'added'
        ? 'Steam account added'
        : result === 'limit'
          ? 'This session already remembers the maximum number of accounts. Remove one before adding another.'
          : 'That account was already saved — it is now active. To add a different one, choose another account on Steam.'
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
    confirmingRemove.value = ''
  }
)
</script>
<template>
  <div class="panel switcher" @keydown="onKeydown">
    <button
      ref="trigger"
      class="trigger"
      type="button"
      :aria-expanded="expanded"
      aria-controls="steam-list"
      :disabled="triggerDisabled"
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
        <p v-if="accounts.length" class="count">
          {{ accounts.length }} of {{ maxAccounts }} accounts saved
        </p>
        <div v-for="row in accounts" :key="row.steamId" class="steam-row">
          <button
            type="button"
            class="steam-choice"
            :disabled="disabled || row.steamId === store.profile?.steamId"
            @click="choose(row.steamId)"
          >
            <span class="portrait" aria-hidden="true">
              {{ avatarInitial(row.nickname) || '•' }}
              <img
                v-if="avatarUrl(row)"
                :src="avatarUrl(row)"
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
          <button
            v-if="row.steamId !== store.profile?.steamId"
            type="button"
            class="remove"
            :disabled="disabled"
            :aria-label="`Remove ${row.nickname || 'Steam account'}`"
            @click="askRemove(row)"
          >
            <Trash2 :size="18" aria-hidden="true" />
          </button>
        </div>
        <div
          v-if="confirmingRemove"
          class="confirm-remove"
          role="group"
          aria-label="Confirm removing account"
          :aria-busy="!!pending"
        >
          <p>
            Remove
            {{
              accounts.find((row) => row.steamId === confirmingRemove)?.nickname ||
              'this account'
            }}
            from this session? You can add it again by signing in with Steam.
          </p>
          <div class="confirm-actions">
            <button
              ref="cancelRemove"
              type="button"
              :disabled="!!pending"
              @click="cancelRemoveAccount"
            >
              Cancel
            </button>
            <button
              type="button"
              class="danger"
              :aria-disabled="!!pending"
              @click="
                removeAccount(
                  accounts.find((row) => row.steamId === confirmingRemove) as Account
                )
              "
            >
              {{ pending.startsWith('remove:') ? 'Removing…' : 'Remove account' }}
            </button>
          </div>
        </div>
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
  min-height: 48px;
  color: var(--profile-gold);
  font-weight: 600;
  font-size: 15px;
}
.trigger {
  width: 100%;
}
.trigger svg:last-child {
  margin-left: auto;
}
.trigger[aria-expanded='true'] svg:last-child {
  transform: rotate(180deg);
}
.steam-row {
  display: flex;
  align-items: stretch;
  border-top: 1px solid var(--profile-line);
}
.steam-choice {
  flex: 1;
  min-width: 0;
  padding: 12px 0;
  text-align: left;
}
.remove {
  justify-content: center;
  width: 48px;
  flex: none;
}
.add {
  width: 100%;
  border-top: 1px solid var(--profile-line);
  padding: 12px 0;
}
.confirm-remove {
  border-top: 1px solid var(--profile-line);
  padding: 12px 0;
}
.confirm-actions {
  display: flex;
  gap: 8px;
}
.confirm-actions button {
  min-height: 44px;
  padding: 0 16px;
}
.portrait {
  position: relative;
  display: grid;
  place-items: center;
  width: 34px;
  height: 34px;
  flex: none;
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
.count {
  margin-top: 12px;
}
.switcher [role='alert'] {
  color: var(--profile-gold);
}
@media (prefers-reduced-motion: reduce) {
  .trigger svg:last-child {
    transform: none;
  }
}
</style>
