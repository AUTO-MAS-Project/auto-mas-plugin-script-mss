import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'
import { Script } from 'node:vm'

const root = new URL('../../src/mss_adapter/ui/', import.meta.url)
const { pages } = JSON.parse(readFileSync(new URL('manifest.json', root), 'utf8'))

for (const [name, { web }] of Object.entries(pages)) {
  test(name, () => {
    const js = readFileSync(new URL(web.entry, root), 'utf8')
    assert.ok(js.includes('__AUTO_MAS_PLUGIN_MODULE__'))
    new Script(js, { filename: web.entry })
    for (const style of web.styles) {
      const css = readFileSync(new URL(style, root), 'utf8')
      assert.ok(css.trim().length > 0)
    }
  })
}

test('save failures preserve host details and use the active panel locale only as a fallback', async () => {
  const ts = await import('typescript')
  const source = readFileSync(new URL('../src/shared/requireSaved.ts', import.meta.url), 'utf8')
  const { outputText } = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext } })
  const { useRequireSaved } = await import('data:text/javascript;base64,' + Buffer.from(outputText).toString('base64'))

  // Both a successful save and a failure with host diagnostics bypass fallback translation.
  const withoutFallback = useRequireSaved(() => assert.fail('fallback not expected'))
  withoutFallback({ ok: true })
  assert.throws(() => withoutFallback({ ok: false, message: 'read-only volume' }), { message: 'read-only volume' })
  for (const locale of ['zh-CN', 'zh-TW', 'en-US', 'ja-JP', 'de-DE', 'sv-SE']) {
    const catalog = JSON.parse(readFileSync(new URL('../i18n/' + locale + '.json', root), 'utf8'))
    const message = catalog['plugins.mss_adapter.panel.saveFailed']
    assert.ok(message, locale)
    if (locale !== 'zh-CN') assert.notEqual(message, '保存失败', locale)
    const check = useRequireSaved(key => catalog['plugins.mss_adapter.panel.' + key])
    assert.throws(() => check({ ok: false }), { message })
    assert.throws(() => check({ ok: false, message: '' }), { message })
  }
  for (const { web } of Object.values(pages)) {
    const js = readFileSync(new URL(web.entry, root), 'utf8')
    assert.ok(js.includes('saveFailed'), web.entry)
    assert.ok(!js.includes('保存失败'), web.entry)
  }
})
