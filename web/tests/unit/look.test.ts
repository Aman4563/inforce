// How a rule may look. The one that matters: nothing in doubt looks like a rule in force.
import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, graphOf, readData } from "../../src/shared/bundle.ts";
import { addDays } from "../../src/shared/dates.ts";
import { type Seen, see } from "../../src/shared/look.ts";
import { type Graph, edgeDate } from "../../src/shared/status.ts";
import { folderReader, made } from "./shared.ts";

const sets: { name: string; data: Data; days: string[] }[] = [];
before(async () => {
  for (const name of ["small", "doubt", "corpus"] as const) {
    const given = made(name);
    if (!given) continue;
    const data = await readData(folderReader(given.bundle), given.python.index_hash);
    sets.push({ name, data, days: [...new Set(given.python.groups[0]!.days)].sort() });
  }
});
const small = () => sets[0]!.data;
const paragraphChanges = (graph: Graph, doc: string) =>
  [...graph.changes].filter(([para]) => para.startsWith(`${doc}/`)).flatMap(([, c]) => c);

test("a rule is lit only if it is in force and nothing about it is in doubt", (t) => {
  let looked = 0;
  for (const { data, days } of sets) {
    const { graph } = data;
    const doc = new Map([...data.docs.keys()].map((id) => [id, paragraphChanges(graph, id)]));
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      for (const on of data.docs.has(id) ? days : days.filter((_, i) => i % 40 === 0)) {
        const { look, status } = see(graph, id, on);
        looked++;
        const may = status.possible.some((e) => edgeDate(graph.edges.get(e)!) <= on);
        const unplaced = graph.documentAmendments(id, on).some((a) => a.in_effect);
        const changed = (doc.get(id) ?? []).some((c) => c.effective <= on);
        const later = ((data.docs.get(id) ?? data.stubs.get(id))?.later ?? []).some((l) => l.from > on);
        const late = status.notes.some((n) => n.kind === "late_end");
        const begun = !graph.mayBeginLater(id, on);
        const some = status.notes.some((n) => n.kind === "audience");
        const plain = status.status === "in_force" && !may && !unplaced && !changed && !later && !late && begun && !some;
        assert.equal(look === "on", plain, `${id} on ${on}: ${look}`);
        const ended = ["withdrawn", "repealed", "superseded"].includes(status.status);
        assert.equal(look === "off", ended, `${id} on ${on}: ${look}`);
        const edition = status.notes.some((n) => n.kind === "edition");
        assert.equal(look === "unknown", status.status === "unknown" && !edition, `${id} on ${on}: ${look}`);
        assert.equal(look === "edition", status.status === "unknown" && edition, `${id} on ${on}: ${look}`);
        assert.equal(look === "later", status.status === "not_yet_effective", `${id} on ${on}: ${look}`);
      }
    }
  }
  t.diagnostic(`${looked.toLocaleString("en")} looks`);
});

const looks = (graph: Graph, id: string, day: string): [Seen["look"], Seen["look"]] => [
  see(graph, id, addDays(day, -1)).look,
  see(graph, id, day).look,
];

test("a paragraph that is replaced leaves the rule changed since the text we read", () => {
  assert.deepEqual(looks(small().graph, "rbi:md:12951", "2027-04-01"), ["on", "part"]);
  assert.equal(see(small().graph, "rbi:md:12951", "2027-04-01").label, "In force, changed since the text we read");
});

test("a rule before its first day, on it, and withdrawn", () => {
  assert.deepEqual(looks(small().graph, "rbi:nt:13755", "2027-04-01"), ["later", "on"]);
  assert.deepEqual(looks(small().graph, "rbi:md:12957", "2025-11-28"), ["later", "on"]);
  assert.deepEqual(looks(small().graph, "rbi:nt:12848", "2025-11-28"), ["on", "off"]);
  assert.equal(see(small().graph, "rbi:nt:12848", "2025-11-28").label, "Withdrawn");
});

/** The small files, with something more in them. */
function withMore(change: (files: Data["files"]) => void): Graph {
  const files = structuredClone(small().files);
  change(files);
  return graphOf(files);
}

test("a link that nobody has confirmed puts a rule in doubt from its day", () => {
  const graph = withMore((f) =>
    f.graph.edges.push({
      ...f.graph.edges.find((e) => e.type === "SUPERSEDES")!,
      id: "f".repeat(16), src: "rbi:nt:13778", dst: "rbi:md:12957", effective: "2026-12-10",
      provenance: "inferred", review: "none",
    }),
  );
  assert.deepEqual(looks(graph, "rbi:md:12957", "2026-12-10"), ["on", "doubt"]);
  assert.equal(see(graph, "rbi:md:12957", "2026-12-10").label, "In force, with an open question");
});

test("a rule that does not bind everyone yet, or not all of it, is not lit until it does", () => {
  for (const what of [{ group: "small operators" }, { part: "paragraph 6" }]) {
    const graph = withMore((f) => {
      f.docs.find((d) => d.id === "rbi:md:12957")!.later = [{ ...what, from: "2027-05-01" }, { ...what, from: "2027-03-01" }];
    });
    assert.deepEqual(looks(graph, "rbi:md:12957", "2025-11-28"), ["later", "doubt"]);
    assert.equal(see(graph, "rbi:md:12957", "2027-03-01").look, "doubt");
    assert.deepEqual(looks(graph, "rbi:md:12957", "2027-05-01"), ["doubt", "on"]);
    assert.equal(see(graph, "rbi:nt:12848", "2025-11-27").look, "on", "no other rule");
  }
});

test("a rule that RBI only withdrew years later is not lit once it is open if it still applied", () => {
  const [held, known, day] = ["rbi:nt:12848", "rbi:nt:12407", "2025-07-01"];
  const from = (question_from?: string) => withMore((f) => {
    const row = f.docs.find((d) => d.id === held)!;
    delete row.later; // which is another reason for a doubt
    if (question_from) row.question_from = question_from;
  });
  const graph = from(day);
  assert.deepEqual(looks(from(), held, day), ["on", "on"]);
  assert.deepEqual(looks(graph, held, day), ["on", "doubt"]);
  assert.deepEqual(looks(graph, held, "2025-11-28"), ["doubt", "off"]);
  // so it is for one that is known by its number only, which has another doubt in its first year
  const old = withMore((f) => (f.stubs.find((s) => s.id === known)!.date = "2021-01-01"));
  assert.deepEqual(looks(old, known, "2023-07-01"), ["on", "doubt"]);
  assert.deepEqual(looks(graph, known, "2026-01-01"), ["doubt", "off"]);
  assert.equal(see(old, known, "2023-07-01").label, "Not withdrawn yet, may have lapsed");
});

test("as long as a rule may not have begun yet, that is its headline, also if it may have lapsed", () => {
  const id = "rbi:nt:12407"; // of 1 November 2022, in question from the next 1 July on
  const { graph } = small();
  assert.equal(graph.stubs.get(id)!.question_from, "2023-07-01");
  const head = (on: string) => { const s = see(graph, id, on); return [s.look, s.head]; };
  for (const on of ["2022-11-01", "2023-06-30", "2023-07-01", "2023-10-31"]) {
    assert.deepEqual(head(on), ["doubt", "Issued, may not have begun yet"], on);
  }
  assert.deepEqual(head("2023-11-01"), ["doubt", "Not withdrawn yet, may have lapsed"]);
});

test("a rule that ended for some firms only says so, and is not lit", () => {
  const [day, own] = ["2026-12-01", { id: "f".repeat(16), type: "REPEALS" as const, src: "rbi:nt:13778", audience: "nbfc", effective: "2026-12-01" }];
  // one in force, and one that a list names without a day
  const graph = withMore((f) => {
    const e = f.graph.edges.find((e) => e.type === "SUPERSEDES")!;
    f.graph.edges.push({ ...e, ...own, dst: "rbi:md:12957" }, { ...e, ...own, id: "e".repeat(16), dst: "rbi:nt:12711" });
  });
  assert.deepEqual(looks(graph, "rbi:md:12957", day), ["on", "doubt"]);
  assert.equal(see(graph, "rbi:md:12957", day).head, "In force, but no longer for NBFCs");
  assert.deepEqual(looks(graph, "rbi:nt:12711", day), ["unknown", "unknown"]);
  assert.equal(see(graph, "rbi:nt:12711", addDays(day, -1)).head, "Not known");
  assert.equal(see(graph, "rbi:nt:12711", day).head, "Ended for NBFCs, not known for others");
  const listed = graph.undatedEnd("rbi:nt:12711")!.by.observed;
  assert.equal(see(graph, "rbi:nt:12711", listed).head, "No longer in force");
});

test("the headline of a rule in doubt says which kind of doubt it is", () => {
  const [id, on, later] = ["rbi:md:12957", "2026-12-01", "2027-05-01"];
  const given = (change: (row: Data["files"]["docs"][number], files: Data["files"]) => void) => {
    const { look, head, label } = see(withMore((f) => change(f.docs.find((d) => d.id === id)!, f)), id, on);
    assert.equal(look, "doubt");
    assert.equal(label, head);
    return head;
  };
  const unplaced = (f: Data["files"]) =>
    f.graph.document_amendments.push({
      doc_id: id, by: "rbi:nt:13778", effective: "2026-11-01", edge_id: null, ended: null, why: "wording", names: null,
    });
  const [group, part] = [{ group: "small operators", from: later }, { part: "paragraph 6", from: later }];
  assert.equal(given((row) => (row.later = [group])), "In force, not yet for all or in full");
  assert.equal(given((row) => (row.later = [part])), "In force, not yet for all or in full");
  assert.equal(given((_, f) => unplaced(f)), "In force, with an open question");
  assert.equal(given((row, f) => { row.later = [part]; unplaced(f); }), "In force, with an open question", "the day is known of the one only");
  // one that has nothing but the notice for its end may not hold at all any more, and that comes first
  const old = withMore((f) => {
    const row = f.docs.find((d) => d.id === "rbi:nt:12848")!;
    row.question_from = "2025-07-01";
    row.later = [{ part: "paragraph 6", from: "2025-11-01" }];
  });
  assert.equal(see(old, "rbi:nt:12848", "2025-06-30").head, "In force, not yet for all or in full");
  assert.equal(see(old, "rbi:nt:12848", "2025-07-01").head, "Not withdrawn yet, may have lapsed");
  // and one that has ended says in its headline only that, and how in the lists
  const over = see(old, "rbi:nt:12848", "2025-11-28");
  assert.deepEqual([over.head, over.label], ["No longer in force", "Withdrawn"]);
});

test("an earlier edition of a yearly text has a look of its own from the day of the next one until it ends", () => {
  const { data } = sets.find((s) => s.name === "doubt")!;
  const next = [...data.graph.edges.values()].find((e) => e.type === "NEW_EDITION_OF")!;
  const id = data.graph.resolve(next.dst)!;
  const [before, on] = looks(data.graph, id, next.effective!);
  assert.notEqual(before, "edition");
  assert.equal(on, "edition");
  assert.equal(see(data.graph, id, next.effective!).label, "Earlier edition, may have lapsed");
  const end = data.graph.endOf(id);
  if (end !== null) assert.deepEqual(looks(data.graph, id, end), ["edition", "off"]);
});

test("a rule known by its number only is not lit for as long as the ones we read took to begin", () => {
  const known = "rbi:nt:12407"; // of 1 November 2022
  const withWait = (years: number, change: (row: Data["files"]["stubs"][number], files: Data["files"]) => void = () => {}) =>
    withMore((f) => {
      f.graph.wait = { held: 9, later: 1, days: 300, years };
      const row = f.stubs.find((s) => s.id === known)!;
      delete row.question_from; // which is another reason for a doubt
      change(row, f);
    });
  const graph = withWait(1);
  assert.deepEqual(looks(graph, known, "2022-11-01"), ["later", "doubt"]);
  assert.deepEqual(looks(graph, known, "2023-11-01"), ["doubt", "on"]);
  assert.deepEqual(looks(withWait(2), known, "2024-11-01"), ["doubt", "on"]);
  const leap = withWait(1, (row) => (row.date = "2024-02-29"));
  assert.deepEqual(looks(leap, known, "2025-03-01"), ["doubt", "on"]);
  // what another document says of its beginning settles it: of all of it, or of a part
  const by = "rbi:md:12957";
  const whole = withWait(1, (row) => (row.begins = { from: "2023-01-01", by }));
  assert.deepEqual(looks(whole, known, "2023-01-01"), ["later", "on"]);
  const inPart = withWait(1, (row) => (row.later = [{ group: "small operators", from: "2023-01-01", by }]));
  assert.deepEqual(looks(inPart, known, "2022-11-01"), ["later", "doubt"]);
  assert.deepEqual(looks(inPart, known, "2023-01-01"), ["doubt", "on"]);
  // the day of an update is no issue: RBI had the rule in use by then
  assert.deepEqual(looks(withWait(1, (row) => (row.updated = true)), known, "2022-11-01"), ["unknown", "on"]);
  // and a page that is held under its other address has been read
  const read = withWait(1, (row, f) => {
    f.docs.push({ ...f.docs.find((d) => d.id === by)!, id: "rbi:md:12407", issued: row.date! });
    f.graph.paragraphs["rbi:md:12407"] = f.graph.paragraphs[by]!;
    f.graph.twins.push(["rbi:md:12407", known]);
  });
  assert.deepEqual(looks(read, known, "2022-11-01"), ["later", "on"]);
});

test("a held rule that begins with a notice we don't hold is not lit for as long either", () => {
  const graph = withMore((f) => (f.docs.find((d) => d.id === "rbi:md:12957")!.begins = { with: "a notice" }));
  assert.deepEqual(looks(graph, "rbi:md:12957", "2025-11-28"), ["later", "doubt"]);
  assert.deepEqual(looks(graph, "rbi:md:12957", "2026-11-28"), ["doubt", "on"]);
});

test("an amendment that is not placed puts a rule in doubt from its day, also after it has ended", () => {
  for (const why of ["paragraphs", "date", "wording", "annex", "page", "target"] as const) {
    for (const ended of [null, "2026-12-15"]) {
      const graph = withMore((f) =>
        f.graph.document_amendments.push({
          doc_id: "rbi:md:12957", by: "rbi:nt:13778", effective: "2026-12-10", edge_id: null,
          ended, why, names: null,
        }),
      );
      assert.deepEqual(looks(graph, "rbi:md:12957", "2026-12-10"), ["on", "doubt"], why);
      assert.equal(see(graph, "rbi:md:12957", "2026-12-20").look, "doubt", why);
    }
  }
});

test("a paragraph whose amendment has itself ended leaves the rule in doubt", () => {
  const graph = withMore((f) => f.graph.paragraph_changes.forEach((c) => (c.by_ended = "2027-05-01")));
  assert.equal(see(graph, "rbi:md:12951", "2027-04-30").look, "part");
  assert.equal(see(graph, "rbi:md:12951", "2027-05-01").look, "doubt");
});
