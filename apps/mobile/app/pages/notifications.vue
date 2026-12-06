<script setup lang="ts">
import type { Notice } from '../../../../packages/types'
import { demoNotices } from '../utils/demo'
const session = useSession()
const { data, pending, error, reload } = useResource<Notice[]>(signal => session.state === 'demo' ? Promise.resolve(demoNotices.map(item => ({ ...item }))) : session.api('/notifications', { signal }))
const busy = ref(false)
const actionError = ref('')
async function mark(item: Notice) {
  if (busy.value || item.read) return
  busy.value = true
  actionError.value = ''
  try {
    if (session.state === 'live') await session.api('/notifications/' + item.id + '/read', { method: 'PUT' })
    data.value = data.value?.map(row => row.id === item.id ? { ...row, read: true } : row) ?? []
  } catch (cause) { actionError.value = (cause as Error).message }
  finally { busy.value = false }
}
</script>
<template>
  <section class="stack page-stack"><div class="page-intro"><span class="eyebrow">Activity center</span><h1>Notifications</h1></div><p class="muted">In-app notices only; device push is not configured.</p>
    <p v-if="actionError" role="alert" class="error">{{ actionError }}</p>
    <ResourceState :pending="pending" :error="error" @retry="reload">
      <div class="stack motion-stagger"><div v-for="item in data || []" :key="item.id" class="panel stack notice-card" :class="{ 'notice-read': item.read }"><span v-if="!item.read" class="eyebrow">New activity</span><h2>{{ item.title }}</h2><small>{{ new Date(item.date).toLocaleString() }}</small><button v-if="!item.read" :disabled="busy" @click="mark(item)">Mark read</button><small v-else>Read</small></div><p v-if="!data?.length" class="muted">No notifications.</p></div>
    </ResourceState>
  </section>
</template>
