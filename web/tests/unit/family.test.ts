// What a rule replaced, and what replaced it.
import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, graphOf, readData } from "../../src/shared/bundle.ts";
import { Families } from "../../src/shared/family.ts";
import { folderReader, made } from "./shared.ts";

const sets: Data[] = [];
before(async () => {
  for (const name of ["small", "doubt", "corpus"] as const) {
    const given = made(name);
    if (given) sets.push(await readData(folderReader(given.bundle), given.python.index_hash));
  }
});

test("whatever replaced a rule and is in force is in its family, from its day", () => {
  let seen = 0;
  for (const data of sets) {
    const families = new Families(data);
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      const { after } = families.of(id);
      for (const on of ["2016-10-01", "2025-11-28", "2026-12-25", "2028-04-01"]) {
        const found = after.filter((r) => (r.day ?? r.observed) <= on).map((r) => r.id);
        for (const s of data.graph.successors(id, on)) {
          assert.ok(found.includes(s), `${id} on ${on}: ${s}`);
          seen++;
        }
      }
    }
  }
  assert.ok(seen > 0);
});

test("the two sides of a link agree", () => {
  for (const data of sets) {
    const families = new Families(data);
    for (const id of data.docs.keys()) {
      for (const r of families.of(id).before) {
        assert.notEqual(r.id, id);
        if (data.graph.statusOn(r.id, "9999-12-31").notes.some((n) => n.kind === "two_dates")) continue;
        assert.ok(families.of(r.id).after.some((x) => x.id === id || x.id === data.graph.twinOf(id)), `${id} and ${r.id}`);
      }
    }
  }
});

test("one notification that RBI writes in several ways is in the family once, and the held page of it before the others", () => {
  const files = structuredClone(sets[0]!.files);
  const e = files.graph.edges.find((x) => x.type === "WITHDRAWN_BY")!;
  const add = (id: string, ref: string, date: string | null, n: number) => {
    files.stubs.push({ ...files.stubs[0]!, id, ref, date });
    files.graph.edges.push({ ...e, id: `${n}`.repeat(16), type: "REPEALS", src: "rbi:md:12957", dst: id, effective: "2025-11-28" });
  };
  add("rbi:wd:a", "Notification DFC.119/DG(SPT)-98", "1998-01-31", 1);
  add("rbi:wd:b", "Notification No. DFC.119/\u00ad\u00adDG(SPT)-98", "1998-01-31", 2);
  add("rbi:wd:c", "Notification No. DFC. 119/DG(SPT)-98", "1998-02-28", 3); // another day: not the same one for sure
  add("rbi:wd:d", "Notification No. DFC. 118/DG(SPT)-98", "1998-01-31", 4);
  add("rbi:wd:e", "Notification No. DFC. 118/DG(SPT)-98", null, 5);
  const of = () => {
    const byId = <T extends { id: string }>(rows: T[]) => new Map(rows.map((r) => [r.id, r]));
    const data = { ...sets[0]!, files, graph: graphOf(files), docs: byId(files.docs), stubs: byId(files.stubs) };
    return new Families(data).of("rbi:md:12957").before.map((r) => r.id).filter((i) => i.startsWith("rbi:wd:") || i === "rbi:nt:1113");
  };
  assert.deepEqual(of(), ["rbi:wd:a", "rbi:wd:c", "rbi:wd:d", "rbi:wd:e"]);
  files.docs.push({ ...files.docs[0]!, id: "rbi:nt:1113", refs: ["Notification No. DFC. 119 /DG(SPT)-98"], issued: "1998-01-31" });
  files.graph.paragraphs["rbi:nt:1113"] = files.graph.paragraphs[files.docs[0]!.id]!;
  files.graph.edges.push({ ...e, id: "9".repeat(16), type: "REPEALS", src: "rbi:md:12957", dst: "rbi:nt:1113", effective: "2025-11-28" });
  assert.deepEqual(of(), ["rbi:nt:1113", "rbi:wd:c", "rbi:wd:d", "rbi:wd:e"]);
});

test("a rule that withdrew others says how many and when, with the numbers that those days have", () => {
  const families = new Families(sets[0]!);
  const own = families.of("rbi:nt:13170");
  assert.deepEqual(own.withdrew, [{ day: "2025-11-28", circulars: 7, rbi_count: 9445 }, { day: "2026-01-01", circulars: 1 }]);
  assert.deepEqual(own.before, [], "they are not called replaced");
  assert.deepEqual(families.of("rbi:md:12957").withdrew, []);
});

test("no two documents withdraw on one day, so its number is that of the one", () => {
  for (const data of sets) {
    const { graph, timeline } = data;
    for (const { day } of timeline.withdrawn) {
      const by = new Set([...graph.edges.values()].filter((e) => e.type === "WITHDRAWN_BY" && e.effective === day).map((e) => e.src));
      assert.equal(by.size, 1, `${day}: ${[...by]}`);
    }
  }
});

test("where RBI gives no day, none is made up", () => {
  for (const data of sets) {
    const families = new Families(data);
    for (const e of data.files.graph.edges) {
      if (e.type !== "SUPERSEDES" || e.effective !== null || !data.docs.has(e.dst)) continue;
      const own = families.of(e.dst).after.find((r) => r.id === data.graph.docOf(e.src));
      if (own) assert.deepEqual([own.day, own.observed], [null, e.observed]);
    }
  }
});

test("a link that nobody has confirmed makes no family", () => {
  const files = structuredClone(sets[0]!.files);
  files.graph.edges.push({
    ...files.graph.edges.find((e) => e.type === "SUPERSEDES")!,
    id: "f".repeat(16), src: "rbi:nt:13778", dst: "rbi:md:12957", effective: "2026-12-10",
    provenance: "inferred", review: "none",
  });
  const families = new Families({ ...sets[0]!, graph: graphOf(files) });
  assert.ok(families.of("rbi:md:12957").after.every((r) => r.id !== "rbi:nt:13778"));
});

test("a document issued after the day of an end prints the text that ended the other, and the link says when it was issued", () => {
  const data = structuredClone(sets[0]!.files);
  const [dst, src] = ["rbi:nt:12848", "rbi:md:12957"];
  const own = data.graph.edges.find((e) => e.dst === dst && e.type === "SUPERSEDES")!;
  own.effective = "2025-11-01";
  const families = new Families({ ...sets[0]!, graph: graphOf(data) });
  assert.deepEqual(families.of(dst).after.map((r) => [r.id, r.day, r.printed]), [[src, "2025-11-01", "2025-11-28"]]);
  assert.equal(families.of(src).before.find((r) => r.id === dst)!.printed, "2025-11-28");
  assert.equal(new Families(sets[0]!).of(dst).after[0]!.printed, null);
});

test("a later edition is named, and is not said to have replaced the earlier one", () => {
  const families = new Families(sets[1]!);
  const own = families.of("rbi:ref:RBI/2010-11/902");
  assert.equal(own.edition, "rbi:ref:RBI/2010-11/904");
  assert.ok(!own.after.some((r) => r.id === own.edition));
  assert.equal(families.of("rbi:ref:RBI/2010-11/904").edition, null);
  for (const data of sets) {
    const all = new Families(data);
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      const open = data.graph.statusOn(id, "2025-11-27").notes.find((n) => n.kind === "edition");
      if (open?.kind === "edition") assert.ok(all.of(id).edition !== null, id);
    }
  }
});

test("a rule that ended another for some firms only is in its family, and the link says for whom", () => {
  const [id, by] = ["rbi:nt:99907", "rbi:md:12939"]; // made up
  const families = new Families(sets[1]!);
  assert.deepEqual(families.of(id).after.map((r) => [r.id, r.day, r.audience]), [[by, "2025-11-28", "nbfc"]]);
  assert.equal(families.of(by).before.find((r) => r.id === id)!.audience, "nbfc");
  assert.ok(families.of("rbi:nt:1173").after.every((r) => r.audience === null));
});
