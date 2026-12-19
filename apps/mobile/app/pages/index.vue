<script setup lang="ts">
import { Shield, ShieldCheck, Swords, Dices, ArrowUpRight, ChevronRight } from 'lucide-vue-next'
import type { Stats, Match } from '../../../../packages/types'
const store = useCompanion(),
  stats = ref<Stats | null>(null),
  matches = ref<Match[]>([]),
  loading = ref(true),
  error = ref('')
async function load() {
  loading.value = true
  error.value = ''
  try {
    ;[stats.value, matches.value] = await Promise.all([store.stats(), store.matches()])
  } catch (e) {
    error.value = (e as Error).message
  } finally {
    loading.value = false
  }
}
onMounted(load)
const modes = [
  { name: 'Competitive', icon: Shield },
  { name: 'Premier', icon: ShieldCheck },
  { name: 'Wingman', icon: Swords },
  { name: 'Casual', icon: Dices },
]
</script>
<template>
  <section class="page dashboard">
    <div class="dashboard-intro">
      <div><span class="dashboard-overline"><span /> PLAYER OVERVIEW</span>
        <h1>Welcome back,<br /><strong>{{ store.profile?.nickname || 'Player' }}</strong><span class="tiny-star"> ✦</span></h1>
        <p>Your game. Your story. Your next move.</p>
      </div>
      <NuxtLink to="/profile" class="avatar" aria-label="Your profile">
        <img v-if="store.profile?.avatar" :src="store.profile.avatar" alt="Steam avatar" /><span v-else>P</span>
      </NuxtLink>
    </div>
    <NuxtLink to="/inventory" class="tactical-hero">
      <div class="tactical-hero-content">
        <span class="hero-label"><span /> THE CONCEPT COLLECTION</span>
        <h2>GEAR UP.<br /><em>STAND OUT.</em></h2>
        <p>Explore original concepts <ArrowUpRight :size="15" /></p>
      </div>
      <span class="hero-index">01 / 03</span>
    </NuxtLink>
    <div class="dashboard-section-label"><span>GAME MODES</span><small>OVERVIEW</small></div>
    <div class="modes">
      <button
        v-for="mode in modes"
        :key="mode.name"
        @click="
          store.message(
            mode.name +
              ' statistics are not available from the configured providers. FACEIT data is separate.'
          )
        "
      >
        <component :is="mode.icon" /><span>{{ mode.name }}</span>
      </button>
    </div>
    <AsyncState :loading="loading" :error="error" @retry="load"
      ><div class="section-title">
        <h2>Your stats <span class="section-accent">//</span></h2>
        <NuxtLink to="/stats"
          >{{ store.demo ? 'Sample' : 'FACEIT' }} <ChevronRight :size="14"
        /></NuxtLink>
      </div>
      <div class="stat-grid">
        <div class="stat-card">
          <small>K/D ratio</small><strong class="blue">{{ stats?.kd || '—' }}</strong>
        </div>
        <div class="stat-card">
          <small>Win rate</small
          ><strong class="gold">{{ stats?.winRate != null ? stats.winRate + '%' : '—' }}</strong>
        </div>
        <div class="stat-card">
          <small>Headshots</small><strong>{{ stats?.hs != null ? stats.hs + '%' : '—' }}</strong>
        </div>
      </div>
      <NuxtLink to="/stats" class="elo-card"
        ><span class="level-badge">{{ stats?.level || '—' }}</span>
        <div>
          <small>FACEIT LEVEL</small><b>{{ stats?.elo ?? '—' }} <span>ELO</span></b>
        </div>
        <div v-if="store.demo" class="mini-bars" aria-hidden="true">
          <i v-for="n in 12" :key="n" :style="{ height: 12 + ((n * 7) % 35) + 'px' }" />
        </div>
        <ChevronRight :size="18"
      /></NuxtLink>
      <div class="section-title">
        <h2>Recent matches <span class="section-accent">//</span></h2>
        <NuxtLink to="/matches">View all <ChevronRight :size="14" /></NuxtLink>
      </div>
      <div class="match-list">
        <MatchRow v-for="match in matches.slice(0, 3)" :key="match.id" :match="match" />
        <p v-if="!matches.length" class="empty">No matches available.</p>
      </div></AsyncState
    ><NuxtLink class="companion-callout" to="/companion"
      ><span class="status-dot muted" />
      <div>
        <strong>Match companion</strong>
        <p>See connection & supported features</p>
      </div>
      <ChevronRight :size="18"
    /></NuxtLink>
  </section>
</template>
