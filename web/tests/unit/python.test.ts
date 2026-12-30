// All that the page says of a rule on a day, against what Python says (scripts/web_test_data.py).
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { test } from "node:test";
import { type Data, graphOf, readData } from "../../src/shared/bundle.ts";
import { type Graph, amendmentNote, noteText } from "../../src/shared/status.ts";
import { type Made, folderReader, made } from "./shared.ts";

/** One result, written as Python writes it: keys in order, no spaces. */
function line(graph: Graph, node: string, on: string): string {
  const s = graph.statusOn(node, on);
  const placed = graph.docOf(node) !== node;
  return JSON.stringify({
    amendments: placed
      ? undefined
      : graph.documentAmendments(node, on).map((a) => ({
          by: a.by, edge_id: a.edge_id, effective: a.effective, ended: a.ended,
          in_effect: a.in_effect, names: a.names, note: amendmentNote(a), why: a.why,
        })),
    by: s.by,
    may_begin_later: placed ? undefined : graph.mayBeginLater(node, on),
    node,
    notes: s.notes.map(noteText),
    pending: s.pending,
    possible: s.possible,
    since: s.since,
    status: s.status,
    successors: graph.successors(node, on),
  });
}

function compare(graph: Graph, groups: Made["python"]["groups"]) {
  let results = 0;
  const differ: string[] = [];
  for (const g of groups) {
    g.days.forEach((on, i) => {
      const own = createHash("sha256").update(g.nodes.map((n) => line(graph, n, on)).join("\n"));
      results += g.nodes.length;
      if (own.digest("hex").slice(0, 16) !== g.sha256[i]) differ.push(`${g.nodes[0]} on ${on}`);
    });
  }
  return { results, differ };
}

for (const name of ["small", "doubt", "corpus"] as const) {
  const given = made(name);
  test(`every status is Python's: ${name}`, { skip: given ? false : "only where every page is held" }, async (t) => {
    const { bundle, python } = given!;
    const { graph } = await readData(folderReader(bundle), python.index_hash);
    const { results, differ } = compare(graph, python.groups);
    t.diagnostic(`${results.toLocaleString("en")} results compared, ${differ.length} groups of them differ`);
    assert.deepEqual(differ.slice(0, 20), [], "see `scripts/web_test_data.py --show`");
    assert.equal(results, python.results);
    assert.ok(results > 1000);
  });
}

// If a part of the files made no difference here, a mistake in reading it would go unseen. The one
// that makes none in these two sets, the date of a page's last endnote, is in status.test.ts.
test("the comparison sees each part of the files that is left out", async () => {
  const sets = await Promise.all(
    [made("small")!, made("doubt")!].map(async ({ bundle, python }) => ({
      files: (await readData(folderReader(bundle), python.index_hash)).files,
      groups: python.groups,
    })),
  );
  const without: [string, (d: Data["files"]) => void][] = [
    ["the dates of later paragraphs", (d) => (d.graph.added_later = {})],
    ["the two addresses of a page", (d) => (d.graph.twins = [])],
    ["what amendments do to paragraphs", (d) => (d.graph.paragraph_changes = [])],
    ["amendments that are not placed", (d) => (d.graph.document_amendments = [])],
    ["how long a rule was in force by the words of another", (d) => d.graph.edges.forEach((e) => (e.deemed_until = null))],
    ["that nobody has confirmed a link", (d) => d.graph.edges.forEach((e) => (e.review = "confirmed"))],
    ["for whom a rule ends", (d) => d.graph.edges.forEach((e) => (e.audience = null))],
    ["that an amendment only ends a part", (d) => d.graph.edges.forEach((e) => delete e.ends)],
    ["how a link came about", (d) => d.graph.edges.forEach((e) => (e.provenance = "explicit"))],
    ["that a number has two dates", (d) => d.stubs.forEach((s) => (s.dates_differ = false))],
    ["that a date is of an update", (d) => d.stubs.forEach((s) => (s.updated = false))],
    ["when RBI listed it", (d) => d.stubs.forEach((s) => (s.listed_on = null))],
    ["the date of the wording", (d) => d.docs.forEach((x) => (x.version_date = x.issued))],
    ["from when it is open if a rule still applied", (d) => d.stubs.forEach((s) => delete s.question_from)],
    ["how a held rule begins", (d) => d.docs.forEach((x) => delete x.begins)],
    ["how a rule known by its number begins", (d) => d.stubs.forEach((s) => delete s.begins)],
    ["how long after its issue a rule may begin", (d) => (d.graph.wait.years = 2)],
  ];
  const unseen = without.filter(([, change]) =>
    sets.every(({ files, groups }) => {
      const cut = structuredClone(files);
      change(cut);
      return compare(graphOf(cut), groups).differ.length === 0;
    }),
  );
  assert.deepEqual(unseen.map(([what]) => what), []);
});
