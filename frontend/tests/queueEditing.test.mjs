import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { registerHooks } from 'node:module'
import test from 'node:test'

// 队列模块按打包器口径省略扩展名，直接用 Node 跑时补上。
registerHooks({
  resolve(specifier, context, next) {
    const own = context.parentURL?.endsWith('.ts') && specifier.startsWith('.')
    return next(own ? specifier + '.ts' : specifier, context)
  },
})

const { optionDraftKey, retainDraftsForUnchangedFields } = await import(
  '../src/features/queue/optionDrafts.ts'
)
const { findMaaFWCheckboxCountViolations } = await import(
  '../src/features/queue/maafwOptionValues.ts'
)
const { countMaaFWQueueReplacementImports } = await import(
  '../src/features/queue/maafwQueueSource.ts'
)
const { markMaaFWTasksSeen, resolveMaaFWNewTaskNames } = await import(
  '../src/features/queue/maafwTaskChanges.ts'
)

test('回读后只丢已存值变了的字段草稿，同一选项里别的字段照样留着', () => {
  const drafts = {
    [optionDraftKey('Login', 'server')]: 'draft-server',
    [optionDraftKey('Login', 'user')]: 'draft-user',
    [optionDraftKey('Other', 'text')]: 'draft-text',
  }
  assert.deepEqual(
    retainDraftsForUnchangedFields(
      drafts,
      { Login: { server: 'A', user: 'u' } },
      { Login: { server: 'B', user: 'u' }, Mode: 'Yes' }
    ),
    { [optionDraftKey('Login', 'user')]: 'draft-user', [optionDraftKey('Other', 'text')]: 'draft-text' }
  )
})

test('勾选数检查沿当前展开的子选项逐层走，没展开的不算', () => {
  const option = (name, extra) => [
    name,
    { name, controller: [], resource: [], cases: [], inputs: [], hotkeys: [], ...extra },
  ]
  const options = new Map([
    option('Mode', {
      type: 'switch',
      cases: [
        { name: 'No', option: [] },
        { name: 'Yes', option: ['Targets'] },
      ],
    }),
    option('Targets', {
      type: 'checkbox',
      minCount: 2,
      cases: [{ name: 'a', option: [] }, { name: 'b', option: [] }],
    }),
  ])
  const violations = values =>
    findMaaFWCheckboxCountViolations(['Mode'], options, values, {
      controllerName: '',
      resourceName: '',
    }).map(item => item.name)
  assert.deepEqual(violations({ Mode: 'Yes', Targets: ['a'] }), ['Targets'])
  assert.deepEqual(violations({ Mode: 'Yes', Targets: ['a', 'b'] }), [])
  assert.deepEqual(violations({ Mode: 'No', Targets: ['a'] }), [])
})

test('导入条数不算与当前前置任务重复而被去掉的项', () => {
  const isPretask = id => id.startsWith('pre')
  const source = { entries: [{ id: 'pre1' }, { id: 'pre2' }, { id: 'Daily' }] }
  assert.equal(
    countMaaFWQueueReplacementImports(source, { taskOrder: ['pre1', 'Daily'] }, isPretask),
    2
  )
})

test('首次打开不标 NEW，之后只标没见过的，露过面就不再标', () => {
  const store = new Map()
  globalThis.localStorage = {
    getItem: key => store.get(key) ?? null,
    setItem: (key, value) => store.set(key, value),
  }
  try {
    assert.deepEqual([...resolveMaaFWNewTaskNames('s', ['A'])], [])
    assert.deepEqual([...resolveMaaFWNewTaskNames('s', ['A', 'B'])], ['B'])
    markMaaFWTasksSeen('s', ['B'])
    assert.deepEqual([...resolveMaaFWNewTaskNames('s', ['A', 'B'])], [])
    assert.deepEqual([...store.keys()], ['maafw-seen-tasks:s'])
  } finally {
    delete globalThis.localStorage
  }
})

test('六种语言的词条一一对应，译文里的占位符与中文相同', () => {
  const read = locale =>
    JSON.parse(readFileSync(new URL(`../../src/mss_adapter/i18n/${locale}.json`, import.meta.url), 'utf8'))
  const placeholders = text => (text.match(/\{\w+\}/g) ?? []).sort()
  const base = read('zh-CN')
  for (const locale of ['zh-TW', 'en-US', 'ja-JP', 'de-DE', 'sv-SE']) {
    const messages = read(locale)
    assert.deepEqual(Object.keys(messages).sort(), Object.keys(base).sort(), locale)
    for (const [key, text] of Object.entries(messages)) {
      assert.deepEqual(placeholders(text), placeholders(base[key]), `${locale} ${key}`)
    }
  }
})
