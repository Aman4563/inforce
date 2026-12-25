// What a rule replaced and what replaced it, whatever the date, for the drawing beside it.
import type { Data } from "./bundle.ts";
import { type Edge, type EdgeType, edgeDate, qualifies } from "./status.ts";
import type { Withdrawal } from "./timeline.ts";

/** Another rule, and the link to it. */
export interface Relative {
  id: string;
  type: EdgeType;
  /** The day the one took the place of the other, or null if RBI gives none. */
  day: string | null;
  /** The day by which RBI's site said so. */
  observed: string;
  /** See `printedOn`. */
  printed: string | null;
  /** The firms for which it did, or null if it did for everyone. */
  audience: string | null;
}

export interface Family {
  before: Relative[];
  after: Relative[];
  /** The next edition of the same yearly text. RBI does not say that it replaced this one. */
  edition: string | null;
  /** The days on which it withdraws circulars, and how many there are on each by the data files: most
   * of them are only counted there. RBI does not say that it replaced them. */
  withdrew: Withdrawal[];
}

const REPLACES = new Set<EdgeType>(["SUPERSEDES", "CONSOLIDATES", "REPEALS"]);

/** The day on which the document behind a link was issued, if the link's day is an earlier one: the
 * document then prints an older text, and it is that text which ended the other rule. */
export function printedOn(data: Pick<Data, "graph" | "docs">, e: Edge): string | null {
  const src = data.graph.resolve(e.src);
  const issued = src === null ? undefined : data.docs.get(data.graph.docOf(src))?.issued;
  return issued !== undefined && e.effective !== null && issued > e.effective ? issued : null;
}

export class Families {
  readonly #data: Pick<Data, "graph" | "timeline" | "docs">;
  readonly #out = new Map<string, Edge[]>();
  readonly #into = new Map<string, Edge[]>();
  readonly #editions = new Map<string, Edge[]>();

  constructor(data: Pick<Data, "graph" | "timeline" | "docs">) {
    this.#data = data;
    const { graph } = data;
    const put = (map: Map<string, Edge[]>, id: string, e: Edge) => {
      const twin = graph.twinOf(id); // the page's other address has the same family
      for (const i of twin === null ? [id] : [id, twin]) map.set(i, [...(map.get(i) ?? []), e]);
    };
    for (const e of graph.edges.values()) {
      if (e.type === "NEW_EDITION_OF") put(this.#editions, graph.resolve(e.dst) ?? e.dst, e);
      if (!qualifies(e) || !(REPLACES.has(e.type) || e.type === "WITHDRAWN_BY")) continue;
      const src = graph.resolve(e.src);
      const dst = graph.resolve(e.dst);
      if (src === null || dst === null || graph.docOf(dst) !== dst) continue;
      const by = graph.docOf(src);
      if (by === dst || graph.twinOf(by) === dst) continue;
      put(this.#out, by, e);
      put(this.#into, dst, e);
    }
  }

  /** `other` gives the far end of a link. */
  #relatives(edges: readonly Edge[], other: (e: Edge) => string): Relative[] {
    const out = new Map<string, Relative>();
    for (const e of [...edges].sort((a, b) => (edgeDate(a) < edgeDate(b) ? -1 : 1))) {
      const id = other(e);
      if (REPLACES.has(e.type) && !out.has(id)) {
        out.set(id, { id, type: e.type, day: e.effective, observed: e.observed, printed: printedOn(this.#data, e), audience: e.audience });
      }
    }
    return [...out.values()];
  }

  of(id: string): Family {
    const { graph, timeline } = this.#data;
    const out = this.#out.get(id) ?? [];
    const days = new Set(out.filter((e) => e.type === "WITHDRAWN_BY").map((e) => e.effective));
    // of a number with two dates nothing says which of the two circulars was replaced
    const two = graph.statusOn(id, "9999-12-31").notes.some((n) => n.kind === "two_dates");
    const next = [...(this.#editions.get(id) ?? [])].sort((a, b) => (edgeDate(a) + a.src < edgeDate(b) + b.src ? -1 : 1))[0];
    return {
      before: this.#relatives(out, (e) => graph.docOf(e.dst)),
      after: two ? [] : this.#relatives(this.#into.get(id) ?? [], (e) => graph.docOf(e.src)),
      edition: next === undefined ? null : graph.docOf(graph.resolve(next.src) ?? next.src),
      withdrew: timeline.withdrawn.filter((w) => days.has(w.day)),
    };
  }
}
