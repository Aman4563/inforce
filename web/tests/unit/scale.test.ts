import assert from "node:assert/strict";
import { test } from "node:test";
import { TimeScale, stepsAt } from "../../src/app/scale.ts";
import { addDays, dayNumber } from "../../src/shared/dates.ts";

const scale = new TimeScale({ first: "1944-04-22", split: "2025-01-01", last: "2028-07-01" }, 1000, 0.4);

test("the ends and the place where the scale changes", () => {
  assert.equal(scale.x("1944-04-22"), 0);
  assert.equal(scale.x("2025-01-01"), 400);
  assert.equal(scale.x("2028-07-01"), 1000);
});

test("later is never further left, and what is outside stays at the edge", () => {
  let before = -1;
  for (let day = "1944-01-01"; day < "2029-01-01"; day = addDays(day, 17)) {
    const x = scale.x(day);
    assert.ok(x >= before && x >= 0 && x <= 1000, day);
    before = x;
  }
});

test("a place gives a day back: the same one where a day is wider than a pixel is not, the nearest", () => {
  for (let day = "2025-01-01"; day <= "2028-07-01"; day = addDays(day, 1)) {
    assert.equal(scale.day(scale.x(day)), day);
  }
  const far = Math.abs(dayNumber(scale.day(scale.x("1980-06-15"))) - dayNumber("1980-06-15"));
  assert.ok(far <= 1);
  assert.equal(scale.day(-50), "1944-04-22");
  assert.equal(scale.day(5000), "2028-07-01");
});

test("the value on a day is that of the last day listed before it", () => {
  const days = ["2000-01-01", "2010-01-01", "2020-01-01"];
  assert.equal(stepsAt(days, "1999-12-31"), -1);
  assert.equal(stepsAt(days, "2000-01-01"), 0);
  assert.equal(stepsAt(days, "2009-12-31"), 0);
  assert.equal(stepsAt(days, "2010-01-01"), 1);
  assert.equal(stepsAt(days, "2099-01-01"), 2);
});
