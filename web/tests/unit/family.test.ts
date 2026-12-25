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

test("a rule that withdrew others says how many, and they are not called replaced", () => {
  const data = sets[0]!;
  const own = new Families(data).of("rbi:nt:13170");
  const links = data.files.graph.edges.filter((e) => e.type === "WITHDRAWN_BY" && e.src === "rbi:nt:13170");
  assert.ok(links.length > 0);
  assert.equal(own.withdrew, new Set(links.map((e) => e.dst)).size);
  assert.deepEqual(own.before, []);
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
  const families = new Families({ graph: graphOf(files) });
  assert.ok(families.of("rbi:md:12957").after.every((r) => r.id !== "rbi:nt:13778"));
});
