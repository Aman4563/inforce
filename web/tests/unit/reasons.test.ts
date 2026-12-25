// The sentences for a rule that nothing plainly ends, though RBI ended or renewed the text it holds.
import assert from "node:assert/strict";
import { test } from "node:test";
import { type Question, lateEndLine, questionLines } from "../../src/shared/reasons.ts";
import type { Edge } from "../../src/shared/status.ts";
import { plain } from "../../src/shared/words.ts";

const edge = (type: Edge["type"], matched_by: string | null, src = "a"): Edge => ({
  id: src, type, src, dst: "x", effective: "2031-04-01", observed: "2032-01-01", audience: null,
  provenance: "explicit", review: "none", deemed_until: null, evidence: { matched_by },
});
const EDGES = [edge("MAY_REPEAL", "one of several"), edge("MAY_REPEAL", null, "b"), edge("NEW_EDITION_OF", "title", "c")];
const NAMES: Record<string, string> = { a: "RBI/2031-32/7", b: "RBI/2031-32/8", c: "RBI/2031-32/9" };
const lines = (kind: Question, edges: Edge[], by?: string) =>
  questionLines(kind, edges, (id) => ({ id, text: NAMES[id]! }), by).map(plain);

test("a text that this document holds has ended, and nothing says what that means for this document", () => {
  assert.deepEqual(lines("several", EDGES), [
    "On 1 April 2031 RBI ended a text that is printed here too, as RBI/2031-32/7 shows. It doesn't say what that " +
      "means for this document, so whether this one still held after that is not known.",
  ]);
  assert.deepEqual(questionLines("several", EDGES, (id) => ({ id, text: "x" }))[0]![1], { id: "a", text: "x" });
});

test("a later edition is out, and RBI doesn't say what that means for this one", () => {
  assert.deepEqual(lines("edition", EDGES, "c"), [
    "A later edition exists: RBI/2031-32/9. RBI doesn't say when this one stopped applying.",
  ]);
  assert.deepEqual(questionLines("edition", EDGES, (id) => ({ id, text: "x" }), "c")[0]![1], { id: "c", text: "x" });
});

test("RBI withdrew it only with thousands of others, and says why that leaves a question", () => {
  const rest = "with thousands of others, and says that some of them had become obsolete before. So it may not have " +
    "applied any more on this date.";
  assert.equal(plain(lateEndLine("2031-04-01", { id: "a", text: "RBI/2031-32/7" })),
    `RBI withdrew it only on 1 April 2031, by RBI/2031-32/7 ${rest}`);
  assert.deepEqual(lateEndLine("2031-04-01", { id: "a", text: "x" })[1], { id: "a", text: "x" });
  assert.equal(plain(lateEndLine("2031-04-01")), `RBI withdrew it only on 1 April 2031, ${rest}`);
});

test("without a link the sentence stands by itself", () => {
  assert.deepEqual(lines("several", []), [
    "A later document ended a text that is printed here too. It doesn't say what that means for this document, so " +
      "whether this one still held after that is not known.",
  ]);
  assert.deepEqual(lines("edition", []), ["A later edition exists. RBI doesn't say when this one stopped applying."]);
});
