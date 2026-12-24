import { computed, h, ref, watch, type Ref, type VNode } from 'vue'
import type { MaaFWInterfacePreviewData, MaaFWTaskInfo } from '../../shared/types'
import type { PanelTranslator } from '../../shared/translatePanel'
import MaaFWNewBadge from './MaaFWNewBadge.vue'
import {
  buildMaaFWAddTaskMenuGroups,
  maafwAddTaskSearchText,
  MAAFW_ADD_TASK_UNGROUPED_KEY,
} from './maafwAddTaskMenu'
import { markMaaFWTasksSeen, resolveMaaFWNewTaskNames } from './maafwTaskChanges'

type AddTaskOption = {
  value: string
  label: string | VNode
  /** 搜索只认这个：带 NEW 标记时 label 不是文字 */
  searchText: string
  children?: AddTaskOption[]
}

/** 「添加任务」级联菜单：按 interface 分组列出候选任务，给用户没见过的任务标 NEW。 */
export function useAddTaskMenu({ t, scriptId, preview, available }: {
  t: PanelTranslator
  scriptId: string
  preview: Ref<MaaFWInterfacePreviewData | null>
  available: Ref<MaaFWTaskInfo[]>
}) {
  const newTaskNames = ref<ReadonlySet<string>>(new Set())
  const isNew = (task: MaaFWTaskInfo) => newTaskNames.value.has(task.name)
  // 每次保存都会重取一份预览，露过面的任务这时已记成见过；并进已有的，标记才能留到离开页面
  watch(preview, data => {
    if (!data) return
    const names = resolveMaaFWNewTaskNames(scriptId, data.tasks.map(task => task.name))
    newTaskNames.value = new Set([...newTaskNames.value, ...names])
  })
  // 当前控制方式 / 资源下不在菜单里的任务没露面，不算见过
  watch(
    () => available.value.filter(isNew).map(task => task.name),
    names => markMaaFWTasksSeen(scriptId, names)
  )

  const hasNewTasks = computed(() => available.value.some(isNew))

  /** 加进队列的任务当场不再标 */
  function forgetNewTask(name: string) {
    newTaskNames.value = new Set([...newTaskNames.value].filter(item => item !== name))
  }

  /** 任务文字后面挂 NEW 标签，含新任务的分组挂一个点 */
  const markedLabel = (text: string, dot: boolean) =>
    h('span', { style: { display: 'inline-flex', alignItems: 'center', gap: '6px' } }, [
      text,
      h(MaaFWNewBadge, { dot }),
    ])

  const taskOptions = (tasks: MaaFWTaskInfo[]): AddTaskOption[] => tasks.map(task => {
    const text = task.label || task.name
    return {
      value: task.name,
      label: isNew(task) ? markedLabel(text, false) : text,
      searchText: maafwAddTaskSearchText(task, text),
    }
  })

  const addTaskOptions = computed<AddTaskOption[]>(() => {
    const groups = buildMaaFWAddTaskMenuGroups(available.value, preview.value?.groups ?? [])
    if (groups.length === 1 && groups[0].key === MAAFW_ADD_TASK_UNGROUPED_KEY) {
      return taskOptions(groups[0].tasks)
    }
    return groups.map(group => {
      const name = group.key === MAAFW_ADD_TASK_UNGROUPED_KEY ? t('ungrouped') : group.label
      const text = `${name} (${group.tasks.length})`
      return {
        value: group.key,
        label: group.tasks.some(isNew) ? markedLabel(text, true) : text,
        searchText: text,
        children: taskOptions(group.tasks),
      }
    })
  })

  return { addTaskOptions, hasNewTasks, forgetNewTask }
}
