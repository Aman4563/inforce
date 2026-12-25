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
   * begun yet, as nothing here says when it did; or it has ended for some firms. */
  | "doubt"
  | "unknown"
  /** Not known either, and the reason is that the next edition of the same yearly text is out: RBI
   * doesn't say when an edition stopped applying. */
  | "edition"
  | "later"
  | "off";

export const LOOKS: Record<Look, string> = {
  on: "In force",
  part: "In force, changed since the text we read",
  doubt: "In force, with an open question",
  unknown: "Not known",
  edition: "Earlier edition, may have lapsed",
  later: "Not yet in force",
  off: "No longer in force",
};

/** What is said instead of a rule in doubt in the first year after its issue if nothing here says when it
 * began; if only RBI's notice on thousands of circulars is known to have ended it; and if nothing in it is
 * open but that a part of it, or a group, has to wait. */
const MAY_WAIT = "Issued, may not have begun yet";
const LAPSED = "Not withdrawn yet, may have lapsed";
const NOT_ALL = "In force, not yet for all or in full";

/** Those whom a link is for, in words. */
export const firmsText = (audience: string): string => (audience === "nbfc" ? "NBFCs" : audience);

const ENDED: Partial<Record<Status, string>> = {
  withdrawn: "Withdrawn",
  repealed: "Repealed",
  superseded: "Replaced",
};

export interface Seen {
  id: string;
  /** The date asked about. */
  on: string;
  look: Look;
  /** The look in words, as the headline of the rule on that date. */
  head: string;
  /** The same, but for a rule that has ended, how it did. */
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

/** The firms for which a rule has ended, if it has only for some. */
const endedFor = (status: StatusResult): string | null =>
  status.notes.flatMap((n) => (n.kind === "audience" ? [firmsText(n.audience)] : []))[0] ?? null;

/** The look of a rule in force, and its headline. */
function lookInForce(graph: Graph, id: string, on: string, status: StatusResult): [Look, string] {
  if (graph.mayBeginLater(id, on)) return ["doubt", MAY_WAIT];
  if (isLate(status)) return ["doubt", LAPSED];
  const firms = endedFor(status);
  if (firms !== null) return ["doubt", `In force, but no longer for ${firms}`];
  const changes = changesIn(graph, id).filter((c) => c.effective <= on);
  if (
    status.possible.some((e) => edgeDate(graph.edges.get(e)!) <= on) ||
    graph.documentAmendments(id, on).some((a) => a.in_effect) ||
    changes.some((c) => c.by_ended !== null && c.by_ended <= on)
  ) {
    return ["doubt", LOOKS.doubt];
  }
  if (laterOn(graph, id, on).length > 0) return ["doubt", NOT_ALL];
  return changes.length > 0 ? ["part", LOOKS.part] : ["on", LOOKS.on];
}

/** How a document looks on a date. Throws if the id names nothing. */
export function see(graph: Graph, id: string, on: string): Seen {
  const status = graph.statusOn(id, on);
  if (status.status === "in_force") {
    const [look, head] = lookInForce(graph, id, on, status);
    return { id, on, look, head, label: head, status };
  }
  const ended = ENDED[status.status];
  const look: Look =
    ended !== undefined ? "off"
    : status.status === "not_yet_effective" ? "later"
    : status.notes.some((n) => n.kind === "edition") ? "edition"
    : "unknown";
  const firms = look === "unknown" ? endedFor(status) : null;
  const head = firms === null ? LOOKS[look] : `Ended for ${firms}, not known for others`;
  return { id, on, look, head, label: ended ?? head, status };
}
