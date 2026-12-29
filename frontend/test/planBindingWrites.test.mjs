import assert from 'node:assert/strict'
import test from 'node:test'
import { createPlanBindingWrites } from '../src/features/queue/planBindingWrites.ts'

const binding = planMode => ({ planMode, plans: [{ label: planMode, value: planMode }] })
const context = () => ({ value: { ...binding('Fixed'), controller: 'old' } })
const deferred = () => {
  let resolve, reject
  const promise = new Promise((yes, no) => { resolve = yes; reject = no })
  return { promise, resolve, reject }
}

test('rapid plan selections are submitted in click order, including after one fails', async () => {
  const current = context()
  const first = deferred()
  const calls = []
  const queue = createPlanBindingWrites(current, value => {
    calls.push(value)
    return value === 'A' ? first.promise : Promise.resolve(binding(value))
  })
  const a = queue.save('A')
  const b = queue.save('B')
  await Promise.resolve()
  assert.deepEqual(calls, ['A'])
  first.reject(Error('missing plan'))
  await assert.rejects(a, /missing plan/)
  await b
  await queue.settled()
  assert.deepEqual(calls, ['A', 'B'])
  assert.equal(current.value.planMode, 'B')
})

test('an older context read preserves only the newer binding; a fresh read can replace it', async () => {
  const current = context()
  const queue = createPlanBindingWrites(current, async value => binding(value))
  const oldRead = queue.readRevision()
  await queue.save('A')
  queue.applyRead({ ...binding('Fixed'), controller: 'new' }, oldRead)
  assert.deepEqual(current.value, { ...binding('A'), controller: 'new' })
  queue.applyRead({ ...binding('Fixed'), controller: 'latest' }, queue.readRevision())
  assert.deepEqual(current.value, { ...binding('Fixed'), controller: 'latest' })
})

test('normal navigation can await accepted choices, while disposed panels never submit queued choices', async () => {
  const current = context()
  const first = deferred()
  const calls = []
  const queue = createPlanBindingWrites(current, value => {
    calls.push(value)
    return first.promise
  })
  const a = queue.save('A')
  const b = queue.save('B')
  let settled = false
  const leaving = queue.settled().then(() => { settled = true })
  await Promise.resolve()
  assert.deepEqual(calls, ['A'])
  assert.equal(settled, false)
  queue.dispose()
  first.resolve(binding('A'))
  await Promise.all([a, b, leaving])
  assert.deepEqual(calls, ['A'])
  assert.equal(current.value.planMode, 'Fixed')
  assert.equal(settled, true)
})


test('a crossing read before acknowledgment rereads the authoritative binding after the write', async () => {
  const current = context()
  const delayedAck = deferred()
  const queue = createPlanBindingWrites(current, () => delayedAck.promise)
  const oldRead = queue.readRevision()
  const write = queue.save('B')
  assert.equal(queue.applyRead({ ...binding('Fixed'), controller: 'new' }, oldRead), true)
  let reads = 0
  const reconcile = queue.reconcile(async () => {
    reads++
    return binding('Fixed')
  }, () => true)
  await Promise.resolve()
  assert.equal(reads, 0)
  delayedAck.resolve(binding('B'))
  await Promise.all([write, reconcile])
  assert.equal(reads, 1)
  assert.deepEqual(current.value, { ...binding('Fixed'), controller: 'new' })
})

test('a fresh read cannot block a newer choice and rereads only across that real choice', async () => {
  const current = context()
  const queue = createPlanBindingWrites(current, async value => binding(value))
  const oldRead = queue.readRevision()
  await queue.save('B')
  assert.equal(queue.applyRead({ ...binding('Fixed'), controller: 'new' }, oldRead), true)
  const firstRead = deferred()
  const started = deferred()
  let reads = 0
  const reconcile = queue.reconcile(() => {
    reads++
    if (reads === 1) {
      started.resolve()
      return firstRead.promise
    }
    return Promise.resolve(binding('A'))
  }, () => true)
  await started.promise
  await queue.save('A')
  assert.equal(current.value.planMode, 'A')
  firstRead.resolve(binding('Fixed'))
  await reconcile
  assert.equal(reads, 2)
  assert.deepEqual(current.value, { ...binding('A'), controller: 'new' })
})

test('a superseded reconciliation never replaces the newer context, and failed reads do not block writes', async () => {
  const current = context()
  const queue = createPlanBindingWrites(current, async value => binding(value))
  const oldRead = queue.readRevision()
  await queue.save('B')
  assert.equal(queue.applyRead({ ...binding('Fixed'), controller: 'new' }, oldRead), true)
  const delayed = deferred()
  const started = deferred()
  let latest = true
  const reconcile = queue.reconcile(() => { started.resolve(); return delayed.promise }, () => latest)
  await started.promise
  latest = false
  queue.applyRead({ ...binding('A'), controller: 'latest' }, queue.readRevision())
  delayed.resolve(binding('Fixed'))
  await reconcile
  assert.deepEqual(current.value, { ...binding('A'), controller: 'latest' })
  await assert.rejects(queue.reconcile(async () => { throw Error('read failure') }, () => true), /read failure/)
  await queue.save('B')
  assert.equal(current.value.planMode, 'B')
})
