// What changes on a day, and next.
import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, graphOf, readData } from "../../src/shared/bundle.ts";
import { Changes, isQuiet } from "../../src/shared/changes.ts";
import { addDays, nextJuly } from "../../src/shared/dates.ts";
import { see } from "../../src/shared/look.ts";
import { amendingText } from "../../src/shared/words.ts";
import { folderReader, made } from "./shared.ts";

const sets: { name: string; data: Data; changes: Changes }[] = [];
before(async () => {
  for (const name of ["small", "doubt", "corpus"] as const) {
    const given = made(name);
    if (!given) continue;
    const data = await readData(folderReader(given.bundle), given.python.index_hash);
    sets.push({ name, data, changes: new Changes(data) });
  }
});
const small = () => sets[0]!;

test("the day a paragraph is replaced", () => {
  const day = small().changes.on("2027-04-01");
  assert.deepEqual(day.begin, ["rbi:nt:13755"]);
  assert.deepEqual(day.end, []);
  const changed = day.changed.find((c) => c.doc === "rbi:md:12951")!;
  const by = changed.by.find((a) => a.by === "rbi:nt:13755")!;
  assert.deepEqual(by.named.map((n) => [n.number, n.effect]), [["26", "replaced"], ["27", "replaced"]]);
  assert.equal(by.unplaced, null);
});

test("the day RBI withdrew many at once", () => {
  const { data, changes } = small();
  const day = changes.on("2025-11-28");
  assert.equal(day.withdrawn, data.timeline.withdrawn.find((w) => w.day === "2025-11-28")!.circulars);
  assert.ok(day.withdrawn > 5);
  assert.ok(day.end.includes("rbi:nt:12848"));
  assert.ok(day.begin.includes("rbi:md:12957"));
});

test("a day on which nothing changes is quiet", () => {
  assert.ok(isQuiet(small().changes.on("2027-03-31")));
  assert.ok(!isQuiet(small().changes.on("2027-04-01")));
});

// RBI lists some rules as withdrawn without a day. The files then have the day its site was read.
test("a rule ends on a day only if RBI gives that day", () => {
  let past = 0;
  for (const { data: { graph, docs }, changes } of sets) {
    for (const d of changes.days.map((day) => changes.on(day))) {
      const given = (id: string) => graph.statusOn(id, d.day).by.some((e) => graph.edges.get(e)!.effective === d.day);
      for (const id of [...d.end, ...d.endOthers]) assert.ok(given(id), `${id} on ${d.day}`);
      for (const id of [...d.past, ...d.pastOthers]) {
        assert.ok(!given(id), `${id} on ${d.day}`);
        assert.equal(see(graph, id, addDays(d.day, -1)).status.status, "unknown", id);
        assert.equal(see(graph, id, d.day).look, "off", id);
      }
      assert.ok(d.past.every((id) => docs.has(id)) && d.pastOthers.every((id) => !docs.has(id)));
      past += d.past.length + d.pastOthers.length;
    }
  }
  assert.ok(past >= 5);
});

test("the day on which RBI's site was read is no day of change", () => {
  const { changes } = small();
  const day = changes.on("2026-12-22");
  assert.deepEqual([day.end, day.endOthers, day.past, day.pastOthers.length], [[], [], [], 5]);
  assert.ok(isQuiet(day));
  assert.ok(changes.after("2026-12-21", 1).every((d) => d.day > "2026-12-22"));
});

test("an update by RBI that no amendment explains is a change of its day", () => {
  const { data, changes } = small();
  const updates = [...data.docs.keys()].flatMap((id) => changes.updated(id).map((day) => [id, day]));
  assert.deepEqual(updates.sort(), [
    ["rbi:md:12799", "2026-01-19"], ["rbi:md:12799", "2026-08-07"], ["rbi:md:12799", "2026-09-11"],
    ["rbi:md:12938", "2026-03-10"], ["rbi:md:12951", "2026-07-01"],
    ["rbi:md:12957", "2026-02-13"], ["rbi:md:12957", "2026-04-01"], ["rbi:md:12957", "2026-07-01"], ["rbi:md:12957", "2026-07-15"],
  ]);
  assert.deepEqual(changes.on("2026-07-01").updated, ["rbi:md:12951", "rbi:md:12957"]);
  for (const [id, day] of updates as [string, string][]) {
    assert.ok(changes.on(day).updated.includes(id));
    assert.ok(!isQuiet(changes.on(day)), day);
  }
  assert.equal(changes.after("2026-07-01", 1)[0]!.day, "2026-07-15");
  // of ten rules that RBI updated, six on a day that an amendment names
  const doubt = sets[1]!;
  assert.deepEqual([...doubt.data.docs.keys()].filter((id) => doubt.changes.updated(id).length > 0),
    ["rbi:md:12939", "rbi:md:12961", "rbi:nt:1113", "rbi:nt:421"]);
});

test("an update that is explained by an amendment issued that day is not said to be unknown", () => {
  const files = structuredClone(small().data.files);
  const amended = files.docs.find((d) => d.id === "rbi:md:12951")!;
  amended.version_date = "2026-11-23"; // on which the amendment was issued that applies from April
  amended.updates = ["2026-08-01", "2027-04-01"]; // other days, by RBI's own notes
  const data = { ...small().data, files, graph: graphOf(files), docs: new Map(files.docs.map((d) => [d.id, d])) };
  assert.deepEqual(new Changes(data).updated("rbi:md:12951"), ["2026-08-01"]);
});

test("the next days are in order, after the one asked for, and none is quiet", () => {
  for (const { data, changes } of sets) {
    for (const on of ["1990-01-01", "2025-11-27", "2025-11-28", "2026-12-25", "2027-03-31"]) {
      const next = changes.after(on, 6);
      assert.ok(next.every((d) => d.day > on && !isQuiet(d)));
      assert.deepEqual(next.map((d) => d.day), next.map((d) => d.day).sort());
    }
    assert.equal(changes.after("2099-01-01", 6).length, 0);
    assert.equal(changes.count("1900-01-01"), changes.after("1900-01-01", 1e6).length);
    assert.ok(data.docs.size > 0);
  }
});

test("what amends a rule, day by day, is what those days say", () => {
  for (const { data, changes } of sets) {
    for (const d of changes.after("1900-01-01", 1e6)) {
      for (const c of d.changed) {
        assert.deepEqual(changes.amending(c.doc).find((x) => x.day === d.day)?.by, c.by, `${c.doc} on ${d.day}`);
      }
    }
    assert.ok([...data.docs.keys()].some((id) => changes.amending(id).length > 0));
  }
});

test("a row that ends only a part of a rule is among its amendments, with the part", () => {
  const { data, changes } = sets[1]!;
  const [by, id, day] = ["rbi:nt:13294", "rbi:md:12939", "2026-02-13"];
  const own = changes.amending(id).find((x) => x.day === day)!.by.find((a) => a.by === by)!;
  assert.equal(own.ends, "paragraph 7 and Annex II");
  assert.ok(own.unplaced !== null, "no note on the page names this amendment");
  assert.equal(amendingText(own), "ends paragraph 7 and Annex II");
  const others = [...data.docs.keys()].flatMap((doc) => changes.amending(doc).flatMap((x) => x.by)).filter((a) => a.ends !== undefined);
  assert.equal(others.length, 1);
});

test("an amendment that ends is not called one that begins, and is no news of a rule that ended too", () => {
  let over = 0;
  for (const { data, changes } of sets) {
    for (const d of changes.after("1900-01-01", 1e6)) {
      for (const c of d.changed) {
        for (const a of c.by) {
          if (!a.over) continue;
          over++;
          assert.equal(data.graph.endOf(a.by), d.day, `${a.by} to ${c.doc}`);
          assert.deepEqual([a.named, a.adds, a.unplaced], [[], false, null]);
          assert.notEqual(see(data.graph, c.doc, d.day).look, "off", `${c.doc} on ${d.day}`);
        }
      }
    }
  }
  assert.ok(over > 0);
});

// A rule may not turn on a day that the page passes over in silence.
test("no rule changes its look on a day that is not listed", () => {
  for (const { data, changes } of sets) {
    const listed = new Map(changes.after("1900-01-01", 1e6).map((d) => [d.day, d]));
    const said = new Set<string>();
    for (const e of data.graph.edges.values()) for (const d of [e.effective, e.observed]) if (d) said.add(d);
    for (const d of data.docs.values()) said.add(d.effective ?? d.issued).add(d.question_from ?? d.issued).add(nextJuly(d.issued));
    for (const a of data.files.graph.document_amendments) said.add(a.effective);
    for (const day of said) {
      const eve = addDays(day, -1);
      for (const id of data.docs.keys()) {
        const [was, is] = [see(data.graph, id, eve), see(data.graph, id, day)].map(({ look, status }) => (status.status === "unknown" ? "not known" : look));
        if (was === is) continue; // and an earlier edition is not known either
        if (changes.on(day).past.includes(id)) continue; // the line for the day says so
        const d = listed.get(day);
        assert.ok(d, `${id} goes from ${was} to ${is} on ${day}`);
        const named = [...d.begin, ...d.end, ...d.unsettled, ...d.wider, ...d.changed.map((c) => c.doc)];
        assert.ok(named.includes(id), `${id} goes from ${was} to ${is} on ${day}, and the day does not name it`);
      }
    }
  }
});

test("the day from which it is open if a rule still applied is a day of change", () => {
  const [id, day] = ["rbi:nt:12848", "2025-07-01"];
  assert.ok(isQuiet(small().changes.on(day)), "of a circular known by its number only the page says nothing here");
  const from = (question_from: string) => {
    const files = structuredClone(small().data.files);
    const row = files.docs.find((d) => d.id === id)!;
    delete row.later; // which is another reason for a doubt
    row.question_from = question_from;
    return new Changes({ ...small().data, files, graph: graphOf(files), docs: new Map(files.docs.map((d) => [d.id, d])) });
  };
  const changes = from(day);
  assert.deepEqual(changes.on(day).unsettled, [id]);
  assert.ok(!isQuiet(changes.on(day)));
  assert.equal(changes.after("2025-06-30", 1)[0]!.day, day);
  assert.deepEqual(changes.on("2025-11-28").end, small().changes.on("2025-11-28").end);
  // on the day on which it begins it is only said to begin
  const [begun, first] = [from("2025-05-08"), "2025-05-08"];
  assert.deepEqual([begun.on(first).begin, begun.on(first).unsettled], [[id], []]);
});

test("so is the first July after which a list without a day leaves it open", () => {
  const id = "rbi:nt:12848"; // of 8 May 2025
  const files = structuredClone(small().data.files);
  for (const e of files.graph.edges) if (e.dst === id) Object.assign(e, { effective: null, observed: "2026-12-22" });
  delete files.docs.find((d) => d.id === id)!.later;
  const data = { ...small().data, files, graph: graphOf(files), docs: new Map(files.docs.map((d) => [d.id, d])) };
  assert.deepEqual(["2025-06-30", "2025-07-01"].map((on) => see(data.graph, id, on).look), ["on", "unknown"]);
  assert.deepEqual(new Changes(data).on("2025-07-01").unsettled, [id]);
});

test("so is the day of the next yearly edition, but for a rule of which it was open already", () => {
  const [id, day] = ["rbi:nt:12848", "2025-08-01"];
  const next = (open: boolean) => {
    const files = structuredClone(small().data.files);
    if (open) for (const e of files.graph.edges) if (e.dst === id) Object.assign(e, { effective: null, observed: "2026-12-22" });
    files.graph.edges.push({
      ...files.graph.edges.find((e) => e.type === "SUPERSEDES")!, id: "e".repeat(16), type: "NEW_EDITION_OF", src: "rbi:nt:13778", dst: id, effective: day,
    });
    delete files.docs.find((d) => d.id === id)!.later;
    const data = { ...small().data, files, graph: graphOf(files), docs: new Map(files.docs.map((d) => [d.id, d])) };
    return { looks: ["2025-07-31", day].map((on) => see(data.graph, id, on).look), changes: new Changes(data) };
  };
  assert.deepEqual(next(false).looks, ["on", "edition"]);
  assert.deepEqual(next(false).changes.on(day).unsettled, [id]);
  assert.deepEqual(next(true).looks, ["unknown", "edition"]);
  assert.ok(isQuiet(next(true).changes.on(day)));
});

test("what comes next in all that is held", async (t) => {
  const all = sets.find((s) => s.name === "corpus");
  if (!all) return t.skip("only where every page is held");
  const [first, second] = all.changes.after("2026-12-25", 2);
  assert.deepEqual([first!.day, second!.day], ["2027-01-01", "2027-04-01"]);
  const lines = [first!, second!].map((d) => ({
    day: d.day, begin: d.begin.length,
    changed: d.changed.map((c) => [c.doc, new Set(c.by.flatMap((a) => a.named.map((n) => n.para))).size]),
  }));
  t.diagnostic(JSON.stringify(lines));
  const updated = [...all.data.docs.keys()].filter((id) => all.changes.updated(id).length > 0);
  t.diagnostic(`${updated.length} rules that RBI updated, and nothing here says how: ${updated.join(" ")}`);
});
