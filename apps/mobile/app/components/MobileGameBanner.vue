<script setup lang="ts">
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'
const slides = [
  { name: 'Dust II', src: '/banners/dust2.png' },
  { name: 'Mirage', src: '/banners/mirage.png' },
]
const active = ref(0)
function change(direction: number) {
  active.value = (active.value + direction + slides.length) % slides.length
}
</script>
<template>
  <section class="mobile-game-banner" aria-label="CS2 map banners">
    <div class="game-banner-art" aria-hidden="true">
      <img v-for="(slide, index) in slides" :key="slide.name" :src="slide.src" alt="" width="1920" height="1080" decoding="async" :class="{ 'is-active': index === active }" />
    </div>
    <div class="game-banner-caption" aria-live="polite">
      <span class="game-banner-kicker">COUNTER-STRIKE <b>2</b></span>
      <strong>{{ slides[active]?.name }}</strong>
      <span class="game-banner-count">MAP SHOWCASE · {{ active + 1 }} / {{ slides.length }}</span>
    </div>
    <div class="game-banner-controls">
      <button type="button" aria-label="Previous map banner" @click="change(-1)"><ChevronLeft :size="20" /></button>
      <button type="button" aria-label="Next map banner" @click="change(1)"><ChevronRight :size="20" /></button>
    </div>
  </section>
</template>
<style scoped>
.mobile-game-banner { position: relative; isolation: isolate; display: flex; align-items: flex-end; justify-content: space-between; gap: .35rem; min-height: clamp(124px, 34vw, 170px); padding: .8rem 1rem; overflow: hidden; background: #111922; color: #fff; border-bottom: 1px solid var(--border); }
.game-banner-art, .game-banner-art img { position: absolute; inset: 0; width: 100%; height: 100%; }
.game-banner-art { z-index: -2; }
.game-banner-art img { object-fit: cover; object-position: center 54%; opacity: 0; transition: opacity 280ms var(--ease-out, ease-out); }
.game-banner-art img.is-active { opacity: 1; }
.mobile-game-banner::before { content: ''; position: absolute; z-index: -1; inset: 0; background: linear-gradient(90deg, #0b1019ed, #0b101994 56%, #0b101940), linear-gradient(0deg, #0b1019cc, transparent 80%); }
.game-banner-caption { display: grid; gap: .2rem; min-width: 0; }
.game-banner-kicker { font-size: .66rem; font-weight: 850; letter-spacing: .10em; }
.game-banner-kicker b { color: #ffbb59; }
.game-banner-caption strong { font-size: clamp(1.65rem, 6vw, 2.4rem); line-height: 1.05; letter-spacing: -.04em; }
.game-banner-count { color: #e3e7ed; font-size: .62rem; font-weight: 700; letter-spacing: .09em; }
.game-banner-controls { display: flex; gap: .3rem; flex-shrink: 0; }
.game-banner-controls button { display: grid; place-items: center; min-width: 44px; min-height: 48px; padding: 0; border-radius: 12px; color: #fff; background: #111922d9; border: 1px solid #ffffff4d; }
.game-banner-controls button:focus-visible { outline: 2px solid #ffbb59; outline-offset: 2px; }
@media (min-width: 900px) { .mobile-game-banner { display: none; } }
@media (prefers-reduced-motion: reduce) { .game-banner-art img { transition: none; } }
</style>
