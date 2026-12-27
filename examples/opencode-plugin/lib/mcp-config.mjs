import { resolve as resolvePath } from "node:path"
import { parseExtraHeaders } from "./shared/mcp-proxy-config.mjs"
import { buildOvHeaders } from "./shared/ov-http.mjs"

export function createOpenVikingV2McpConfig(config) {
  const actorPeerId = config.effectivePeer?.peerId || config.peerId
  return {
    type: "remote",
    url: config.mcpUrl,
    oauth: false,
    // Each OpenCode location owns its workspace peer and credentials.
    pool: false,
    headers: {
      ...parseExtraHeaders(process.env.OPENVIKING_EXTRA_HEADERS),
      ...buildOvHeaders(config, { actorPeerId }),
    },
    codemode: false,
    timeout: {
      startup: 15000,
      catalog: 15000,
      execution: 15000,
    },
  }
}

export function openVikingSkillsDir(pluginRoot) {
  return resolvePath(pluginRoot, "skills")
}
