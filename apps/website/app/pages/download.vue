<script setup lang="ts">
const config = useRuntimeConfig()
</script>
<template><section><h1>Get the companion</h1><p>Use the browser development preview. A signed Android release and iOS app are not available.</p><a class="button" :href="config.public.mobileUrl">Open browser app</a></section></template>
