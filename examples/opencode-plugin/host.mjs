/**
 * OpenCode 2 runs the plugin inside its own process and hands it no
 * transcript file: the wiring in lib/v2-plugin.mjs puts the session's messages
 * (`ctx.session.context()`) into the payload, and `decode` reads them. A sent
 * message is remembered by its OpenCode id, so a message that comes back after
 * a compaction is not sent twice.
 */

import { readFileSync } from "node:fs"
import { join } from "node:path"

import { normalizeToolName } from "./lib/shared/uri-guard.mjs"

const SESSION_HISTORY_TOOL = "openviking_session_history"

const TOOL_HINTS = {
  read: { tool: "openviking_read", example: (uri) => `openviking_read(uris=["${uri}"])` },
  glob: { tool: "openviking_glob", example: (uri) => `openviking_glob(uri="${uri}", pattern="**/*")` },
  grep: {
    tool: "openviking_search",
    example: (uri, args = {}) => `openviking_search(query="${String(args.pattern ?? "").replaceAll('"', '\\"')}", target_uri="${uri}")`,
  },
  bash: { tool: "openviking_read or openviking_search", example: (uri) => `openviking_read(uris=["${uri}"])` },
  shell: { tool: "openviking_read or openviking_search", example: (uri) => `openviking_read(uris=["${uri}"])` },
}

const textOf = (content) => (Array.isArray(content) ? content : [])
  .filter((item) => item?.type === "text" && typeof item.text === "string")
  .map((item) => item.text)
  .join("\n\n")
const legacyRows = (rows) => Array.isArray(rows) ? rows.filter((row) => Array.isArray(row) && row[1]) : []

function errorText(error) {
  if (typeof error === "string") return error
  return typeof error?.message === "string" ? error.message : ""
}

/** One OpenCode 2 message as a turn, or null when it has nothing to send. Reasoning is dropped. */
function turnOf(message) {
  if (!message?.id) return null
  if (message.type === "user") {
    const text = typeof message.text === "string" ? message.text : ""
    return text.trim() ? { role: "user", content: text, turnId: message.id } : null
  }
  if (message.type !== "assistant") return null
  const content = []
  for (const block of message.content ?? []) {
    if (block?.type === "text" && typeof block.text === "string") content.push({ type: "text", text: block.text })
    else if (block?.type === "tool") {
      content.push({
        type: "tool",
        id: block.id,
        name: block.name,
        state: { status: block.state?.status, input: block.state?.input, error: block.state?.error },
        output: textOf(block.state?.content) || errorText(block.state?.error),
      })
    }
  }
  if (content.length === 0) return null
  return { role: "assistant", content: textOf(content), turnId: message.id, payload: { role: "assistant", content } }
}

/** @param {import("./lib/shared/flow/host.d.mts").DecodeInput} input */
export function decode({ cursor = {}, payload = {} }, legacyMessages = []) {
  const messages = Array.isArray(payload.messages) ? payload.messages : []
  const recovered = Array.isArray(cursor.legacyRecovered) ? cursor.legacyRecovered : []
  const sent = new Set([...(Array.isArray(cursor.ids) ? cursor.ids : []), ...recovered])
  const outstanding = Array.isArray(cursor.legacyPending)
    ? cursor.legacyPending.filter((id) => !sent.has(id))
    : []
  // The 0.5 plugin kept the id of the last message it captured in plugin storage.
  const after = cursor.after ? messages.findIndex((message) => message?.id === cursor.after) : -1
  for (const message of messages.slice(0, after + 1)) if (message?.id) sent.add(message.id)
  // Bounded by the context window: an id no longer in it cannot come back.
  const present = new Set(messages.map((message) => message?.id))
  const restored = legacyRows(legacyMessages).flatMap(([id, message]) => {
    if (!outstanding.includes(id) || present.has(id)) return []
    const parts = legacyRows(message.parts).map(([, part]) => part)
    if (!parts.length || !["user", "assistant"].includes(message.role)) return []
    return [{ role: message.role, content: textOf(parts), turnId: id, payload: { role: message.role, content: parts } }]
  })
  const pending = [...restored, ...messages
    .filter((message) => message?.id && !sent.has(message.id)).map(turnOf).filter(Boolean)]
  const kept = [...sent].filter((id) => present.has(id))
  return {
    turns: pending,
    cursorAfter(count) {
      const settled = new Set(pending.slice(0, count).map((turn) => turn.turnId))
      const remaining = outstanding.filter((id) => !settled.has(id))
      const carried = [...recovered, ...outstanding.filter((id) => settled.has(id))]
      return {
        ids: [...kept, ...settled],
        ...(remaining.length ? { legacyPending: remaining } : {}),
        ...(carried.length ? { legacyRecovered: carried } : {}),
      }
    },
  }
}

function legacySession(dataDir, sessionID) {
  if (!dataDir || !sessionID) return null
  try {
    const state = JSON.parse(readFileSync(join(dataDir, "openviking-session-state.json"), "utf8"))
    return state.sessions?.[sessionID] ?? null
  } catch {
    return null
  }
}

/**
 * The OpenCode host. `dataDir` is where the 0.5 plugin kept its session state;
 * `mcpEnabled` says whether the bundled MCP server, which fills
 * session_history's `session`, is registered.
 *
 * @returns {import("./lib/shared/flow/host.d.mts").Host}
 */
export function createOpencodeHost({ dataDir = "", mcpEnabled = true } = {}) {
  return {
    id: "opencode",
    sessionPrefix: "oc-",
    events: {
      "session.created": "start",
      prompt: "prompt",
      "execution.ended": "turnEnd",
      compaction: "compactSoon",
      "session.commit": "explicitCommit",
      "session.deleted": "end",
      "execute.before": "toolCall",
    },
    facts: {
      // The prompt hook is the only place the plugin can add context.
      profileAt: "firstPrompt",
      compactionDropsProfile: true,
      // context() no longer returns the turns before a compaction once it ends.
      compactionDropsTranscript: true,
      transcript: false,
      historySession: mcpEnabled ? "default" : "explicit",
    },
    toolHints: TOOL_HINTS,
    read(event, payload) {
      const parent = payload.parentID || ""
      return {
        sessionId: parent || payload.sessionID,
        ...(parent ? { child: `subagent-${payload.sessionID}` } : {}),
        cwd: payload.directory || undefined,
        ...(event === "prompt" ? { prompt: String(payload.prompt || "").trim(), eventId: payload.messageID || undefined } : {}),
        legacy: { sessionID: payload.sessionID, after: payload.storedCursor },
      }
    },
    decode(input) {
      const legacy = input.cursor?.legacyPending?.length
        ? legacySession(dataDir, input.payload?.sessionID)
        : null
      return decode(input, legacy?.messages)
    },
    legacyCursor(_nativeId, read) {
      const legacy = legacySession(dataDir, read.legacy?.sessionID)
      const rows = legacyRows(legacy?.messages)
      const ids = rows.filter(([, message]) => message?.captured).map(([id]) => id)
      const pending = rows.filter(([, message]) => !message?.captured && message?.parts?.length).map(([id]) => id)
      const after = read.legacy?.after
      if (!legacy && !after) return undefined
      const uncommitted = legacy?.captureSeq !== undefined
        ? legacy.captureSeq > (legacy.committedSeq ?? 0)
        : !legacy || (legacy.lastActivityAt ?? 0) > (legacy.lastCommitTime ?? 0)
      return { ids, ...(after ? { after } : {}), legacyPending: pending, legacyUncommitted: uncommitted }
    },
    tool(payload) {
      const name = normalizeToolName(payload.tool)
      if (!name) return null
      if (name === SESSION_HISTORY_TOOL) return { history: payload.input }
      return { name, input: payload.input && typeof payload.input === "object" ? payload.input : {} }
    },
    emit: (_event, output) => output,
  }
}

export default createOpencodeHost()
