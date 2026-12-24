<script setup lang="ts">
import { selectPopup } from '../../shared/popup'

defineProps<{
  mode: string
  plans: { label: string; value: string }[]
  queuedTaskCount: number
  disabled?: boolean
  t: (key: string) => string
}>()
const emit = defineEmits<{ change: [mode: string] }>()
</script>

<template>
  <a-form-item :label="t('mss.planMode')" :extra="t('mss.planHint')">
    <a-select
      v-bind="selectPopup"
      :value="mode"
      :disabled="disabled"
      class="mss-plan-select"
      @change="(val: unknown) => emit('change', String(val ?? 'Fixed'))"
    >
      <a-select-option value="Fixed">{{ t('mss.planFixed') }}</a-select-option>
      <a-select-option v-for="plan in plans" :key="plan.value" :value="plan.value">
        {{ plan.label }}
      </a-select-option>
    </a-select>
  </a-form-item>
  <a-alert
    v-if="!queuedTaskCount && mode === 'Fixed'"
    type="warning"
    show-icon
    :message="t('mss.queueEmpty')"
    class="mss-queue-empty"
  />
</template>

<style scoped>
.mss-plan-select {
  width: 100%;
  max-width: 360px;
}

.mss-queue-empty {
  margin-bottom: 16px;
}
</style>
