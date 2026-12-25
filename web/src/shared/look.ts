// How a rule may look on a date. A rule that is in force and one that may be, or that has changed
// in part, never look the same: to take the second for the first is the mistake this page must not
// cause. Every look has words of its own and, in the page, a sign of its own.
import { type Graph, type Later, type ParagraphChange, type Status, type StatusResult, edgeDate } from "./status.ts";

export type Look =
  /** In force, and nothing about it is in doubt. */
  | "on"
  /** In force, but some of its paragraphs have been changed since the wording that is known. */
  | "part"
  /** In force, but something that would change or replace it is not settled, or not for everyone; or
   * RBI withdrew it only years later, and it may have stopped applying before; or it may not have
   * begun yet, as nothing here says when it did. */
  | "doubt"
  | "unknown"
  | "later"
  | "off";

export const LOOKS: Record<Look, string> = {
  on: "In force",
  part: "In force, changed since the text we read",
  doubt: "In force, with an open question",
  unknown: "Not known",
  later: "Not yet in force",
  off: "No longer in force",
};

const ENDED: Partial<Record<Status, string>> = {
  withdrawn: "Withdrawn",
  repealed: "Repealed",
  superseded: "Replaced",
};

export interface Seen {
  id: string;
  look: Look;
  /** The look in words, and for a rule that has ended, how it did. */
  label: string;
  status: StatusResult;
}

const changesOfDocs = new WeakMap<Graph, Map<string, ParagraphChange[]>>();

/** What amendments do to the paragraphs of a document, less what its known wording has already. */
export function changesIn(graph: Graph, doc: string): readonly ParagraphChange[] {
  let all = changesOfDocs.get(graph);
  if (!all) {
    all = new Map();
    for (const changes of graph.changes.values()) {
      for (const c of changes) {
        const id = graph.docOf(c.para_id);
        all.set(id, [...(all.get(id) ?? []), c]);
      }
    }
    changesOfDocs.set(graph, all);
  }
  return all.get(doc) ?? [];
}

/** What of a rule begins only after the day, or for whom. The soonest comes first. */
export function laterOn(graph: Graph, id: string, on: string): Later[] {
  const row = graph.docs.get(id) ?? graph.stubs.get(id);
  return (row?.later ?? []).filter((l) => l.from > on).sort((a, b) => (a.from < b.from ? -1 : 1));
}

/** Is it open whether a rule still applied, as nothing but RBI's notice on thousands of circulars is
 * known to have ended it? */
export const isLate = (status: StatusResult): boolean => status.notes.some((n) => n.kind === "late_end");

function lookInForce(graph: Graph, id: string, on: string, status: StatusResult): Look {
  const changes = changesIn(graph, id).filter((c) => c.effective <= on);
  if (
    isLate(status) ||
    graph.mayBeginLater(id, on) ||
    laterOn(graph, id, on).length > 0 ||
    status.possible.some((e) => edgeDate(graph.edges.get(e)!) <= on) ||
    graph.documentAmendments(id, on).some((a) => a.in_effect) ||
    changes.some((c) => c.by_ended !== null && c.by_ended <= on)
  ) {
    return "doubt";
  }
  return changes.length > 0 ? "part" : "on";
}

/** How a document looks on a date. Throws if the id names nothing. */
export function see(graph: Graph, id: string, on: string): Seen {
  const status = graph.statusOn(id, on);
  const ended = ENDED[status.status];
  const look: Look =
    ended !== undefined ? "off"
    : status.status === "in_force" ? lookInForce(graph, id, on, status)
    : status.status === "not_yet_effective" ? "later"
    : "unknown";
  return { id, look, label: ended ?? LOOKS[look], status };
}
