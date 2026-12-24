<script setup lang="ts">
import { usePanel, type PluginPanelContext } from '@auto-mas/host'
import MSSPlanTable from '../features/plan/MSSPlanTable.vue'

const props = defineProps<{ panel: PluginPanelContext }>()
const panel = usePanel(props.panel)
</script>

<template>
  <MSSPlanTable :panel="panel" />
</template>
