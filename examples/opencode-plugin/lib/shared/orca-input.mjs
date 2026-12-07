// GENERATED FROM examples/agent-hook-plugin/lib. DO NOT EDIT.
import { readFileSync, readdirSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

const frames = JSON.parse(readFileSync(new URL("./orca-frames.json", import.meta.url), "utf8"));
const full = (pattern) => new RegExp(`^(?:${pattern})$`);
const match = Object.fromEntries([
  "rulesName", "needsYouFooter", "mailHeader", "mailFooter", "ownerItemSubject",
  "ownerItemAnswer", "automationHeader", "automationLine", "automationEarlier",
].map((key) => [key, full(frames[key])]));
const fencedHeaders = frames.fenced.map(full);
const singleLines = frames.singleLine.map(full);
const markers = new RegExp(frames.markers, "m");

// Current Orca fences use a width longer than any run of > in the content.
// Stop at a conflicting delimiter or a second opener of the same width.
function fenceEnd(lines, start) {
  const opening = lines[start];
  if (!/^<{3,}$/.test(opening ?? "")) return -1;
  const closing = ">".repeat(opening.length);
  for (let i = start + 1; i < lines.length; i++) {
    if (lines[i] === closing) return i + 1;
    if (lines[i].includes(closing) || lines[i] === opening) break;
  }
  return -1;
}

function fileSoulSnapshots() {
  try {
    const root = join(homedir(), ".orca", "bots");
    return readdirSync(root, { withFileTypes: true }).flatMap((entry) => {
      if (!entry.isDirectory()) return [];
      try {
        const soul = readFileSync(join(root, entry.name, "SOUL.md"), "utf8").trim();
        return soul ? [soul] : [];
      } catch {
        return [];
      }
    });
  } catch {
    return [];
  }
}

function soulEnd(lines, start, snapshots) {
  if (lines[start + 1] !== "") return -1;
  for (const snapshot of snapshots()) {
    const body = snapshot.split(/\r?\n/);
    const end = start + 2 + body.length;
    if ((end === lines.length || lines[end] === "") &&
        body.every((line, index) => line === lines[start + 2 + index])) return end;
  }
  return -1;
}

function ruleEnd(lines, start) {
  if (lines[start + 1] !== "" || !match.rulesName.test(lines[start + 2] ?? "")
      || lines[start + 3] !== "" || lines[start + 4] !== "## Tools") return -1;
  let seenRules = false;
  for (let i = start + 5; i < lines.length; i++) {
    const line = lines[i];
    if (line === frames.rulesFooter && seenRules) return i + 1;
    if (line === "## Rules") seenRules = true;
    else if (line.startsWith("[") || line.startsWith("──── From:") || line.startsWith("## ")) break;
  }
  return -1;
}

function itemMail(lines, start, separator, answers) {
  const payloadLine = lines[separator - 1];
  if (!payloadLine?.startsWith("[Payload: ") || !payloadLine.endsWith("]")) return false;
  let items;
  try {
    items = JSON.parse(payloadLine.slice(10, -1)).botItems;
  } catch {
    return false;
  }
  if (!Array.isArray(items) || items.length === 0) return false;
  const subject = lines[start + 1];
  if (!subject.startsWith("Subject: Your owner ") || subject.startsWith("Subject: Your owner's teammate ")) return true;
  if (!match.ownerItemSubject.test(subject) || !/^Your owner changed .+:$/.test(lines[start + 2])) return false;
  const comments = new Set(items.filter((item) => item?.kind === "commented").map((item) => item.eventId));
  for (let i = start + 3; i < separator - 1; i++) {
    if (!/^<{3,}$/.test(lines[i])) continue;
    const end = fenceEnd(lines, i);
    if (end < 0 || end >= separator) return false;
    const event = match.ownerItemAnswer.exec(lines[i - 1])?.[1];
    if (!event || !comments.has(event)) return false;
    answers.push(...lines.slice(i + 1, end - 1), "");
    i = end - 1;
  }
  return true;
}

function mailBlock(lines, start) {
  if (!(lines[start + 1] ?? "").startsWith("Subject: ")) return null;
  let separator = start + 2;
  for (; separator < lines.length; separator++) {
    if (lines[separator] === frames.mailSeparator) break;
    if (match.mailHeader.test(lines[separator])) return null;
    if (/^<{3,}$/.test(lines[separator])) {
      const end = fenceEnd(lines, separator);
      if (end < 0) return null;
      separator = end - 1;
    }
  }
  if (separator === lines.length) return null;
  const answers = [];
  let end = separator + 1;
  const item = lines[start] === frames.itemHeader;
  if (item && !itemMail(lines, start, separator, answers)) return null;
  const footer = lines[end] === "" ? end + 1 : end;
  if (match.mailFooter.test(lines[footer] ?? "")) end = footer + 1;
  else if (!item) return null;
  return { end, answers };
}

function automationEnd(lines, start) {
  let i = start + 1;
  if (match.automationEarlier.test(lines[i] ?? "")) i++;
  for (; i < lines.length; i++) {
    const line = lines[i];
    if (!match.automationLine.test(line)) break;
    if (line.endsWith("]") && !match.automationLine.test(lines[i + 1] ?? "")) return i + 1;
  }
  return -1;
}

function blockAt(lines, i, snapshots) {
  const line = lines[i];
  if (match.mailHeader.test(line)) return mailBlock(lines, i);
  let end = -1;
  if (singleLines.some((pattern) => pattern.test(line))) end = i + 1;
  else if (line === frames.rulesHeader) end = ruleEnd(lines, i);
  else if (line === frames.soulRefresh) end = soulEnd(lines, i, snapshots);
  else if (line === frames.memoryRefresh && lines[i + 1] === "" && lines[i + 2] === frames.memoryHeader) {
    end = fenceEnd(lines, i + 3);
  } else if (line === frames.memoryDiff) {
    let next = i + 1;
    if (lines[next] === "Added:") next = fenceEnd(lines, next + 1);
    if (next >= 0 && lines[next] === "Removed:") next = fenceEnd(lines, next + 1);
    if (next > i + 1) end = next;
  } else if (line === frames.needsYouHeader) {
    const fence = fenceEnd(lines, i + 1);
    if (fence >= 0 && match.needsYouFooter.test(lines[fence] ?? "")) end = fence + 1;
  } else if (fencedHeaders.some((pattern) => pattern.test(line))) end = fenceEnd(lines, i + 1);
  else if (match.automationHeader.test(line)) end = automationEnd(lines, i);
  return end < 0 ? null : { end, answers: [] };
}

/** Remove fully framed Orca context and recover the owner's item replies. */
export function stripOrcaInput(text, { snapshots = fileSoulSnapshots } = {}) {
  if (!markers.test(text)) return text;
  const chunks = text.match(/[^\n]*\n|[^\n]+$/g) ?? [];
  const lines = chunks.map((chunk) => chunk.replace(/\r?\n$/, ""));
  const output = [];
  let changed = false;
  let code;
  for (let i = 0; i < lines.length;) {
    const delimiter = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(lines[i]);
    if (delimiter) {
      const [, marker, tail] = delimiter;
      if (!code) code = marker;
      else if (marker[0] === code[0] && marker.length >= code.length && !tail.trim()) code = undefined;
      output.push(chunks[i++]);
      continue;
    }
    const block = code ? null : blockAt(lines, i, snapshots);
    if (!block) {
      output.push(chunks[i++]);
      continue;
    }
    changed = true;
    if (block.answers.length) output.push(block.answers.join("\n"));
    i = block.end;
  }
  return changed ? output.join("").replace(/^(?:\r?\n)+|(?:\r?\n)+$/g, "") : text;
}
