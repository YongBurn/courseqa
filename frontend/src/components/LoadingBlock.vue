<script setup lang="ts">
withDefaults(
  defineProps<{
    message?: string
    compact?: boolean
  }>(),
  { message: '加载中…', compact: false },
)
</script>

<template>
  <div class="loading-block" :class="{ 'is-compact': compact }" role="status" aria-live="polite">
    <span class="spinner" aria-hidden="true"></span>
    <span>{{ message }}</span>
  </div>
</template>
