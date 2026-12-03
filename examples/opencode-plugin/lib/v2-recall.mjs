import { log } from "./utils.mjs"

const METADATA_KEY = "openviking"
const LEDGER_KEY_PREFIX = "recall-ledger/"
const LEDGER_VERSION = 1
// Bounded so a very long session cannot grow its ledger without limit.
const MAX_LEDGER_ENTRIES = 500
// A prompt that never reaches a model request (interrupted, rejected) leaves
// its prefetch behind; drop it once it is too old to be waited on.
const PENDING_TTL_MS = 10 * 60 * 1000

/**
 * Recall for OpenCode v2 that does not hold the send.
 *
 * The host awaits the `prompt` hook before it admits the user message, so a
 * network call there is time the user spends looking at a message that has
 * not appeared yet (#5148). Here `prompt` only starts the fetch. The `context`
 * hook, which runs right before each model request, waits for it for what is
 * left of `recallWaitMs` and injects whatever arrived.
 *
 * `context` edits are made per request and never persisted, unlike prompt
 * metadata. The block chosen for a message is therefore recorded in a ledger
 * and replayed byte for byte on every later request, so an old user message
 * reads the same after a restart and the provider's prefix cache keeps
 * hitting. The ledger lives in host storage, one key per session.
 */
export function createV2Recall({
  ctx,
  config,
  prepare,
  now = Date.now,
}) {
  const waitMs = Math.max(0, Number(config?.recallWaitMs ?? 5000))
  const persist = config?.recallLedger !== false
  const pending = new Map()
  const ledgers = new Map()
  // Session-start context that missed its message's budget. Profile and
  // archive are not tied to one query, so they ride on the next message
  // instead of being dropped; the message they missed is never rewritten.
  const carryover = new Map()
  const lifetimes = new Map()
  const writes = new Map()
  let disposed = false

  function prefetch(event) {
    const sessionID = event?.sessionID
    const messageID = event?.messageID
    if (disposed || !sessionID || !messageID) return
    prune()
    const startedAt = now()
    const deadline = startedAt + waitMs
    const lifetime = lifetimes.get(sessionID) ?? new AbortController()
    lifetimes.set(sessionID, lifetime)
    const key = entryKey(sessionID, messageID)
    if (pending.has(key)) return
    const entry = { sessionID, signal: lifetime.signal, startedAt, deadline }
    entry.result = Promise.resolve().then(() => prepare(event, {
      deadline,
      signal: lifetime.signal,
      publishStart: (text) => { entry.start = { text, finishedAt: now() } },
      publishRecall: (text) => { entry.recall = { text, finishedAt: now() } },
    }))
      .then((value) => ({ ...value, finishedAt: now() }))
      .catch((error) => {
        if (!lifetime.signal.aborted) logHookError("session.prompt", error)
        return {}
      })
    pending.set(key, entry)
  }

  async function inject(event) {
    const sessionID = event?.sessionID
    if (disposed || !sessionID || !Array.isArray(event?.messages)) return
    const lifetime = lifetimes.get(sessionID) ?? new AbortController()
    lifetimes.set(sessionID, lifetime)
    const ledger = await loadLedger(sessionID)
    if (lifetime.signal.aborted) return
    let recorded = false
    for (const message of event.messages) {
      if (message?.role !== "user" || !message.id) continue
      if (Array.isArray(message.content) && message.content.some((part) => part?.metadata?.[METADATA_KEY] === true)) continue
      let text = ledger.get(message.id)
      if (text === undefined) {
        const key = entryKey(sessionID, message.id)
        const entry = pending.get(key)
        if (entry) {
          entry.resolved ??= resolve(entry)
          text = await entry.resolved
          if (lifetime.signal.aborted) return
          record(ledger, message.id, text)
          recorded = true
          pending.delete(key)
        } else {
          // Messages admitted by releases that awaited recall in `prompt`
          // carry their blocks in persisted metadata.
          text = joinBlocks(message.metadata?.[METADATA_KEY]?.context)
        }
      }
      if (text) prepend(message, text)
    }
    if (recorded) {
      const write = (writes.get(sessionID) ?? Promise.resolve()).then(() => {
        if (!lifetime.signal.aborted) return saveLedger(sessionID, ledger)
      })
      writes.set(sessionID, write)
      await write
      if (writes.get(sessionID) === write) writes.delete(sessionID)
    }
  }

  async function forget(sessionID) {
    interrupt(sessionID)
    ledgers.delete(sessionID)
    if (!persist || !ctx?.storage?.remove) return
    try {
      await writes.get(sessionID)
      await ctx.storage.remove(LEDGER_KEY_PREFIX + sessionID)
    } catch (error) {
      logHookError("storage.remove", error)
    }
  }

  async function resolve(entry) {
    const remaining = Math.max(0, entry.deadline - now())
    let timer
    let onAbort
    const deadline = new Promise((done) => { timer = setTimeout(() => done(null), remaining) })
    const aborted = new Promise((done) => {
      onAbort = () => done(null)
      if (entry.signal.aborted) onAbort()
      else entry.signal.addEventListener("abort", onAbort, { once: true })
    })
    const result = await Promise.race([entry.result, deadline, aborted])
    clearTimeout(timer)
    entry.signal.removeEventListener("abort", onAbort)
    if (entry.signal.aborted) return ""
    const carried = carryover.get(entry.sessionID)
    carryover.delete(entry.sessionID)
    const onTime = (part) => part && (waitMs === 0 || part.finishedAt <= entry.deadline)
    if (onTime(result)) return joinBlocks([...(carried || []), result.context])
    const start = onTime(entry.start) ? entry.start.text : ""
    const recall = onTime(entry.recall) ? entry.recall.text : ""
    if (!start) {
      entry.result.then(({ startContext }) => {
        if (!startContext || entry.signal.aborted) return
        carryover.set(entry.sessionID, [startContext])
      })
    }
    return joinBlocks([...(carried || []), start, recall])
  }

  function interrupt(sessionID) {
    lifetimes.get(sessionID)?.abort()
    lifetimes.delete(sessionID)
    for (const [key, entry] of pending) {
      if (entry.sessionID === sessionID) pending.delete(key)
    }
    carryover.delete(sessionID)
  }

  function prune() {
    const cutoff = now() - PENDING_TTL_MS
    for (const [messageID, entry] of pending) {
      if (entry.startedAt < cutoff) pending.delete(messageID)
    }
  }

  function loadLedger(sessionID) {
    let ledger = ledgers.get(sessionID)
    if (!ledger) {
      ledger = readLedger(sessionID)
      ledgers.set(sessionID, ledger)
    }
    return ledger
  }

  async function readLedger(sessionID) {
    const ledger = new Map()
    if (!persist || !ctx?.storage?.get) return ledger
    try {
      const value = await ctx.storage.get(LEDGER_KEY_PREFIX + sessionID)
      if (value?.version === LEDGER_VERSION && Array.isArray(value.entries)) {
        for (const entry of value.entries) {
          if (Array.isArray(entry) && typeof entry[0] === "string" && typeof entry[1] === "string") {
            ledger.set(entry[0], entry[1])
          }
        }
      }
    } catch (error) {
      // An unreadable ledger costs one cache miss per old message, nothing more.
      logHookError("storage.get", error)
    }
    return ledger
  }

  async function saveLedger(sessionID, ledger) {
    if (!persist || !ctx?.storage?.set) return
    try {
      await ctx.storage.set(LEDGER_KEY_PREFIX + sessionID, {
        version: LEDGER_VERSION,
        entries: [...ledger],
      })
    } catch (error) {
      logHookError("storage.set", error)
    }
  }

  async function dispose() {
    disposed = true
    for (const lifetime of lifetimes.values()) lifetime.abort()
    lifetimes.clear()
    pending.clear()
    carryover.clear()
    ledgers.clear()
    await Promise.all(writes.values())
  }

  return { prefetch, inject, interrupt, forget, dispose }
}

const entryKey = (sessionID, messageID) => JSON.stringify([sessionID, messageID])

function record(ledger, messageID, text) {
  ledger.set(messageID, text)
  while (ledger.size > MAX_LEDGER_ENTRIES) {
    ledger.delete(ledger.keys().next().value)
  }
}

function joinBlocks(blocks) {
  if (!Array.isArray(blocks)) return ""
  return blocks.filter((block) => typeof block === "string" && block).join("\n\n")
}

function prepend(message, text) {
  if (typeof message.content === "string") message.content = [{ type: "text", text: message.content }]
  if (!Array.isArray(message.content)) message.content = []
  message.content.unshift({
    type: "text",
    text,
    metadata: { [METADATA_KEY]: true },
  })
}

function logHookError(hook, error) {
  log("WARN", "v2", `OpenCode v2 ${hook} failed`, {
    error: error?.message ?? String(error),
  })
}
