import assert from "node:assert/strict";
import { test } from "node:test";
import { canonicalRef, findRefs } from "../../src/shared/refs.ts";
import { readShared } from "./shared.ts";

const cases = readShared("refs_cases");

test("canonical spellings", () => {
  for (const c of cases.canonical) assert.equal(canonicalRef(c.input), c.canonical, c.input);
});

test("spellings of one number are equal, and of two are not", () => {
  for (const group of cases.equal) assert.equal(new Set(group.map(canonicalRef)).size, 1, String(group));
  for (const group of cases.differ) {
    assert.equal(new Set(group.map(canonicalRef)).size, group.length, String(group));
  }
});

test("every number in a text, as written and in order", () => {
  for (const c of cases.find_refs) assert.deepEqual(findRefs(c.text), c.refs, c.text);
});

test("the shared cases are all there", () => {
  assert.deepEqual(
    [cases.canonical, cases.equal, cases.differ, cases.find_refs].map((x) => x.length > 2),
    [true, true, true, true],
  );
});
