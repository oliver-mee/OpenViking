import test from "node:test"
import assert from "node:assert/strict"
import { readFile } from "node:fs/promises"
import { fileURLToPath } from "node:url"
import { dirname, join } from "node:path"
import { resolveConnection } from "../lib/shared/credentials.mjs"
import { createOpenVikingV2McpConfig } from "../lib/mcp-config.mjs"

const testDir = dirname(fileURLToPath(import.meta.url))

test("OpenCode v2 uses the resolved HTTP endpoint and the same peer as the hooks", () => {
  const env = {
    OPENVIKING_CREDENTIAL_SOURCE: "env",
    OPENVIKING_URL: "https://example.com/gateway/",
    OPENVIKING_API_KEY: "test-key",
    OPENVIKING_AUTH_MODE: "api_key",
    OPENVIKING_USER: "private",
  }
  const config = resolveConnection("opencode", { env })
  const entry = createOpenVikingV2McpConfig({ ...config, effectivePeer: { peerId: "agent-a" } })

  assert.equal(entry.type, "remote")
  assert.equal(entry.url, "https://example.com/gateway/mcp")
  assert.equal(entry.oauth, false)
  assert.equal(entry.pool, false)
  assert.equal(entry.headers.Authorization, "Bearer test-key")
  assert.equal(entry.headers["X-OpenViking-Actor-Peer"], "agent-a")
  assert.equal(entry.headers["X-OpenViking-User"], undefined)
  assert.equal(entry.codemode, false)
  assert.deepEqual(entry.timeout, { startup: 15000, catalog: 15000, execution: 15000 })

  env.OPENVIKING_MCP_URL = "https://example.com/custom/mcp?tenant=1"
  env.OPENVIKING_AUTH_MODE = "trusted"
  const custom = createOpenVikingV2McpConfig(resolveConnection("opencode", { env }))
  assert.equal(custom.url, env.OPENVIKING_MCP_URL)
  assert.equal(custom.headers["X-OpenViking-User"], "private")
})

test("OpenCode plugin exports a v2 setup without importing @opencode/plugin", async () => {
  const source = await readFile(join(testDir, "../index.mjs"), "utf8")

  assert.match(source, /id:\s*"openviking"/)
  assert.match(source, /async setup\(ctx\)/)
  assert.match(source, /async server\(input\)/)
  assert.doesNotMatch(source, /@opencode\/plugin/)
})
