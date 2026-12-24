<script setup lang="ts">
import { QuestionCircleOutlined } from '@ant-design/icons-vue'

defineProps<{ text: string; hint?: string }>()
</script>

<template>
  <a-tooltip v-if="hint" :title="hint">
    <span class="mss-form-label">
      {{ text }}
      <QuestionCircleOutlined class="mss-help-icon" aria-hidden="true" />
    </span>
  </a-tooltip>
  <span v-else class="mss-form-label">{{ text }}</span>
</template>
