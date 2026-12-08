<script setup lang="ts">
withDefaults(
  defineProps<{
    message: string
    requestId?: string | null
    retryLabel?: string
    retryable?: boolean
  }>(),
  { requestId: null, retryLabel: '重试', retryable: true },
)

const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <div class="error-notice" role="alert">
    <div class="error-notice-body">
      <p class="error-notice-message">{{ message }}</p>
      <p v-if="requestId" class="error-notice-request">
        请求编号：<code>{{ requestId }}</code>
      </p>
    </div>
    <button
      v-if="retryable"
      class="btn btn-secondary btn-sm"
      type="button"
      @click="emit('retry')"
    >
      {{ retryLabel }}
    </button>
  </div>
</template>
