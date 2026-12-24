<script setup lang="ts">
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import { panelTranslator } from '../shared/translatePanel'
import {
  type BasicInfoExtraField,
  BasicInfoBlock,
  GameBindingBlock,
  NotifyBlock,
  ScriptHooksBlock,
} from '@auto-mas/blocks'
import { computed } from 'vue'
import UserPanel from '../features/queue/UserPanel.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
const t = panelTranslator(panel)
const extraFields = computed<BasicInfoExtraField[]>(() => [
  {
    field: 'Id',
    type: 'text',
    label: t('accountId'),
    hint: '',
    placeholder: t('localAccountPlaceholder'),
    grid: { xs: 24, md: 8 },
  },
  {
    field: 'Password',
    type: 'password',
    hint: '',
    placeholder: t('localAccountPlaceholder'),
    grid: { xs: 24, md: 8 },
  },
])
</script>

<template>
  <div class="mss-page">
    <GameBindingBlock :panel="panel" />
    <BasicInfoBlock :panel="panel" :extra-fields="extraFields" />
    <UserPanel :panel="panel" />
    <ScriptHooksBlock :panel="panel" />
    <NotifyBlock :panel="panel" />
  </div>
</template>

<style scoped>
.mss-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
