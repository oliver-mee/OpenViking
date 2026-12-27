# OpenViking deploy patch ledger

The reconciliation starts at upstream main `5ae5f36322a95e7902e241df3fb755b2a1b7e08c`.
The previous deploy tip was `3148abd9a885febf38761c86f097201ac93a0745` (base
`v0.5.5`, `4f4b09c8b81cc52cc0361ec7d9f189ce0ccda35b`). The recovery ref is
`refs/recovery/ome-deploy-20261203` in the reconciliation repository.

| Previous commit | Behavior and disposition |
| --- | --- |
| `4601f5b43` | Port #6867 retrieval tags through the current Compile document finalizer, including metadata-only changes. |
| `a90f04b7d` | Retire the Codex version-cache link workaround. Current Codex validates plugin roots before hooks run and rejects those links (#5986). |
| `dd13f597a` | Use upstream's serialized capture and commit watermark. Quiet cleanup commits when capture or migrated state indicates outstanding work. |
| `8097ec638` | Use upstream #7582's deferred registration and project overrides. Prepare profile and retrieval concurrently in the shared flow. |
| `ad105c6b7` | Historical release record. Use current version manifests and the tagged build command. |
| `78e686513`, `b12bec4f` | Keep the namespaced `ome/deploy` ref and native marketplace routing. |
| `dab607f16`, `56b2d5c92` | Claude, Codex and OpenCode rely on Toolkit for shared skills. Other hosts keep their generated copy. |
| `b196f4ef2` | Use upstream's per-session lock and atomic state files. Migrate old capture cursors, commit watermarks and pending messages that have left the native conversation window. |
| `b59b467f1` | Begin OpenCode recall on prompt intake, then wait at model context construction with a per-message deadline and replay ledger. |
| `4662c70b3` | Keep upstream's standalone Doctor with read-only config resolution. Port native RPC diagnostics and intentional capture-before-commit through the shared lock. |
| `333ecbe5b`, `66da63aed` | Port opt-in skill experience enrichment, including unpaged UTF-8 file reads. |
| `022c3bc97` | Validate every digest citation before bounding the output. Preserve complete citation suffixes on fresh and cached results. |
| `18c6092bc`, `cda3607d5` | Port the opt-in native compressor into the shared recall pipeline, leaving time for raw fallback. |
| `450cb1b5e` | Port opt-in compaction context from a completed archive while keeping the host transcript and native summary. |
| `1c229a861` | Port native terminal controls and stored-context inspector. |
| `0c82df8fd8` | Regenerate runtime and skills from their current owners. Version the shipped plugin packages. |
| `904ac809d` | Use the upstream flow's `recallExcludeUris` forwarding. |
| `febec0efc`, `743a9e649` | Preserve structured native diagnostics with identity-based plugin matching. |
| `5fab0ce70` | Retain patch provenance in this ledger. |
| `e11ad7e5f` | Port draft-safe controls, cancellation, latest-first inspector, skill budget refunds and location-aware cleanup. |
| `b263d07ab`, `b044f28ea` | Ship the OpenCode native Git and Solid TUI entrypoints with committed generated modules. |
| `7adcb7cb2` | Port FastMCP 4.2.1 and MCP SDK 2.3, preserving upstream session history, retrieval schema and queue recovery. Regenerate the lock. |
| `8dc23e31e`, `3148abd9a` | Keep tagged release and stable MCP proxy installation procedures. |

| 0.5.7+ome.2 | Add opt-in memory lifecycle diagnostics and persist recognized native harness attribution. |
| [#8961](https://github.com/volcengine/OpenViking/pull/8961) | Accept bounded native plugin identifiers in session attribution. The deploy audit path also recognizes the CLI User-Agent. |

| 0.5.7+ome.4 | Local-only Orca prompt attribution. Trim bounded Orca context from user capture and recall in Claude Code, Codex, OpenCode and Hermes. Preserve the owner replies carried by item mail. A weekly Orca automation checks new captures for marker drift. |

| 0.5.7+ome.5 | Local-only GitHub skill imports. Fetch selected package files or just their manifests. Record the installed commit and package tree in the source metadata. Skip unchanged source updates after successful indexing. Older records get a checkpoint on their next successful refresh. |

| 0.5.7+ome.6 | Local-only client update. Register OpenCode over Streamable HTTP with the workspace peer. Bridge modern MCP discovery and skill reads in the shared stdio proxy while retaining legacy negotiation for Claude Code and Codex. |

| 0.5.7+ome.7 | Local-only stored skill discovery. Select private and shared packages per peer for native MCP, legacy resources and skill search. |

| 0.5.7+ome.8 | Local-only MCP skill export. Render client-compatible YAML before hashing the visible package. Preserve the stored source, instruction body and assets. |

Release instructions are in [DEPLOYMENT.md](DEPLOYMENT.md).
