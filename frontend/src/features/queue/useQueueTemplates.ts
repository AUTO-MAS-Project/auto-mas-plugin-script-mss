import type { PluginPanelContext } from '@auto-mas/host'
import { panelTranslator } from '../../shared/translatePanel'
import { requestEditor } from '../../shared/requestEditor'
import { computed, ref, watch, type Ref } from 'vue'
import type { MaaFWInterfacePreviewData, MaaFWTaskInfo, MaaFWTaskSnapshot } from '../../shared/types'
import {
  buildProjectPresetAppliedSnapshot,
  isPresetAvailableForController,
  selectPresetTemplateQueue,
} from './maafwPresetQueue'
import {
  buildMaaFWQueueReplacement,
  countMaaFWQueueReplacementImports,
  describeMaaFWQueueSource,
  maafwPasswordFields,
  type MaaFWQueueSource,
} from './maafwQueueSource'
import {
  addMaaFWQueueTemplate,
  buildMaaFWQueueTemplateSnapshot,
  parseMaaFWQueueTemplates,
  removeMaaFWQueueTemplate,
  renameMaaFWQueueTemplate,
  type MaaFWQueueTemplate,
} from './maafwQueueTemplates'
import { normalizeTaskSnapshot } from './maafwTaskSnapshot'

export function useQueueTemplates({
  panel, run, preview, snapshot, available, tasks, controllerName, resourceName, pretask, nameOf,
  readTemplates, updateTemplates, saveQueue,
}: {
  panel: PluginPanelContext
  run: (operation: () => Promise<void>) => Promise<void>
  preview: Ref<MaaFWInterfacePreviewData | null>
  snapshot: Ref<MaaFWTaskSnapshot>
  available: Ref<MaaFWTaskInfo[]>
  tasks: Ref<Map<string, MaaFWTaskInfo>>
  controllerName: Ref<string>
  resourceName: Ref<string>
  pretask: (id: string) => boolean
  nameOf: (id: string) => string
  readTemplates: () => string
  updateTemplates: (raw: string) => void
  saveQueue: (next: MaaFWTaskSnapshot, preset: string) => Promise<void>
}) {
  const t = panelTranslator(panel)
  const templateModalOpen = ref(false)
  const templates = computed(() => parseMaaFWQueueTemplates(readTemplates()))
  const sourceContext = computed(() => ({
    taskByName: tasks.value,
    availableTaskByName: new Map(available.value.map(task => [task.name, task])),
    // MSS 没有受管任务：前置任务照常进模板、能从其他账号导入
    isManagedTask: () => false,
    passwordFields: maafwPasswordFields(preview.value?.options ?? []),
    displayName: (task: MaaFWTaskInfo) => task.label || task.name,
  }))
  const draft = computed(() =>
    describeMaaFWQueueSource(snapshot.value, sourceContext.value).chips.filter(chip => !chip.invalid)
  )
  const queueTemplates = computed(() => templates.value.map(({ name, snapshot }) => ({
    name,
    ...describeMaaFWQueueSource(
      normalizeTaskSnapshot(snapshot, preview.value, { keepMissing: true }), sourceContext.value
    ),
  })))
  /** 当前用不了的预设置灰列出，卡片上的任务按全部可选任务算，否则卡片是空的 */
  const selectableTaskByName = computed(() =>
    new Map([...tasks.value].filter(([, task]) => !task.unselectableReason))
  )
  const presetTemplates = computed(() => (preview.value?.presets ?? []).flatMap(preset => {
    const supported = isPresetAvailableForController(preset, controllerName.value)
      && (!preset.resource?.length || preset.resource.includes(resourceName.value))
    const source = normalizeTaskSnapshot(preset.snapshot, preview.value)
    const queue = selectPresetTemplateQueue(
      source.taskOrder,
      preset.snapshot,
      supported ? sourceContext.value.availableTaskByName : selectableTaskByName.value,
      tasks.value,
      pretask
    )
    if (!queue) return []
    const entries = [...queue.pretaskEntries, ...queue.entries]
    const chips = entries.map(({ id, task }) => ({ id, label: task.label || task.name }))
    return [{ preset, source, queue, chips, unavailable: !supported }]
  }))

  async function confirmReplace() {
    return (await panel.confirm({ message: t('confirmReplace') })).confirmed
  }

  async function confirmTemplateReplace() {
    return snapshot.value.taskOrder.length === 0 || confirmReplace()
  }

  // 预设会带上自己的全局选项，队列为空也可能覆盖用户已填的值
  async function confirmPresetReplace() {
    const overwritable =
      snapshot.value.taskOrder.length > 0 || Object.keys(snapshot.value.globalOptions ?? {}).length > 0
    return !overwritable || confirmReplace()
  }

  function applyPresetTemplate(name: string) {
    return run(async () => {
      const item = presetTemplates.value.find(item => item.preset.name === name)
      if (!item || item.unavailable || !(await confirmPresetReplace())) return
      const { queue, source } = item
      const next = buildProjectPresetAppliedSnapshot(
        queue.entries, source.taskOptions, queue.pretasks, queue.pretaskEntries,
        snapshot.value, pretask, nameOf
      )
      await saveQueue({
        ...next,
        globalOptions: { ...snapshot.value.globalOptions, ...source.globalOptions },
      }, name)
      templateModalOpen.value = false
    })
  }

  /** 用来源的队列替换当前队列，返回实际导入的任务数 */
  async function replaceQueue(source: MaaFWQueueSource) {
    const count = countMaaFWQueueReplacementImports(source, snapshot.value, pretask)
    const next = buildMaaFWQueueReplacement(source, snapshot.value, pretask, sourceContext.value.passwordFields)
    await saveQueue({ ...next, globalOptions: snapshot.value.globalOptions }, '')
    return count
  }

  function applyQueueTemplate(name: string) {
    return run(async () => {
      const template = queueTemplates.value.find(item => item.name === name)
      if (!template?.entries.length || !(await confirmTemplateReplace())) return
      await replaceQueue(template)
      templateModalOpen.value = false
    })
  }

  // 模板整个托管共用：别的账号页可能刚改过，打开弹窗时和每次写之前都重读一遍
  async function readLatestTemplates() {
    const { templates: latest } = await requestEditor<{ templates: string }>(panel, 'GET')
    updateTemplates(latest)
    return latest
  }

  watch(templateModalOpen, open => {
    if (open) void run(async () => void (await readLatestTemplates()))
  })

  async function persistTemplates(
    mutate: (latest: MaaFWQueueTemplate[]) => MaaFWQueueTemplate[] | null
  ) {
    const before = await readLatestTemplates()
    const latest = parseMaaFWQueueTemplates(before)
    const next = mutate(latest)
    if (!next) throw new Error(t('invalidTemplateName'))
    if (next === latest) return
    const result = await requestEditor<{ templates: string }>(panel, 'PUT', '/templates', {
      before,
      templates: next,
    })
    updateTemplates(result.templates)
  }

  function saveQueueTemplate(name: string) {
    const { taskOptions, taskLabels, taskChecked, taskSchedules } = snapshot.value
    const copy = buildMaaFWQueueTemplateSnapshot(
      draft.value, taskOptions, sourceContext.value.passwordFields, taskLabels, taskChecked, taskSchedules
    )
    return persistTemplates(latest => addMaaFWQueueTemplate(latest, { name, snapshot: copy }))
  }

  function renameQueueTemplate(name: string, next: string) {
    // 原模板已被别处删掉时只换上最新的列表，不当成重名
    return persistTemplates(latest =>
      latest.some(item => item.name === name) ? renameMaaFWQueueTemplate(latest, name, next) : latest
    )
  }

  function deleteQueueTemplate(name: string) {
    return run(() => persistTemplates(latest => removeMaaFWQueueTemplate(latest, name)))
  }

  return {
    templateModalOpen, sourceContext, draft, queueTemplates, presetTemplates, replaceQueue,
    applyQueueTemplate, applyPresetTemplate, saveQueueTemplate, renameQueueTemplate, deleteQueueTemplate,
  }
}
