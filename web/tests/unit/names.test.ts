import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, readData } from "../../src/shared/bundle.ts";
import { labelOf, nameOf, numberOf, numbersOf, shortName } from "../../src/shared/names.ts";
import { folderReader, made } from "./shared.ts";

let small: Data;
before(async () => {
  const { bundle, python } = made("small")!;
  small = await readData(folderReader(bundle), python.index_hash);
});

test("a title without what every title says", () => {
  const name = (id: string) => nameOf(small, id);
  assert.equal(name("rbi:md:12951"), "Securitisation Transactions Directions, 2025");
  assert.equal(name("rbi:md:12957"), "Credit Facilities Directions, 2025");
  assert.equal(name("rbi:md:12938"), "Standalone Primary Dealers Directions, 2025");
  assert.equal(name("rbi:nt:13755"), "Securitisation Transactions Amendment Directions, 2026");
  assert.equal(name("rbi:nt:12848"), "Digital Lending Directions, 2025");
});

test("a title that is written otherwise stays as it is", () => {
  assert.equal(shortName("Raising Money - Clarification"), "Raising Money - Clarification");
  assert.equal(shortName("Master Direction - X (Updated as on March 07, 2024)"), "Master Direction - X");
  assert.equal(shortName("Reserve Bank of India (X) Repeal Directions, 2026"), "X Repeal Directions, 2026");
});

test("a rule that is not held goes by its number, or by its date", () => {
  const stub = [...small.stubs.values()].find((s) => s.ref !== null)!;
  assert.equal(numberOf(small, stub.id), stub.ref);
  assert.equal(nameOf(small, stub.id), stub.ref);
  const row = { ...stub, id: "rbi:nt:99999", ref: null, date: "2010-07-03" };
  const data = { ...small, stubs: new Map([[row.id, row]]) };
  assert.equal(nameOf(data, row.id), "A circular of 3 July 2010 (number not known)");
  const bare = { ...data, stubs: new Map([[row.id, { ...row, date: null }]]) };
  assert.equal(nameOf(bare, row.id), "A circular (number and date not known)");
});

test("a rule whose own row has no number goes by the one that other documents give it", () => {
  const stub = [...small.stubs.values()].find((s) => s.ref !== null)!;
  const row = { ...stub, id: "rbi:nt:99999", ref: null, date: "2010-07-03" };
  const refs = { "DPSS.CO.PD.NO.560/02.14.006/2012-13": [row.id], "RBI/2012-13/199": ["rbi:md:12957", row.id] };
  const data = { ...small, stubs: new Map([[row.id, row]]), files: { ...small.files, refs } };
  assert.equal(nameOf(data, row.id), "DPSS.CO.PD.NO.560/02.14.006/2012-13");
  assert.equal(numberOf(data, row.id), "DPSS.CO.PD.NO.560/02.14.006/2012-13");
  assert.equal(labelOf(data, row.id), "DPSS.CO.PD.NO.560/02.14.006/2012-13");
  assert.deepEqual(numbersOf(data, row.id), { own: [], given: ["DPSS.CO.PD.NO.560/02.14.006/2012-13", "RBI/2012-13/199"] });
});

test("the numbers that others give a rule stand beside its own, but no other spelling or end of one", () => {
  const stub = [...small.stubs.values()].find((s) => s.ref !== null)!;
  const row = { ...stub, id: "rbi:nt:99999", ref: "DNBS.PD/CC.No.93/03.05.002/2006-07" };
  const refs = Object.fromEntries([
    "DNBS (PD) CC NO. 093/03.05.002/2006-2007", "CC.NO.93/03.05.002/2006-07", "REF:DNBS.PD/CC.NO.93/03.05.002/2006-07", "RBI/2006-07/111",
  ].map((ref) => [ref, [row.id]]));
  const data = { ...small, stubs: new Map([[row.id, row]]), files: { ...small.files, refs } };
  assert.deepEqual(numbersOf(data, row.id), { own: [row.ref], given: ["RBI/2006-07/111"] });
  assert.equal(nameOf(data, row.id), row.ref);
});

test("a list of RBI's is called what it is", () => {
  for (const list of ["wd_dor", "wd_dos", "wd_rra"]) {
    assert.match(labelOf(small, `rbi:list:${list}`), /^RBI's list of circulars withdrawn/);
  }
});

test("every rule has a name", async (t) => {
  const given = made("corpus");
  if (!given) return t.skip("only where every page is held");
  const data = await readData(folderReader(given.bundle), given.python.index_hash);
  for (const [id, doc] of data.docs) {
    const name = nameOf(data, id);
    assert.ok(name.length >= 8 && !/updated as on|^Reserve Bank of India \(/i.test(name), name);
    assert.ok(numberOf(data, id) !== null, doc.title);
  }
  for (const id of data.stubs.keys()) assert.ok(nameOf(data, id).length >= 5, id);
  // no number that the search finds is missing where the name says that none is known
  const numbered = new Set(Object.values(data.files.refs).flat());
  const without = [...data.stubs.keys()].filter((id) => nameOf(data, id).includes("not known"));
  assert.deepEqual(without.filter((id) => numbered.has(id)), []);
  assert.equal(without.length, 33);
});
