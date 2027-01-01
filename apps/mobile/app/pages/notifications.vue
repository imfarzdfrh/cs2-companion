<script setup lang="ts">
import { Bell } from 'lucide-vue-next'
import type { Notice } from '../../../../packages/types'
const store = useCompanion(),
  items = ref<Notice[]>([]),
  loading = ref(true),
  error = ref('')
const unread = computed(() => items.value.filter(item => !item.read).length)
let loadVersion = 0
let loaded = false
/**
 * Loads notifications. Pull-to-refresh keeps the current inbox visible
 * while revalidating; the version + account guard drops any answer that
 * lands after a newer load or an account switch.
 */
async function load(background = false): Promise<boolean> {
  const version = ++loadVersion
  const steamId = store.profile?.steamId
  const isCurrent = () => version === loadVersion && steamId === store.profile?.steamId
  const keepCurrent = background && loaded
  loading.value = !keepCurrent
  if (!keepCurrent) error.value = ''
  try {
    const data = await store.notifications()
    if (!isCurrent()) return false
    items.value = Array.isArray(data) ? data : []
    error.value = ''
    loaded = true
    return true
  } catch (e) {
    if (!isCurrent()) return false
    if (!keepCurrent) error.value = (e as Error).message
    return false
  } finally {
    if (version === loadVersion) loading.value = false
  }
}
async function read(item: Notice) {
  try {
    await store.api('/v1/notifications/' + item.id + '/read', 'POST')
    item.read = true
  } catch (e) {
    store.message((e as Error).message)
  }
}
onBeforeUnmount(() => {
  loadVersion += 1
})
onMounted(() => {
  void load()
})
</script>
<template>
  <PullToRefresh :refresh="() => load(true)" :disabled="loading">
    <section class="page">
    <header class="inbox-title">
      <h1>Notifications</h1>
      <span v-if="!loading && !error && unread" role="status">{{ unread }} unread</span>
    </header>
    <AsyncState :loading="loading" :error="error" @retry="load"
      ><button
        v-for="item in items"
        :key="item.id"
        class="notice panel"
        :class="{ unread: !item.read }"
        :disabled="item.read"
        @click="read(item)"
      >
        <Bell :size="20" aria-hidden="true" /><span
          ><strong>{{ item.title }}</strong
          ><small
            >{{ new Date(item.date).toLocaleString() }} ·
            {{ item.read ? 'Read' : 'Tap to mark read' }}</small
          ></span
        >
      </button>
      <div v-if="!items.length" class="empty panel">
        <Bell aria-hidden="true" />
        <h2>You're all caught up</h2>
        <p>Verified provider events and sync updates will appear here.</p>
      </div></AsyncState
    >
    </section>
  </PullToRefresh>
</template>

<style scoped>
.inbox-title { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-bottom: 20px; }
.inbox-title h1 { margin: 0; }
.inbox-title span { font-size: 15px; color: var(--gold); font-weight: 600; }
.notice { border-radius: 15px; padding: 16px; gap: 14px; margin-bottom: 10px; color: var(--text); }
.notice:disabled { opacity: 1; cursor: default; }
.notice svg { flex: none; color: var(--muted); }
.notice.unread { background: color-mix(in srgb, var(--gold) 8%, var(--surface)); }
.unread svg { color: var(--gold); }
.unread::after { content: ''; width: 8px; height: 8px; flex: none; background: var(--gold); border-radius: 50%; }
.notice span { min-width: 0; overflow-wrap: anywhere; }
.notice strong { font-size: 18px; line-height: 1.25; }
.notice small { font-size: 14px; line-height: 1.4; color: var(--muted); margin-top: 6px; }
</style>
