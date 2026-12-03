// GENERATED FROM examples/agent-hook-plugin/lib. DO NOT EDIT.
/**
 * A user prompt: recall for it, and deliver what an earlier event that could
 * not reach the model left waiting (the profile, the session-history note).
 */

import {
  readHookState,
  recallDetailsForPrompt,
  stableHash,
  withAgentHookLock,
  writeHookState,
} from "../agent-hook-runtime.mjs";
import { isCaptureEnabled } from "../capture-utils.mjs";
import { appendNote } from "./notes.mjs";
import { deliverPointer } from "./pointer.mjs";
import { archiveBlock, contextBlock, profileBlock } from "./start.mjs";

const DUPLICATE_PROMPT_MS = 500;

async function fetchRecall(ctx, prompt, startedAt) {
  const { host, payload } = ctx;
  let compressor;
  try {
    compressor = payload.createCompressor?.();
    const recall = await recallDetailsForPrompt(ctx.fetchJSON, ctx.cfg, prompt, ctx.cwd, ctx.log, {
      sessionId: ctx.sessionId,
      runCompressor: compressor?.run ?? await host.compress?.(ctx.cfg, ctx.log, ctx),
      digestCachePath: payload.digestCachePath,
    });
    ctx.outcome.recall = { ...recall, block: undefined, latencyMs: Date.now() - startedAt };
    return recall;
  } catch (error) {
    if (!ctx.signal?.aborted) ctx.logError("recall", error);
    return { block: "", stage: "error" };
  } finally {
    compressor?.close();
  }
}

export async function promptSubmit(ctx) {
  const { host, read } = ctx;
  const prompt = read.prompt || "";
  if (!prompt) return {};
  const context = await withAgentHookLock(host.id, ctx.stateKey, async (stateFile) => {
    ctx.signal?.throwIfAborted();
    const state = await readHookState(host.id, ctx.stateKey);
    const promptHash = stableHash(prompt);
    const now = Date.now();
    const duplicate = read.eventId
      ? state.promptEventId === read.eventId
      : state.promptHash === promptHash && now - Number(state.promptAt || 0) < DUPLICATE_PROMPT_MS;
    if (duplicate) return "";

    const parts = [];
    const firstPrompt = host.facts?.profileAt === "firstPrompt";
    let profileInjected = Boolean(state.profileInjected);
    // A host without a compaction event names its latest compaction here.
    const { compaction } = read;
    let profileStale = Boolean(state.profileStale)
      || (compaction !== undefined && compaction !== state.profileCompaction);
    const cachedRecall = state.promptHash === promptHash ? state.recallBlock : "";
    if (cachedRecall) ctx.payload.publishRecall?.(cachedRecall);
    const recallPromise = ctx.payload.deferredPrompt && !cachedRecall
      ? fetchRecall(ctx, prompt, now).then((recall) => {
        ctx.payload.publishRecall?.(recall.block);
        return recall;
      })
      : null;
    if (profileStale || (firstPrompt && !profileInjected)) {
      const profile = await profileBlock(ctx);
      if (profile) {
        parts.push(profile);
        profileInjected = true;
        profileStale = false;
      }
    }

    if (state.archivePending) {
      const max = Number(ctx.cfg.sessionStartMaxBytes) || 0;
      const archive = await archiveBlock(ctx, Math.floor(max / 2), true).catch(() => "");
      if (archive) parts.push(contextBlock("session-start", archive));
    }

    const delivered = deliverPointer(ctx, state);
    if (ctx.payload.deferredPrompt) {
      ctx.outcome.startContext = [...parts, delivered.pointer].filter(Boolean).join("\n\n");
      ctx.payload.publishStart?.(ctx.outcome.startContext);
    }
    const recallBlock = cachedRecall || (await (recallPromise ?? fetchRecall(ctx, prompt, now))).block || null;
    if (recallBlock) parts.push(recallBlock);
    if (delivered.pointer) parts.push(delivered.pointer);
    ctx.signal?.throwIfAborted();
    if (read.note && isCaptureEnabled(ctx.cfg)) await appendNote(stateFile, read.note, now);

    await writeHookState(host.id, ctx.stateKey, {
      ...delivered.state,
      promptHash,
      promptEventId: read.eventId || "",
      promptAt: now,
      recallBlock,
      profileStale,
      archivePending: undefined,
      ...(compaction !== undefined ? { profileCompaction: compaction } : {}),
      ...(firstPrompt ? { profileInjected } : {}),
    });
    return parts.join("\n\n");
  });
  return context ? { context } : {};
}
