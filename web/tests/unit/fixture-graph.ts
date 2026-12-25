// Turns tests/shared/graph_fixture.json, and what a case adds to it, into the app's graph.
//
// The app's own files say which ids are one page, what an amendment does to each paragraph and
// which amendments are not placed, because working that out takes RBI's text (inforce/index/bundle.py).
// The shared graph gives the parts of it, so this puts them together, by the rules that
// status_cases.json describes.
import {
  type DocumentAmendment,
  type Edge,
  Graph,
  type ParagraphChange,
  type Stub,
  edgeDate,
  qualifies,
} from "../../src/shared/status.ts";
import { canonicalRef, findRefs } from "../../src/shared/refs.ts";

const refKeys = (line: string) => findRefs(line).map(canonicalRef);

type Json = any;

/** The paragraph that the quote of a made-up edge names, as the Python code says it. */
const named = (quote: string): string | null => /\bparagraph \d+/.exec(quote.toLowerCase())?.[0] ?? null;

const edgeOf = (e: Json): Edge => ({
  id: e.edge_id,
  type: e.type,
  src: e.src,
  dst: e.dst,
  effective: e.effective,
  observed: e.observed,
  audience: e.audience,
  provenance: e.provenance,
  review: e.review,
  deemed_until: e.deemed_until ?? null,
  verified: e.verified,
  evidence: { matched_by: e.evidence.matched_by ?? null },
  ...(e.extractor === "repeals_part" ? { ends: named(e.evidence.quote)! } : {}),
});

const stubOf = (s: Json): Stub & { title: string } => ({
  id: s.doc_id,
  source: s.source,
  ref: s.ref,
  date: s.date,
  updated: s.updated,
  dates_differ: s.dates_differ,
  listed_on: s.listed_on,
  aliases: s.aliases,
  title: s.title,
});

const COMMON = new Set(["master", "direction", "directions", "reserve", "bank", "india"]);
const wordsOf = (title: string) =>
  new Set(
    (title.replace(/\(updated as on [^)]*\)/gi, "").toLowerCase().match(/[a-z]{4,}/g) ?? []).filter(
      (w) => !COMMON.has(w),
    ),
  );

function sameTitle(a: string, b: string): boolean {
  const [x, y] = [wordsOf(a), wordsOf(b)];
  const shared = [...x].filter((w) => y.has(w)).length;
  return x.size > 0 && y.size > 0 && shared >= 0.6 * Math.min(x.size, y.size);
}

/** Pairs rbi:md:N and rbi:nt:N that are two nodes with titles that agree. */
function twinsOf(graph: Graph, ids: Iterable<string>, title: (id: string) => string): [string, string][] {
  const out: [string, string][] = [];
  for (const id of [...new Set(ids)].sort()) {
    if (!id.startsWith("rbi:md:")) continue;
    const md = graph.resolve(id);
    const nt = graph.resolve(id.replace("rbi:md:", "rbi:nt:"));
    if (md && nt && md !== nt && sameTitle(title(md), title(nt))) out.push([md, nt]);
  }
  return out;
}

export function graphFromFixture(fixture: Json, given: Json): Graph {
  const from: Record<string, string> = { ...fixture.question_from, ...given.question_from };
  const begins = { ...fixture.begins, ...given.begins };
  const asked = (id: string) => ({
    ...(id in from ? { question_from: from[id] } : {}),
    ...(id in begins ? { begins: begins[id] } : {}),
  });
  const docs = fixture.docs.map((d: Json) => {
    d.para_ids.forEach((id: string, n: number) => {
      if (id !== `${d.doc_id}/${String(n + 1).padStart(4, "0")}`) throw new Error(`${id} is out of order`);
    });
    return { ...d, id: d.doc_id, wording_date: d.version_date, ...asked(d.doc_id) };
  });
  const paragraphs = new Map<string, number>(docs.map((d: Json) => [d.id, d.para_ids.length]));
  const stubs = [...fixture.stubs, ...given.extra_stubs].map(stubOf).map((s) => ({ ...s, ...asked(s.id) }));
  const extra = given.extra_edges.map(edgeOf);
  const replaced = new Set(extra.map((e: Edge) => e.id));
  const edges: Edge[] = [...fixture.edges.map(edgeOf).filter((e: Edge) => !replaced.has(e.id)), ...extra];
  const data = {
    docs,
    paragraphs,
    stubs,
    edges,
    twins: [] as [string, string][],
    added_later: fixture.added_later,
    last_endnote: { ...fixture.last_endnote, ...given.last_endnote },
  };

  const titles = new Map<string, string>([
    ...stubs.map((s): [string, string] => [s.id, s.title]),
    ...docs.map((d: Json): [string, string] => [d.id, d.title]),
  ]);
  const names = [...titles.keys(), ...stubs.flatMap((s) => s.aliases ?? [])];
  data.twins = twinsOf(new Graph(data, refKeys), names, (id) => titles.get(id)!);

  const graph = new Graph(data, refKeys);
  const later = (e: Edge, doc: string) => {
    const ended = graph.endOf(e.src);
    const wording = docs.find((d: Json) => d.id === doc)?.wording_date ?? "";
    return edgeDate(e) > wording && !(ended && ended < edgeDate(e));
  };
  const quotes = new Map<string, string>([...fixture.edges, ...given.extra_edges].map((e: Json) => [e.edge_id, e.evidence.quote]));
  const changes = new Map<string, ParagraphChange[]>();
  const warnings = new Map<string, DocumentAmendment[]>();
  const amends = edges
    .filter((e) => e.type === "AMENDS" && qualifies(e) && e.audience === null)
    .sort((a, b) => (edgeDate(a) < edgeDate(b) || (edgeDate(a) === edgeDate(b) && a.id < b.id) ? -1 : 1));
  for (const e of amends) {
    const dst = graph.resolve(e.dst);
    if (dst === null) continue;
    const doc = graph.docOf(dst);
    if (dst !== doc) {
      if (!later(e, doc)) continue;
      const effects: Record<string, ParagraphChange["effect"]> = fixture.effects[e.id] ?? { [dst]: "amended" };
      for (const [para_id, effect] of Object.entries(effects)) {
        const change = {
          para_id,
          named: dst,
          effect,
          by: graph.docOf(e.src),
          effective: edgeDate(e),
          edge_id: e.id,
          by_ended: graph.endOf(e.src),
        };
        changes.set(para_id, [...(changes.get(para_id) ?? []), change]);
      }
    } else if (later(e, doc) && !fixture.only_adds.includes(e.id)) {
      const warning: DocumentAmendment = {
        by: graph.docOf(e.src),
        effective: edgeDate(e),
        edge_id: e.id,
        ended: graph.endOf(e.src),
        why: "paragraphs",
        names: paragraphs.has(doc) ? null : named(quotes.get(e.id)!),
      };
      warnings.set(doc, [...(warnings.get(doc) ?? []), warning]);
    }
  }
  return new Graph({ ...data, changes, warnings }, refKeys);
}
