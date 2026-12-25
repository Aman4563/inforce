import assert from "node:assert/strict";
import { test } from "node:test";
import { normalize } from "../../src/shared/text.ts";
import { readShared } from "./shared.ts";

for (const c of readShared("normalize_cases")) {
  test(`normalize: ${c.note}`, () => assert.equal(normalize(c.input), c.expected));
}
