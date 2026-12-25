import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, readData } from "../../src/shared/bundle.ts";
import { Finder } from "../../src/shared/find.ts";
import { folderReader, made } from "./shared.ts";

let small: Data;
let finder: Finder;
before(async () => {
  const { bundle, python } = made("small")!;
  small = await readData(folderReader(bundle), python.index_hash);
  finder = new Finder(small);
});
const first = (query: string) => finder.find(query).hits[0]?.id;
const ids = (query: string) => finder.find(query).hits.map((h) => h.id);

test("a number, whole, in part, and in other spellings", () => {
  for (const query of [
    "RBI/2026-27/306", "rbi/2026-27/306", "RBI/2026-2027/306", "2026-27/306", "RBI 2026-27 306",
    "dorstrrec258", "dor str rec 258", "DOR.STR.REC.258", "DOR.STR.REC.258/21-04-177/2026-27",
    "DOR.STR.REC.258/21.04.177/2026-27",
  ]) {
    assert.equal(first(query), "rbi:nt:13755", query);
  }
});

test("a number is found while it is typed", () => {
  const whole = "DOR.STR.REC.258/21.04.177";
  for (let n = 3; n <= whole.length; n++) {
    assert.ok(ids(whole.slice(0, n)).includes("rbi:nt:13755"), whole.slice(0, n));
  }
});

test("words of a title, in any order and from their beginnings", () => {
  for (const query of ["securitisation", "transactions securitisation", "Securit trans", "SECURITISATION 2026 amend"]) {
    assert.ok(ids(query).includes("rbi:nt:13755"), query);
  }
  assert.deepEqual(ids("securitisation zebra"), []);
});

test("a rule that is not held, by its number and by its date", () => {
  for (const s of small.stubs.values()) {
    if (s.ref !== null) assert.ok(ids(s.ref).includes(s.id), s.ref);
    if (s.date !== null) assert.ok(finder.find(s.date, 100).hits.some((h) => h.id === s.id), s.date);
  }
  const day = finder.find("28 November 2025", 100).hits;
  assert.ok(day.length >= 4 && day.every((h) => small.docs.get(h.id)?.issued === "2025-11-28" || small.stubs.get(h.id)?.date === "2025-11-28"));
  assert.ok(finder.find("November 2025", 100).hits.length >= day.length);
});

test("nothing typed finds nothing, and neither does nonsense", () => {
  for (const query of ["", "   ", "/", "...", "zzzz", "RBI/1899-00/1"]) assert.equal(finder.find(query).total, 0, query);
});

test("no more than asked for, and how many there are", () => {
  const { hits, total } = finder.find("directions", 2);
  assert.equal(hits.length, 2);
  assert.ok(total > 2);
});

test("every number of every rule finds it first", async (t) => {
  const given = made("corpus");
  if (!given) return t.skip("only where every page is held");
  const data = await readData(folderReader(given.bundle), given.python.index_hash);
  const all = new Finder(data);
  let asked = 0;
  const started = performance.now();
  for (const [ref, found] of Object.entries(data.files.refs)) {
    const hits = all.find(ref, 20).hits.map((h) => h.id);
    for (const id of found) assert.ok(hits.slice(0, found.length + 2).includes(id), `${ref}: ${id}`);
    asked++;
  }
  t.diagnostic(`${asked} numbers, ${((performance.now() - started) / asked).toFixed(2)} ms each`);
  for (const d of data.docs.values()) {
    for (const ref of d.refs) assert.ok(all.find(ref, 20).hits.some((h) => h.id === d.id), ref);
  }
});
