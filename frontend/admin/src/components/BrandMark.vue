<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 120 120"
    aria-hidden="true"
    focusable="false"
  >
    <g fill="none" stroke="currentColor" stroke-width="13" stroke-linecap="round" stroke-linejoin="round">
      <path d="M32 100 V26" />
      <path d="M32 26 H57 C77 26 90 37 90 53 C90 69 77 80 57 80 H32" />
      <path d="M60 80 L90 100" />
    </g>
    <circle cx="61" cy="53" r="9.5" fill="var(--brand-amber, #ffb547)" />
  </svg>
</template>

<script setup lang="ts">
withDefaults(defineProps<{ size?: number }>(), { size: 28 })
</script>
