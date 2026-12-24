<script setup lang="ts">
defineProps<{
  enabled: boolean
  disabled?: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{ change: [enabled: boolean] }>()
</script>

<template>
  <a-form-item :label="t('mss.activityFirst')" :extra="t('mss.activityFirstHint')">
    <a-switch
      :checked="enabled"
      :disabled="disabled"
      @change="(checked: unknown) => emit('change', checked === true)"
    />
  </a-form-item>
</template>
