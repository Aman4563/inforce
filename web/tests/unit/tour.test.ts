import assert from "node:assert/strict";
import { test } from "node:test";
import { type Stop, placeAt } from "../../src/app/tour.ts";

const WAY: Stop[] = [[0, 10], [100, 10], [300, 50], [400, 50], [800, 90]];

test("it is at each stop when it should be, waits there, and never turns back", () => {
  for (const [when, place] of WAY) assert.equal(placeAt(WAY, when), place);
  assert.equal(placeAt(WAY, 50), 10);
  assert.equal(placeAt(WAY, 200), 30);
  assert.equal(placeAt(WAY, 350), 50);
  assert.equal(placeAt(WAY, 9000), 90);
  let before = 0;
  for (let t = 0; t < 900; t += 7) {
    assert.ok(placeAt(WAY, t) >= before);
    before = placeAt(WAY, t);
  }
});
