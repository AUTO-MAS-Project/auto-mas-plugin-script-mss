export type PlanBinding = {
  planMode: string
  plans: { label: string; value: string }[]
}

// Plan selections use a scoped endpoint, not the host's saveConfig queue.
export function createPlanBindingWrites<T extends PlanBinding>(
  context: { value: T | undefined },
  write: (value: string) => Promise<PlanBinding>,
) {
  let tail = Promise.resolve()
  let revision = 0
  let intent = 0
  let pendingWrites = 0
  let disposed = false

  function save(value: string) {
    intent++
    pendingWrites++
    const pending = tail.then(async () => {
      if (disposed) return
      const { planMode, plans } = await write(value)
      if (disposed) return
      revision++
      if (context.value) context.value = { ...context.value, planMode, plans }
    }).finally(() => { pendingWrites-- })
    // A rejected selection must not prevent the next explicit selection.
    tail = pending.catch(() => undefined)
    return pending
  }

  function applyRead(next: T, readRevision: number) {
    const current = context.value
    const crossed = !!current && (readRevision !== revision || pendingWrites > 0)
    context.value = crossed
      ? { ...next, planMode: current.planMode, plans: current.plans }
      : next
    return crossed
  }

  async function reconcile(read: () => Promise<PlanBinding>, isCurrent: () => boolean) {
    // A read crossing a PUT acknowledgment cannot distinguish a stale read
    // from a newer server change. Read just the binding after accepted writes.
    while (!disposed && isCurrent()) {
      const rereadIntent = intent
      await tail
      if (disposed || !isCurrent()) return
      if (rereadIntent !== intent) continue
      const { planMode, plans } = await read()
      if (disposed || !isCurrent()) return
      // Do not block writes on this read. Only another actual selection can
      // justify another reconciliation; without one, this reads exactly once.
      if (rereadIntent !== intent) continue
      if (context.value) context.value = { ...context.value, planMode, plans }
      return
    }
  }

  return {
    save,
    applyRead,
    reconcile,
    readRevision: () => revision,
    settled: () => tail,
    dispose: () => { disposed = true },
  }
}
