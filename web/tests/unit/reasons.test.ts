// The sentences for a rule that nothing plainly ends, though a text it holds has ended.
import assert from "node:assert/strict";
import { test } from "node:test";
import { questionLines } from "../../src/shared/reasons.ts";
import type { Edge } from "../../src/shared/status.ts";
import { plain } from "../../src/shared/words.ts";

const edge = (type: Edge["type"], matched_by: string | null): Edge => ({
  id: "1", type, src: "a", dst: "b", effective: "2031-04-01", observed: "2032-01-01", audience: null,
  provenance: "explicit", review: "none", deemed_until: null, evidence: { matched_by },
});
const source = (id: string) => ({ id, text: "RBI/2031-32/7" });

test("a text that this document holds has ended, and not this document by name", () => {
  const [line, ...more] = questionLines("several", [edge("MAY_REPEAL", "one of several"), edge("MAY_REPEAL", null)], source);
  assert.equal(
    plain(line!),
    "RBI/2031-32/7 ended a text on 1 April 2031 that is printed here too. It doesn't name this document, so " +
      "whether this one still held after that is not known.",
  );
  assert.deepEqual(line![0], { id: "a", text: "RBI/2031-32/7" });
  assert.equal(more.length, 0);
});

test("without a link the sentence stands by itself", () => {
  assert.equal(
    plain(questionLines("several", [], source)[0]!),
    "A later document ended a text that is printed here too. It doesn't name this document, so whether this one " +
      "still held after that is not known.",
  );
});
