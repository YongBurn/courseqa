<script setup lang="ts">
import ModalDialog from './ModalDialog.vue'

withDefaults(
  defineProps<{
    open: boolean
    title: string
    message?: string
    confirmLabel?: string
    cancelLabel?: string
    tone?: 'primary' | 'danger'
    busy?: boolean
    dismissible?: boolean
  }>(),
  {
    message: '',
    confirmLabel: '确认',
    cancelLabel: '取消',
    tone: 'danger',
    busy: false,
    dismissible: true,
  },
)

const emit = defineEmits<{ confirm: []; cancel: [] }>()
</script>

<template>
  <ModalDialog
    :open="open"
    :title="title"
    size="sm"
    :dismissible="dismissible && !busy"
    @close="emit('cancel')"
  >
    <div class="confirm-body">
      <p v-if="message">{{ message }}</p>
      <slot />
    </div>
    <template #footer>
      <button class="btn btn-secondary" type="button" :disabled="busy" @click="emit('cancel')">
        {{ cancelLabel }}
      </button>
      <button
        class="btn"
        :class="tone === 'danger' ? 'btn-danger' : 'btn-primary'"
        type="button"
        :disabled="busy"
        @click="emit('confirm')"
      >
        {{ busy ? '处理中…' : confirmLabel }}
      </button>
    </template>
  </ModalDialog>
</template>
