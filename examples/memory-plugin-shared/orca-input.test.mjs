import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { recallQuery } from "../agent-hook-plugin/lib/agent-hook-runtime.mjs";
import { buildCaptureMessage } from "../agent-hook-plugin/lib/capture-utils.mjs";
import { stripOrcaInput } from "../agent-hook-plugin/lib/orca-input.mjs";

const fixtures = JSON.parse(readFileSync(new URL(
  "../hermes-plugin/tests/fixtures/orca-input.json", import.meta.url,
), "utf8"));

for (const { name, role, input, expected, soul } of fixtures) {
  test(name, () => {
    if (role === "user") assert.equal(stripOrcaInput(input, { snapshots: () => soul ? [soul] : [] }), expected);
    if (soul) return;
    const cfg = { orcaInputFilter: true, minQueryLength: 1 };
    const captureRole = role === "tool" ? "tool_result" : role;
    const payload = role === "tool"
      ? { type: "tool_result", tool_use_id: "test", output: input }
      : { role, content: input };
    const result = buildCaptureMessage(payload, captureRole, cfg);
    if (role === "tool") {
      assert.equal(result.parts[0].tool_output, expected);
    } else {
      assert.equal(result?.parts[0].text ?? "", expected.replace(/\r\n/g, "\n").replace(/\n{3,}/g, "\n\n"));
    }
    if (role === "user") assert.equal(recallQuery(cfg, input), expected.trim());
  });
}
