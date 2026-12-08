<script setup lang="ts">
import type { Tone } from '../utils/labels'

withDefaults(
  defineProps<{
    label: string
    tone?: Tone
    dot?: boolean
  }>(),
  { tone: 'neutral', dot: true },
)
</script>

<template>
  <span class="status-badge" :class="`tone-${tone}`">
    <span v-if="dot" class="status-dot" aria-hidden="true"></span>
    <span>{{ label }}</span>
  </span>
</template>
