<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, useId, watch } from 'vue'

const props = withDefaults(
  defineProps<{
    open: boolean
    title: string
    variant?: 'dialog' | 'drawer'
    size?: 'sm' | 'md' | 'lg' | 'xl'
    dismissible?: boolean
  }>(),
  {
    variant: 'dialog',
    size: 'md',
    dismissible: true,
  },
)

const emit = defineEmits<{ close: [] }>()

const titleId = useId()
const panel = ref<HTMLElement | null>(null)
let previousFocus: HTMLElement | null = null
let scrollLocked = false

const FOCUSABLE_SELECTOR =
  'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

function focusableElements(): HTMLElement[] {
  const root = panel.value
  if (!root) return []
  return Array.from(root.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (element) => element.getClientRects().length > 0,
  )
}

function handleKeydown(event: KeyboardEvent): void {
  if (event.key === 'Escape') {
    if (props.dismissible) {
      event.stopPropagation()
      emit('close')
    }
    return
  }
  if (event.key !== 'Tab') return

  const items = focusableElements()
  if (items.length === 0) {
    event.preventDefault()
    panel.value?.focus()
    return
  }
  const first = items[0]
  const last = items[items.length - 1]
  const active = document.activeElement
  const activeInside = active instanceof HTMLElement && panel.value?.contains(active)

  if (event.shiftKey) {
    if (!activeInside || active === first) {
      event.preventDefault()
      last.focus()
    }
  } else if (!activeInside || active === last) {
    event.preventDefault()
    first.focus()
  }
}

watch(
  () => props.open,
  async (open) => {
    if (open) {
      previousFocus =
        document.activeElement instanceof HTMLElement ? document.activeElement : null
      if (!scrollLocked) {
        document.body.style.overflow = 'hidden'
        scrollLocked = true
      }
      await nextTick()
      const items = focusableElements()
      ;(items[0] ?? panel.value)?.focus()
    } else {
      if (scrollLocked) {
        document.body.style.overflow = ''
        scrollLocked = false
      }
      previousFocus?.focus()
      previousFocus = null
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  if (scrollLocked) {
    document.body.style.overflow = ''
    scrollLocked = false
  }
})
</script>

<template>
  <Teleport to="body">
    <Transition name="modal">
      <div v-if="open" class="modal-layer" :class="`is-${variant}`">
        <div
          class="modal-backdrop"
          aria-hidden="true"
          @click="dismissible && emit('close')"
        ></div>
        <section
          ref="panel"
          class="modal-panel"
          :class="[`size-${size}`, `variant-${variant}`]"
          role="dialog"
          aria-modal="true"
          :aria-labelledby="titleId"
          tabindex="-1"
          @keydown="handleKeydown"
        >
          <header class="modal-head">
            <h2 :id="titleId">{{ title }}</h2>
            <button
              class="icon-button"
              type="button"
              aria-label="关闭对话框"
              @click="emit('close')"
            >
              ×
            </button>
          </header>
          <div class="modal-body">
            <slot />
          </div>
          <footer v-if="$slots.footer" class="modal-foot">
            <slot name="footer" />
          </footer>
        </section>
      </div>
    </Transition>
  </Teleport>
</template>
