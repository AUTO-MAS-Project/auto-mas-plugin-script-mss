import type { MaaFWOptionInfo, MaaFWTaskOptionValue } from '../../shared/types'
import { MAAFW_DUPLICATE_TASK_SEPARATOR } from './maafwTaskInstance'

/** 对不上的实例 id → 原任务名：副本去掉 `__MAS_DUP__` 后缀 */
export const maafwMissingTaskName = (taskId: string) => {
  const separatorIndex = taskId.lastIndexOf(MAAFW_DUPLICATE_TASK_SEPARATOR)
  return separatorIndex > 0 ? taskId.slice(0, separatorIndex) : taskId
}

export function describeMaaFWMissingTaskSettings(
  values: Record<string, MaaFWTaskOptionValue>,
  options: readonly MaaFWOptionInfo[]
) {
  const byName = new Map(options.map(option => [option.name, option]))
  const order = new Map(options.map((option, index) => [option.name, index]))
  return Object.entries(values)
    .sort(([a], [b]) => (order.get(a) ?? Infinity) - (order.get(b) ?? Infinity))
    .map(([key, value]) => {
      const option = byName.get(key)
      const label = option?.label || key
      const caseLabel = (name: string) => option?.cases.find(item => item.name === name)?.label || name
      if (Array.isArray(value)) {
        return { key, label, value: value.map(item => maskSecret(caseLabel(item))).join(', ') }
      }
      if (value && typeof value === 'object') {
        const text = Object.entries(value).map(([field, raw]) => {
          const input = option?.inputs.find(item => item.name === field)
          const display = input?.password ? '******' : maskSecret(raw)
          return option?.inputs.length === 1 ? display : `${input?.label || field}: ${display}`
        }).join(', ')
        return { key, label, value: text }
      }
      return { key, label, value: maskSecret(caseLabel(String(value ?? ''))) }
    })
}

const maskSecret = (value: unknown) => {
  const text = String(value ?? '')
  return text.startsWith('mas-dpapi:') ? '******' : text
}

// 「见过哪些任务」只是提示用的本机状态，按托管存在 localStorage，不进配置；键名沿用正式版，旧记录继续有效
const seenStorageKey = (scriptId: string) => `maafw-seen-tasks:${scriptId}`

const readSeen = (scriptId: string): Set<string> | null => {
  try {
    const raw = localStorage.getItem(seenStorageKey(scriptId))
    if (raw === null) return null
    const parsed = JSON.parse(raw)
    return new Set(Array.isArray(parsed) ? parsed.filter(item => typeof item === 'string') : [])
  } catch {
    return null
  }
}

const writeSeen = (scriptId: string, names: Iterable<string>) => {
  try {
    localStorage.setItem(seenStorageKey(scriptId), JSON.stringify([...new Set(names)]))
  } catch {
    // 本机存不下只是少个提示
  }
}

/**
 * 当前 interface 里用户没见过的任务名。第一次打开这个托管时把现有任务全记成见过，
 * 刚导入的项目不会满屏 NEW。
 */
export const resolveMaaFWNewTaskNames = (scriptId: string, taskNames: readonly string[]) => {
  const seen = readSeen(scriptId)
  if (seen === null) {
    writeSeen(scriptId, taskNames)
    return new Set<string>()
  }
  return new Set(taskNames.filter(name => !seen.has(name)))
}

/** 把任务记成见过（NEW 在「添加任务」里露了面时调用） */
export const markMaaFWTasksSeen = (scriptId: string, taskNames: readonly string[]) => {
  const seen = readSeen(scriptId) ?? new Set<string>()
  const unseen = taskNames.filter(name => !seen.has(name))
  if (unseen.length > 0) writeSeen(scriptId, [...seen, ...unseen])
}
