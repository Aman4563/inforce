import assert from "node:assert/strict";
import { test } from "node:test";
import {
  addDays, dayNumber, fromDayNumber, longDate, monthsIn, nextJuly, parseDate, shortDate, todayInIndia, yearsAfter,
} from "../../src/shared/dates.ts";

test("a day has one number, in any zone", () => {
  assert.equal(dayNumber("1970-01-01"), 0);
  for (const day of ["1944-04-22", "1999-12-31", "2000-02-29", "2025-11-28", "2028-04-01"]) {
    assert.equal(fromDayNumber(dayNumber(day)), day);
  }
  assert.equal(addDays("2024-02-28", 1), "2024-02-29");
  assert.equal(addDays("2025-02-28", 1), "2025-03-01");
  assert.equal(addDays("2026-01-01", -1), "2025-12-31");
});

test("a day some years on, and the next 1 July", () => {
  assert.deepEqual(["2025-08-29", "2024-02-29"].map((d) => yearsAfter(d, 1)), ["2026-08-29", "2025-03-01"]);
  assert.deepEqual(["2012-01-01", "2012-06-30", "2012-07-01", "2012-12-31"].map(nextJuly),
    ["2012-07-01", "2012-07-01", "2013-07-01", "2013-07-01"]);
});

test("today is the day in India", () => {
  assert.equal(todayInIndia(new Date("2026-12-31T18:29:59Z")), "2026-12-31");
  assert.equal(todayInIndia(new Date("2026-12-31T18:30:00Z")), "2027-01-01");
  assert.equal(todayInIndia(new Date("2026-03-01T00:00:00Z")), "2026-03-01");
});

test("dates in words", () => {
  assert.equal(longDate("2025-11-28"), "28 November 2025");
  assert.equal(longDate("2027-04-01"), "1 April 2027");
  assert.equal(shortDate("2025-11-28"), "28 Nov 2025");
});

test("a date is read in the ways people and RBI write it", () => {
  for (const text of [
    "2025-11-28", "28 November 2025", "28 nov 2025", "28.11.2025", "28/11/2025", "28-11-2025",
    "November 28, 2025", "Nov 28 2025", "28th November, 2025", " 28  November  2025 ",
  ]) {
    assert.equal(parseDate(text), "2025-11-28", text);
  }
  assert.equal(parseDate("July 2015"), "2015-07");
  assert.equal(parseDate("jul 2015"), "2015-07");
  for (const text of ["", "2025", "31 February 2025", "2025-13-01", "88/2020-21", "28 11 2025 9", "gold", "03.10.119"]) {
    assert.equal(parseDate(text), null, text);
  }
});

test("the months from one day to another", () => {
  assert.deepEqual(monthsIn("2025-11-28", "2026-02-01"), ["2025-12-01", "2026-01-01", "2026-02-01"]);
  assert.deepEqual(monthsIn("2025-11-01", "2025-11-30"), ["2025-11-01"]);
});
