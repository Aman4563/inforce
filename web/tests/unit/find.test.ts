import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, readData } from "../../src/shared/bundle.ts";
import { Finder, SHORT } from "../../src/shared/find.ts";
import { see } from "../../src/shared/look.ts";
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

/** Rules with these titles, the newest first, and circulars known by these numbers. */
function made_up(titles: string[], refs: string[] = []): Finder {
  const { docs, stubs } = small;
  const [doc, stub] = [[...docs.values()][0]!, [...stubs.values()][0]!];
  return new Finder({
    docs: new Map(titles.map((title, i) => [`t${i}`, { ...doc, id: `t${i}`, title, refs: [], issued: `202${9 - i}-01-01` }])),
    stubs: new Map(refs.map((ref) => [ref, { ...stub, id: ref, ref }])),
    files: { refs: {} },
  });
}

test("the short names that people use find the rules that have the long ones", () => {
  const own = made_up([
    "Directions on Know Your Customer, 2025",
    "Directions on a Peer to Peer Lending Platform, 2025",
    "Directions on the Account Aggregator, 2025",
    "Master Directions on Prepaid Payment Instruments (PPIs)",
    "A circular on customer accounts",
    "Master Direction on Regulation of Payment Aggregator (PA)",
  ], ["DPSS.CO.PD.PPI.No.01/02.14.006/2016-17"]);
  for (const [query, found] of [
    ["KYC", ["t0"]], ["kyc 2025", ["t0"]], ["P2P", ["t1"]], ["p2p lending", ["t1"]], ["AA", ["t2"]],
    // before the circular that has it in its number
    ["PPI", ["t3", "DPSS.CO.PD.PPI.No.01/02.14.006/2016-17"]], ["PPIs", ["t3"]], ["kyc zebra", []],
    // "pa" may also be the beginning of a word that is still being typed
    ["PA", ["t5", "t3"]],
  ] as const) {
    assert.deepEqual(own.find(query).hits.map((h) => h.id), found, query);
  }
});

test("the kind of a document that RBI writes before some numbers is not a part of them", () => {
  const own = made_up(["Master Direction on fraud", "Notification of changes"], ["Master Direction AB.PD.002/03.10.119/2016-17", "NOTIFICATION No. AB.159/CGM(CSM)-2002"]);
  const found = (query: string) => own.find(query).hits.map((h) => h.id);
  assert.deepEqual(found("master direction"), ["t0"]);
  assert.deepEqual(found("notification"), ["t1"]);
  for (const query of ["Master Direction AB.PD.002/03.10.119/2016-17", "AB.PD.002", "master direction ab pd 2"]) {
    assert.deepEqual(found(query), ["Master Direction AB.PD.002/03.10.119/2016-17"], query);
  }
  assert.deepEqual(found("Notification No.AB.159/CGM(CSM)- 2002"), ["NOTIFICATION No. AB.159/CGM(CSM)-2002"]);
});

test("of rules found by their titles, those in force come first", () => {
  const own = made_up(["Outsourcing, new", "Outsourcing", "Outsourcing, old"]);
  assert.deepEqual(own.find("outsourcing").hits.map((h) => h.id), ["t0", "t1", "t2"]);
  assert.deepEqual(own.find("outsourcing", 12, (id) => (id === "t2" ? 0 : 1)).hits.map((h) => h.id), ["t2", "t0", "t1"]);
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

test("each short name finds a rule in force first, in all that is held", async (t) => {
  const given = made("corpus");
  if (!given) return t.skip("only where every page is held");
  const data = await readData(folderReader(given.bundle), given.python.index_hash);
  const all = new Finder(data);
  const lit = (id: string) => ["on", "part", "doubt"].includes(see(data.graph, id, "2026-12-25").look);
  for (const name of Object.keys(SHORT)) {
    const [first] = all.find(name, 1, (id) => (lit(id) ? 0 : 1)).hits;
    assert.ok(first?.by === "title" && lit(first.id), `${name}: ${first?.id}`);
    for (const word of SHORT[name]!.split(" ")) assert.match(data.docs.get(first.id)!.title.toLowerCase(), new RegExp(word.replace(/y$/, "(y|ies)?")), name);
    t.diagnostic(`${name}: ${data.docs.get(first.id)!.title}`);
  }
});
