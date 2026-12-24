<script setup lang="ts">
import { selectPopup } from '../../shared/popup'
import { useOperationFeedback } from '../../shared/operationFeedback'
import { panelTranslator } from '../../shared/translatePanel'
import { computed, nextTick, ref, watch } from 'vue'
import { NoData } from '@auto-mas/ui'
import MaaFWDescriptionView from './MaaFWDescriptionView.vue'
import MaaFWOptionCaseLabel from './MaaFWOptionCaseLabel.vue'
import MaaFWOptionNotes from './MaaFWOptionNotes.vue'
import { useMaaFWAssets } from './queuePanel'
import { hideBrokenMaaFWIcon, showLoadedMaaFWIcon } from './maafwIconImage'
import { isCheckboxCaseLocked } from './maafwOptionConstraints'
import {
  activeMaaFWNestedOptionGroups,
  checkMaaFWInputValue,
  effectiveMaaFWInputFieldValue,
  isMaaFWBooleanInput,
  isMaaFWIntegerInput,
  isMaaFWDecimalInput,
  isMaaFWChoiceOption,
  isMaaFWOptionActiveFor,
  isMaaFWTruthyInputText,
  maafwInputPathKind,
  resolveMaaFWCheckboxValue,
  resolveMaaFWChoiceValue,
  storedMaaFWInputFieldValue,
} from './maafwOptionValues'
import {
  optionDraftKey,
  parseOptionDraftKey,
  registerOptionDrafts,
  retainDraftsForUnchangedFields,
} from './optionDrafts'
import type { MaaFWOptionInfo, MaaFWOptionInputInfo, MaaFWTaskOptionValue } from '../../shared/types'

type Values = Record<string, MaaFWTaskOptionValue>
const props = defineProps<{
  options: readonly MaaFWOptionInfo[]
  names: readonly string[]
  controller: string
  resource: string
  values: Values
  save: (values: Values) => Promise<void>
  lineage?: string[]
}>()

const { panel, projectPath: basePath, assetUrl: imageUrl } = useMaaFWAssets()
const { run, disabled } = useOperationFeedback()
const t = panelTranslator(panel)
const searchQuery = ref('')
const inputDrafts = ref<Record<string, string>>({})
const passwordDrafts = ref<Record<string, string>>({})
// 每次保存、配置恢复都会换一份选项值：正在输入的字段没被改动就留着草稿
watch(
  () => props.values,
  (next, previous) => {
    inputDrafts.value = retainDraftsForUnchangedFields(inputDrafts.value, previous, next)
    passwordDrafts.value = retainDraftsForUnchangedFields(passwordDrafts.value, previous, next)
  }
)

const optionByName = computed(() => new Map(props.options.map(option => [option.name, option])))

const directOptions = computed(() => {
  const seen = new Set<string>()
  const result: MaaFWOptionInfo[] = []
  for (const name of props.names) {
    const option = optionByName.value.get(name)
    // 快捷键整个托管共用一份，在托管页统一设置
    if (
      !option ||
      option.type === 'hotkey' ||
      seen.has(name) ||
      props.lineage?.includes(name) ||
      !isMaaFWOptionActiveFor(option, props.controller, props.resource)
    )
      continue
    seen.add(name)
    result.push(option)
  }
  return result
})

const filteredOptions = computed(() => {
  const query = searchQuery.value.trim().toLowerCase()
  if (!query || props.lineage) return directOptions.value
  return directOptions.value.filter(option => {
    const label = (option.label || option.name).toLowerCase()
    const desc = (option.description || '').toLowerCase()
    return label.includes(query) || option.name.toLowerCase().includes(query) || desc.includes(query)
  })
})

const showToolbar = computed(() => !props.lineage && directOptions.value.length >= 6)

// 开关类选项把「是」排在前面：各选项声明的先后不一，照着排的话同一页里「是」会忽左忽右
function displayCases(option: MaaFWOptionInfo) {
  if (!option.cases.some(item => ['Yes', 'No', '是', '否'].includes(item.name))) return option.cases
  const isYes = (name: string) => name === 'Yes' || name === '是'
  return [...option.cases].sort((left, right) => Number(isYes(right.name)) - Number(isYes(left.name)))
}

const checked = (option: MaaFWOptionInfo) =>
  resolveMaaFWCheckboxValue(option, props.values[option.name])

function saveValue(option: MaaFWOptionInfo, value: MaaFWTaskOptionValue) {
  return props.save({ ...props.values, [option.name]: value })
}

function changeCheckboxGroup(option: MaaFWOptionInfo, selected: unknown) {
  const next = Array.isArray(selected) ? selected.map(String) : []
  const ordered = option.cases.filter(item => next.includes(item.name)).map(item => item.name)
  return run(() => saveValue(option, ordered))
}

function fieldValue(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const value = effectiveMaaFWInputFieldValue(field, props.values[option.name])
  return field.password || value.startsWith('mas-dpapi:') ? '' : value
}

function currentTextValue(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const key = optionDraftKey(option.name, field.name)
  return key in inputDrafts.value ? inputDrafts.value[key] : fieldValue(option, field)
}

function setTextDraft(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo, value: string | number | null) {
  inputDrafts.value = { ...inputDrafts.value, [optionDraftKey(option.name, field.name)]: String(value ?? '') }
}

function currentNumberValue(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const value = currentTextValue(option, field)
  return value.trim() && Number.isFinite(Number(value)) ? Number(value) : null
}

function clearTextDraft(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const next = { ...inputDrafts.value }
  delete next[optionDraftKey(option.name, field.name)]
  inputDrafts.value = next
}

async function saveField(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo, value: string) {
  const problem = checkMaaFWInputValue(field, value)
  if (problem) throw new Error(field.verifyError || field.patternMsg || t(problem))
  const current = props.values[option.name]
  const fields = typeof current === 'object' && !Array.isArray(current) ? current : {}
  await saveValue(option, { ...fields, [field.name]: value })
}

// 草稿和已存值相同、或和没填时显示的项目默认值相同，都算没改（没填的字段不因此被钉成 default）
function isTextDraftUnchanged(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo, draft: string) {
  return (
    draft === storedMaaFWInputFieldValue(props.values[option.name], field.name) ||
    draft === fieldValue(option, field)
  )
}

function commitTextField(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const key = optionDraftKey(option.name, field.name)
  if (!(key in inputDrafts.value)) return
  const draft = inputDrafts.value[key]
  if (isTextDraftUnchanged(option, field, draft)) {
    clearTextDraft(option, field)
    return
  }
  return run(async () => {
    await saveField(option, field, draft)
    clearTextDraft(option, field)
  })
}

function commitPasswordField(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  const key = optionDraftKey(option.name, field.name)
  const draft = passwordDrafts.value[key]
  if (!draft) return
  return run(async () => {
    await saveField(option, field, draft)
    const next = { ...passwordDrafts.value }
    delete next[key]
    passwordDrafts.value = next
  })
}

function pick(option: MaaFWOptionInfo, field: MaaFWOptionInputInfo) {
  return run(async () => {
    const mode = maafwInputPathKind(field)
    if (!mode) return
    const { path } = await panel.pickPath({
      mode: mode === 'directory' ? 'folder' : 'file',
      defaultPath: fieldValue(option, field),
    })
    if (!path) return
    // 与手填一样先进草稿：校验不过就留在框里等用户改
    setTextDraft(option, field, path)
    await saveField(option, field, path)
    clearTextDraft(option, field)
  })
}

function findDraftField(key: string) {
  const { optionName, inputName } = parseOptionDraftKey(key)
  const option = optionByName.value.get(optionName)
  const field = option?.inputs.find(item => item.name === inputName)
  return option && field ? { option, field } : undefined
}

// 和已存值不同的文本 / 数字草稿、非空的密码草稿，才算没提交的改动
function hasPendingDrafts() {
  return (
    Object.entries(inputDrafts.value).some(([key, draft]) => {
      const item = findDraftField(key)
      return item && !isTextDraftUnchanged(item.option, item.field, draft)
    }) || Object.values(passwordDrafts.value).some(Boolean)
  )
}

// 离开页面前逐个提交草稿：等 props.values 换成刚存的那份再交下一个，否则后一个会盖掉前一个。
// 校验不过的照常弹提示、留在框里，返回 false 交给页面按未保存处理
registerOptionDrafts(async () => {
  for (const key of Object.keys(inputDrafts.value)) {
    const item = findDraftField(key)
    if (item) await commitTextField(item.option, item.field)
    await nextTick()
  }
  for (const key of Object.keys(passwordDrafts.value)) {
    const item = findDraftField(key)
    if (item) await commitPasswordField(item.option, item.field)
    await nextTick()
  }
  return !hasPendingDrafts()
})

function nestedGroups(option: MaaFWOptionInfo) {
  return activeMaaFWNestedOptionGroups(option, props.values[option.name])
}

</script>

<template>
  <div class="mss-option-editor">
    <div v-if="showToolbar" class="mss-option-toolbar">
      <a-input
        v-model:value="searchQuery"
        allow-clear
        :placeholder="t('searchSettings')"
        class="mss-option-search"
      />
    </div>

    <NoData
      v-if="!filteredOptions.length && (!lineage || searchQuery)"
      class="mss-option-empty"
      :description="searchQuery ? t('noMatchingSettings') : t('noConfigurableOptions')"
    />

    <template v-else>
      <div v-for="option in filteredOptions" :key="option.name" class="mss-option-item">
        <div class="mss-option-label">
          <img
            v-if="imageUrl(option.icon)"
            :src="imageUrl(option.icon)"
            alt=""
            class="mss-option-icon"
            @error="hideBrokenMaaFWIcon"
            @load="showLoadedMaaFWIcon"
          />
          {{ option.label || option.name }}
        </div>

        <a-radio-group
          v-if="option.type === 'switch'"
          :value="resolveMaaFWChoiceValue(option, values[option.name])"
          :disabled="disabled"
          class="mss-option-radio-group"
          @change="
            (e: { target: { value: string } }) =>
              run(() => saveValue(option, e.target.value))
          "
        >
          <a-radio v-for="item in displayCases(option)" :key="item.name" :value="item.name">
            <MaaFWOptionCaseLabel :case-item="item" />
          </a-radio>
        </a-radio-group>

        <a-select
          v-else-if="isMaaFWChoiceOption(option)"
          v-bind="selectPopup"
          :value="resolveMaaFWChoiceValue(option, values[option.name])"
          :disabled="disabled"
          style="width: 100%"
          :placeholder="t('pleaseChoose')"
          @change="(val: unknown) => run(() => saveValue(option, String(val ?? '')))"
        >
          <a-select-option v-for="item in option.cases" :key="item.name" :value="item.name">
            <MaaFWOptionCaseLabel :case-item="item" />
          </a-select-option>
        </a-select>

        <template v-else-if="option.type === 'checkbox'">
          <a-checkbox-group
            :value="checked(option)"
            :disabled="disabled"
            class="mss-option-checkbox-group"
            @change="(val: unknown) => changeCheckboxGroup(option, val)"
          >
            <a-checkbox
              v-for="item in option.cases"
              :key="item.name"
              :value="item.name"
              :disabled="isCheckboxCaseLocked(option, checked(option), item.name)"
            >
              <MaaFWOptionCaseLabel :case-item="item" />
            </a-checkbox>
          </a-checkbox-group>
        </template>

        <div v-else-if="option.type === 'input'" class="mss-input-grid">
          <a-form-item
            v-for="field in option.inputs"
            :key="field.name"
            class="mss-input-item"
            :class="{ 'mss-input-item-wide': Boolean(field.description) }"
          >
            <template #label>
              <span class="mss-input-label">
                <img
                  v-if="imageUrl(field.icon)"
                  :src="imageUrl(field.icon)"
                  alt=""
                  class="mss-option-icon"
                  @error="hideBrokenMaaFWIcon"
                  @load="showLoadedMaaFWIcon"
                />
                {{ field.label || field.name }}
              </span>
            </template>
            <a-switch
              v-if="isMaaFWBooleanInput(field) && !field.password"
              :checked-children="t('yes')"
              :un-checked-children="t('no')"
              :checked="isMaaFWTruthyInputText(fieldValue(option, field))"
              :disabled="disabled"
              @change="
                (val: boolean | string | number) =>
                  run(() => saveField(option, field, String(Boolean(val))))
              "
            />
            <div v-else-if="field.password" class="mss-inline-field">
              <a-input-password
                :value="passwordDrafts[optionDraftKey(option.name, field.name)] ?? ''"
                :disabled="disabled"
                autocomplete="new-password"
                :placeholder="
                  storedMaaFWInputFieldValue(values[option.name], field.name)
                    ? t('configured')
                    : field.description || field.name
                "
                @update:value="
                  (val: string) =>
                    (passwordDrafts = { ...passwordDrafts, [optionDraftKey(option.name, field.name)]: val })
                "
                @blur="commitPasswordField(option, field)"
                @press-enter="commitPasswordField(option, field)"
              />
              <a-button
                v-if="storedMaaFWInputFieldValue(values[option.name], field.name)"
                type="link"
                size="small"
                :disabled="disabled"
                @click="run(() => saveField(option, field, ''))"
              >
                {{ t('clear') }}
              </a-button>
            </div>
            <div v-else-if="maafwInputPathKind(field)" class="mss-inline-field">
              <a-input
                :placeholder="field.default || field.description || field.name"
                :value="currentTextValue(option, field)"
                :disabled="disabled"
                @update:value="(val: string) => setTextDraft(option, field, val)"
                @blur="commitTextField(option, field)"
                @press-enter="commitTextField(option, field)"
              />
              <a-button :disabled="disabled" @click="pick(option, field)">
                {{ t(maafwInputPathKind(field) === 'file' ? 'chooseFile' : 'chooseFolder') }}
              </a-button>
            </div>
            <a-input-number
              v-else-if="isMaaFWIntegerInput(field) || isMaaFWDecimalInput(field)"
              :value="currentNumberValue(option, field)"
              :precision="isMaaFWIntegerInput(field) ? 0 : undefined"
              :disabled="disabled"
              class="mss-number-input"
              @change="(val: number | string | null) => setTextDraft(option, field, val)"
              @blur="commitTextField(option, field)"
              @press-enter="commitTextField(option, field)"
            />
            <a-input
              v-else
              :placeholder="field.default || field.description || field.name"
              :value="currentTextValue(option, field)"
              :disabled="disabled"
              @update:value="(val: string) => setTextDraft(option, field, val)"
              @blur="commitTextField(option, field)"
              @press-enter="commitTextField(option, field)"
            />
            <MaaFWDescriptionView
              v-if="field.description"
              :content="field.description"
              :base-path="basePath"
              :open-external="panel.openExternal"
              class="mss-input-description"
            />
          </a-form-item>
        </div>
        <a-alert
          v-else
          type="warning"
          show-icon
          :message="t('unsupportedOptionType', { type: option.type })"
        />

        <MaaFWOptionNotes :option="option" :value="values[option.name]" />

        <div
          v-for="(group, index) in nestedGroups(option)"
          :key="index"
          class="mss-sub-options"
        >
          <TaskOptions
            :options="options"
            :names="group"
            :controller="controller"
            :resource="resource"
            :values="values"
            :save="save"
            :lineage="[...(lineage ?? []), option.name]"
          />
        </div>
      </div>
    </template>
  </div>
</template>

<style scoped>
.mss-option-editor {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.mss-option-toolbar {
  display: flex;
  justify-content: flex-end;
}

.mss-option-search {
  max-width: 280px;
}

.mss-option-item {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.mss-option-label,
.mss-input-label {
  display: flex;
  align-items: center;
  gap: 6px;
}

.mss-option-label {
  font-size: 14px;
  font-weight: 600;
  color: var(--ant-color-text);
}

.mss-option-icon {
  width: 18px;
  height: 18px;
  object-fit: contain;
  flex: none;
}

.mss-option-empty {
  padding: 24px;
  border: 1px dashed var(--ant-color-border);
  border-radius: 8px;
}

.mss-input-description {
  margin-top: 8px;
  color: var(--ant-color-text-secondary);
}

.mss-number-input {
  width: 100%;
}

.mss-option-radio-group,
.mss-option-checkbox-group {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 16px;
}

.mss-input-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px 16px;
}

.mss-input-item {
  margin-bottom: 0 !important;
}

.mss-input-item-wide {
  grid-column: 1 / -1;
}

.mss-inline-field {
  display: flex;
  align-items: center;
  gap: 8px;
}

.mss-inline-field > .ant-btn {
  flex: none;
}

.mss-sub-options {
  margin-top: 4px;
  margin-left: 16px;
  padding-left: 16px;
  border-left: 2px solid var(--ant-color-border-secondary);
}

@media (max-width: 768px) {
  .mss-option-toolbar {
    justify-content: stretch;
  }

  .mss-option-search {
    max-width: none;
  }

  .mss-input-grid {
    grid-template-columns: 1fr;
  }
}
</style>
