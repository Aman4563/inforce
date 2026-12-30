import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { before, test } from "node:test";
import { type Data, readData } from "../../src/shared/bundle.ts";
import { Finder, SHORT, form } from "../../src/shared/find.ts";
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

/** Rules with these titles, the newest first, circulars known by these numbers, and search words for the rules. */
function made_up(titles: string[], refs: string[] = [], words: (string[] | undefined)[] = []): Finder {
  const { docs, stubs } = small;
  const { search_words: _, ...doc } = [...docs.values()][0]!;
  const stub = [...stubs.values()][0]!;
  return new Finder({
    docs: new Map(titles.map((title, i) => {
      const own = words[i] === undefined ? {} : { search_words: words[i] };
      return [`t${i}`, { ...doc, id: `t${i}`, title, refs: [], issued: `202${9 - i}-01-01`, ...own }];
    })),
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

/** What `query` finds by subject: the rule, and the words that fit. */
const subjects = (own: Finder, query: string) =>
  own.find(query, 100).hits.filter((h) => h.by === "subject").map((h) => [h.id, ...h.words]);

test("a rule is found by its subject, in the forms and the order that people type", () => {
  const own = made_up(["Credit Facilities", "Transfer of Risk", "Harbours"], [], [
    ["gold loan", "loans to directors", "key facts statement"], ["co-lending", "default loss guarantee"]]);
  for (const query of ["gold loan", "Gold Loans", "loan gold", "gold lo", "gold", "loans against gold", "a loan on gold"]) {
    assert.deepEqual(subjects(own, query), [["t0", "gold loan"]], query);
  }
  for (const query of ["loans to directors", "director loan", "loan to a director"]) {
    assert.deepEqual(subjects(own, query), [["t0", "loans to directors"]], query);
  }
  for (const query of ["co-lending", "co lending", "colending", "Co-Lend"]) assert.deepEqual(subjects(own, query), [["t1", "co-lending"]], query);
  for (const query of ["harbours gold", "gold zebra", "zebra", "to", "the of"]) assert.deepEqual(subjects(own, query), [], query);
  assert.deepEqual(own.find("co-lending").hits.map((h) => [h.id, h.by, h.number]), [["t1", "subject", null]]);
});

test("rules found by their subject come after those found by number and by title", () => {
  const own = made_up(["Old rules on boats", "Gold loans", "Gold"], ["GOLD/2019-20/7"], [["gold coins"], undefined, ["gold loans"]]);
  const { hits, total, by_subject } = own.find("gold");
  assert.deepEqual(hits.map((h) => [h.id, h.by]), [["GOLD/2019-20/7", "number"], ["t1", "title"], ["t2", "title"], ["t0", "subject"]]);
  assert.deepEqual([total, by_subject], [4, 1]);
  assert.deepEqual(hits.map((h) => h.words), [[], [], [], ["gold coins"]]);
});

test("words may come from several entries and the title, but one entry that has them all comes first", () => {
  const own = made_up(["Harbour fees", "Boats", "Engines (Non-Banking Financial Companies)"], [], [
    ["bad loan", "asset classification"], ["bad loan classification"], ["bad loan"]]);
  assert.deepEqual(subjects(own, "bad loan classification"), [["t1", "bad loan classification"], ["t0", "bad loan", "asset classification"]]);
  assert.deepEqual(subjects(own, "harbour bad loan"), [["t0", "bad loan"]]);
  assert.deepEqual(subjects(own, "nbfc bad loan"), [["t2", "bad loan"]]);
  assert.deepEqual(subjects(own, "loan zebra"), []);
});

test("by subject, a rule in force comes first, and one that changes another after it", () => {
  const own = made_up(["Boats (Amendment) Directions", "Boats Directions", "Older rules"], [], [["engine"], ["engine"], ["engine"]]);
  assert.deepEqual(subjects(own, "engine").map(([id]) => id), ["t1", "t2", "t0"]);
  assert.deepEqual(own.find("engine", 12, (id) => (id === "t2" ? 0 : 1)).hits.map((h) => h.id), ["t2", "t1", "t0"]);
});

test("by subject, an entry that is what was typed comes first, then those that have it in a row, then others", () => {
  const own = made_up(["Boats", "Harbours", "Engines", "Engines (Amendment)", "Cloud rules", "Rivers"], [], [
    ["loan against gold"], ["gold loan limits"], ["gold loans"], ["gold loan"], ["old gold loan"], ["gold", "loan"]]);
  // to the letter, then in another form, also if a rule that changes another one has it
  assert.deepEqual(subjects(own, "gold loan").map(([id]) => id), ["t3", "t2", "t1", "t4", "t0", "t5"]);
  assert.deepEqual(subjects(own, "gold loans").map(([id]) => id), ["t2", "t3", "t1", "t4", "t0", "t5"]);
  assert.deepEqual(subjects(own, "gold loan")[2], ["t1", "gold loan limits"]);
  // that goes before whether a rule is in force
  assert.deepEqual(own.find("gold loan", 12, (id) => (id === "t0" ? 0 : 1)).hits.map((h) => h.id), ["t3", "t2", "t1", "t4", "t0", "t5"]);
  // of several entries of one rule the nearest one is shown
  const two = made_up(["Boats"], [], [["loan against gold", "gold loan limits", "gold loan"]]);
  assert.deepEqual(subjects(two, "gold loan"), [["t0", "gold loan"]]);
  assert.deepEqual(subjects(two, "gold loan lim"), [["t0", "gold loan limits"]]);
  // small words don't count
  assert.deepEqual(subjects(made_up(["Boats", "Harbours"], [], [["transfer of risk limits"], ["transfer of risk"]]), "the transfer of risk").map(([id]) => id), ["t1", "t0"]);
});

test("if nothing has all that was typed, a subject that stands in it whole finds its rule", () => {
  const own = made_up(["Boats", "Harbours", "Engines (Amendment)", "Engines"], [], [
    ["escrow account", "core portion"], ["gold loan", "escrow accounts"], ["account"], ["account", "escrow"]]);
  const found = own.find("the escrow account of a merchant");
  // those that have more of it come first
  assert.deepEqual(found.hits.map((h) => [h.id, h.by, ...h.words]), [
    ["t0", "subject", "escrow account"], ["t1", "subject", "escrow accounts"], ["t3", "subject", "account", "escrow"], ["t2", "subject", "account"]]);
  assert.deepEqual([found.total, found.by_subject, found.part], [4, 4, true]);
  assert.deepEqual(subjects(own, "escrow merchants"), [["t3", "escrow"]]);
  // not if something has all of it, and not for a part of a subject
  assert.deepEqual([own.find("escrow account").part, own.find("boats").part, own.find("gold merchants").total], [false, false, 0]);
  assert.equal(own.find("28 November 2031").total, 0);
});

test("one or two letters before another word are a whole word", () => {
  const own = made_up(["Companies on a Lending Platform", "Lending by Co-operative Banks", "Transfer of Risk", "Committees"], [], [
    undefined, undefined, ["co-lending"], ["lending committee"]]);
  const found = (query: string) => own.find(query).hits.map((h) => [h.id, h.by]);
  for (const query of ["co-lending", "co lend"]) assert.deepEqual(found(query), [["t1", "title"], ["t2", "subject"]], query);
  // the last word may still be on its way
  assert.deepEqual(found("lending co"), [["t0", "title"], ["t1", "title"], ["t3", "subject"], ["t2", "subject"]]);
  assert.deepEqual(found("com lending"), [["t0", "title"], ["t3", "subject"]]);
});

test("the forms of a word are one, and two words are not", () => {
  for (const same of ["loan loans", "lend lending lenders", "auditor audit audits auditing", "fee fees", "charge charges charged", "policy policies",
    "security securities", "facility facilities", "process processes", "loss losses", "management manager manage", "settlement settle", "authorisation authorized", "tokenisation tokens", "atm atms"]) {
    assert.equal(new Set(same.split(" ").map(form)).size, 1, same);
  }
  for (const [a, b] of [["gold", "goods"], ["loan", "loss"], ["penal", "penalty"], ["fee", "feed"], ["rate", "ratio"],
    ["securitisation", "security"], ["securitised", "securities"]] as const) {
    assert.notEqual(form(a), form(b));
  }
});

test("a word is found in both of its spellings, with an s and with a z, also while it is typed", () => {
  const own = made_up(["Securitisation of Tokens", "Size of Boats", "Cloud rules"], [], [undefined, ["organization of boats"], ["cloud security"]]);
  const found = (query: string) => own.find(query).hits.map((h) => h.id);
  for (const query of ["securitisation", "securitization", "Securitiz", "securitis"]) assert.deepEqual(found(query), ["t0"], query);
  for (const query of ["organisation", "organization", "organiz", "size", "siz"]) assert.deepEqual(found(query), ["t1"], query);
});

test("the search words in the files find their rule", () => {
  assert.deepEqual(subjects(finder, "gold lending"), [["rbi:md:12957", "lending against gold"]]);
  assert.equal(finder.find("digital lending").hits.find((h) => h.id === "rbi:md:12957")!.by, "subject");
  assert.equal(finder.find("credit facilities").hits.find((h) => h.id === "rbi:md:12957")!.by, "title");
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

/** For how many of `asked` a right rule is among the first five, on the day on which the searches were written down. */
function firstFive(all: Finder, data: Data, asked: { asked: string; right: string[] }[]): number {
  const lit = (id: string) => ["on", "part", "doubt"].includes(see(data.graph, id, "2026-12-25").look);
  return asked.filter((s) => all.find(s.asked, 5, (id) => (lit(id) ? 0 : 1)).hits.some((h) => s.right.includes(h.id))).length;
}

test("of 30 searches by subject that were written down before, 3 find a right rule without the search words and 28 with them", async (t) => {
  const given = made("corpus");
  if (!given) return t.skip("only where every page is held");
  const data = await readData(folderReader(given.bundle), given.python.index_hash);
  const { from_rbi, from_the_field } = JSON.parse(readFileSync(new URL("../../../eval/searches.json", import.meta.url), "utf8"));
  const without = new Map([...data.docs].map(([id, { search_words: _, ...d }]) => [id, d]));
  assert.ok([...data.docs.values()].some((d) => d.search_words));
  for (const [asked, before, after] of [[from_rbi, 3, 14], [from_the_field, 0, 14]] as const) {
    assert.equal(asked.length, 15);
    assert.deepEqual([firstFive(new Finder({ ...data, docs: without }), data, asked), firstFive(new Finder(data), data, asked)], [before, after]);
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
