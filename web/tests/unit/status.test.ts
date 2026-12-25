import assert from "node:assert/strict";
import { test } from "node:test";
import { amendmentNote, noteText } from "../../src/shared/status.ts";
import { graphFromFixture } from "./fixture-graph.ts";
import { readShared } from "./shared.ts";

const fixture = readShared("graph_fixture");
const { cases } = readShared("status_cases");

for (const c of cases) {
  test(`status: ${c.name}`, () => {
    const graph = graphFromFixture(fixture, c);
    const got = graph.statusOn(c.node, c.on, c.audience);
    assert.deepEqual(
      {
        ...got,
        notes: got.notes.map(noteText),
        successors: graph.successors(c.node, c.on),
        amendments: graph
          .documentAmendments(graph.docOf(c.node), c.on)
          .map((a) => ({ ...a, note: amendmentNote(a) })),
      },
      c.expected,
    );
  });
}

test("the shared cases see it if the date of a page's last endnote is left out", () => {
  const without = { ...fixture, last_endnote: {} };
  const seen = cases.filter((c: { node: string; on: string; audience: string | null; expected: { notes: string[] } }) => {
    const graph = graphFromFixture(without, { ...c, last_endnote: {} });
    const notes = graph.statusOn(c.node, c.on, c.audience).notes.map(noteText);
    return notes.join() !== c.expected.notes.join();
  });
  assert.ok(seen.length > 0);
});

test("a name that names nothing is an error, not a status", () => {
  const graph = graphFromFixture(fixture, { extra_edges: [], extra_stubs: [] });
  for (const id of ["rbi:md:0", "rbi:md:12951/9999", "rbi:md:12951/10", "rbi:md:12951/0000", ""]) {
    assert.throws(() => graph.statusOn(id, "2026-12-21"), /names no held document/, id);
  }
});
