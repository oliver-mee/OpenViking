# OpenViking downstream deployment

## Source model

- `main` mirrors `https://github.com/volcengine/OpenViking.git`.
- `ome/deploy` carries the main-based reconciliation approved on 3 December 2026 and the fixes from
  [PATCHES.md](PATCHES.md). The namespace avoids Codex's marketplace checkout
  treating a bare `deploy` ref as ambiguous with this repository's `deploy/`
  directory.
- Fix branches target upstream `main`. The reconciliation integration commit
  keeps the previous deploy history as its first parent and uses the qualified
  candidate tree. See [PATCHES.md](PATCHES.md) for the base and patch ledger.

## Release build

Build from a clean archive of the release tag. OpenViking's SCM tag parser only
accepts numeric upstream tags, so set the fork package version explicitly:

```bash
fork_version=0.5.7+ome.2
SETUPTOOLS_SCM_PRETEND_VERSION="$fork_version" uv build --wheel
```

Build the reconciled branch's native libraries from the selected source.
`scripts/build_fastmcp_candidate.py` and `scripts/deploy_fastmcp_candidate.py`
reproduce the historical v0.5.5 migration and carry that release's fixed paths.

Release only a commit that is on `origin/ome/deploy` and carries a pushed
`ome-<version>` tag. A wheel built from any other branch is a candidate for
testing, not a release; merge its commits into `ome/deploy` and tag before
deploying it as the live service. Record the tag in the release metadata.

Refresh the stable MCP proxy that agent configs launch from the same tag:
`git archive <tag> agent-plugins | tar -x --strip-components=1 -C ~/.local/share/openviking/agent-plugins`,
then write the tag and commit to `~/.local/share/openviking/agent-plugins/SOURCE`.
Never point agent configs at a worktree.

Store the wheel, an exact requirements export, checksums and deployment metadata
under:

```text
~/.local/share/openviking/releases/<fork-version>/
```

The package requires the `bot` extra and a Linux ARM64 native build. Run the
affected Python suites, the Codex and OpenCode plugin suites, and the plugin
version gate before promoting the artifact.

## Server update

Staged qualification must compare the old and new Gateway tool inventories.
If a profile previously relied on the built-in write exclusions, explicitly
preserve those exclusions before deploying v0.5.5. Preserve existing backend
choices, check for partial imports, and budget for first-use index backfill.

1. Confirm no pending or running ingestion tasks.
2. Back up the complete workspace, OpenViking config, systemd user unit and the
   current uv tool environment.
3. Stop `openviking.service`. Stop any other participants that write to the same
   workspace before installation. Keep isolated canaries on their own workspace.
4. Install the qualified wheel and exact dependency set into the versioned uv
   tool environment.
5. Start `openviking.service` and verify the running version, process identity,
   health, retrieval, a resource read, session capture and Kanban access.

The service remains:

```text
ExecStart=%h/.local/bin/openviking-server --with-bot
```

## Select stored skills by peer

Put one row per existing `X-OpenViking-Actor-Peer` label under
`server.peer_skills` in `ov.conf`. Restart the server to apply the rows.
This example uses fictitious labels and names.

```json
{
  "server": {
    "peer_skills": {
      "agent-example": ["user:guide", "agent:guide"],
      "agent-empty": []
    }
  }
}
```

Use `ov skills list` to check the exact names. `user:` selects the authenticated
user's private package and `agent:` selects the account's shared package.
A missing package never falls back to the other scope.

All peers keep the bundled guides. With no map, no header, or an unknown
label, clients get only the bundles as MCP skills and keep normal search.
A row adds its stored packages to native and legacy MCP resources and limits
skill hits in MCP `find` and `search` to that row. An empty row selects none.
Peer labels choose discovery. Authentication, ACLs, explicit `viking://`
reads and the REST skills API stay unchanged.

Use the returned `skill://stored/<revision>/<scope>/<name>/SKILL.md` URI.
A package change invalidates previous file URIs. Refresh the catalogue to
get the new revision. FastMCP validates the visible files on each request.
OpenCode 2.6.7 rejects nested metadata values and multiline quoted YAML.
The MCP export writes each header field on one line and encodes non-string
metadata values as JSON strings before calculating file sizes, digests and
the revision. The instruction body, package assets and stored source stay
unchanged. Explicit OpenViking reads still return the original header.
Hidden files, generated summaries and source metadata stay out of the
catalogue. Missing, inaccessible or invalid packages are omitted.
In OpenCode, check the server-qualified IDs in `/api/skill`. The first ACP
command menu can arrive before discovery finishes.

## Client plugins

- Claude Code and Codex use the `openviking` marketplace from `oliver-mee/OpenViking` ref
  `ome/deploy`. The fork's Claude marketplace points at the unified
  `examples/agent-hook-plugin` directory. Codex resolves that directory from its
  repository marketplace. Record the ref or release tag used by each host.
- Install the native OpenCode package from the release tag with
  `opencode plugin add 'github:oliver-mee/OpenViking#<release-tag>::path:examples/opencode-plugin'`.
  The package includes the server and TUI entrypoints and the generated runtime.
  For a source installation, follow the layout in
  [OpenCode install instructions](examples/opencode-plugin/INSTALL.md).
  Keep only one installation active in OpenCode's config and discovery paths.
- Install the companion Toolkit core pack before updating these bundles. It owns
  `openviking-memory`, `openviking-skills`, `ov-experience-memory` and
  `openviking-rule-search`, plus the resource, troubleshooting and Kanban skills.
  Claude Code and Codex retain their own `ov-memory-doctor` and local scripts.
  Hooks, MCP tools and server-stored skill catalogues remain adapter-owned.
- Update through native marketplace commands. For OpenCode's source install,
  replace the plugin directory from a qualified complete artifact rather than
  copying over it, which would retain removed skills. Keep rollback outside the
  discovered plugins directory.
- Verify fresh skill discovery, plugin version and MCP registration. Existing
  sessions may retain loaded prose; do not interrupt them merely to refresh it.

### Orca prompt attribution

Release `ome-0.5.7-4` updates the client bundles and leaves the server on its
existing release. Use the tagged Hermes provider directory
`examples/hermes-plugin`, including its generated `orca-frames.json`.
Capture uses the original transcript for cursors and the stripped user message
for writes. Prompt recall uses the same rules before querying the server.

The four adapters use the frame recognizer wherever the exact format appears.
Hermes does not receive a reliable bot workspace for a shared gateway's native
chat. Exact bounds provide the same protection across all four adapters.
Markdown code examples, truncated frames, and unfenced SOUL.md updates whose
body cannot be confirmed against a local bot file stay intact.

The weekly Orca automation runs `scripts/orca-capture-drift.py` as a precheck on
omevps. It reads the local AGFS account's current and archived messages and uses
peer IDs from the bot home configs. The latest receipt contains counts only.
Any increase for a bot peer wakes Leonard to report the counts in Orca.

## Rollback

Stop the service, restore the prior uv tool environment and client plugin
configuration. If migrations ran, restore the pre-upgrade workspace before starting the previous server. Do not run old and new lock participants together.
