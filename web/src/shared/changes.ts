// What changes on a day: which rules begin and end, and which paragraphs are amended. For "what
// changes next", and for the line under the date.
import type { Data } from "./bundle.ts";
import { type Seen, changesIn, see } from "./look.ts";
import { addDays } from "./dates.ts";
import { type DocumentAmendment, type Edge, edgeDate, qualifies } from "./status.ts";
import { heldOn } from "./timeline.ts";

/** A paragraph that an amendment names, and what it does to it. */
export interface Named {
  para: string;
  /** As RBI numbers it, or null. */
  number: string | null;
  effect: "deleted" | "replaced" | "amended";
}

/** What one document does to another on a day. */
export interface Amending {
  by: string;
  named: Named[];
  /** It puts something new in, and touches nothing that is there. */
  adds: boolean;
  /** The part of the rule that it ends, in words, if it does no more than that. */
  ends?: string;
  /** Set if what it changes is not known. */
  unplaced: DocumentAmendment | null;
  /** On this day it does not begin but ends itself, and what applies since is not known. */
  over: boolean;
}

export interface Day {
  day: string;
  /** Held rules, by what happens to them. */
  begin: string[];
  end: string[];
  /** Held rules of which it is open from this day whether they still hold. */
  unsettled: string[];
  /** Held rules that from this day bind more firms, or in more parts. */
  wider: string[];
  changed: { doc: string; by: Amending[] }[];
  /** Held rules of which RBI changed the text on this day, and nothing here says how. */
  updated: string[];
  /** Other rules that end by a link of another kind than RBI's lists of withdrawn circulars. */
  endOthers: string[];
  /** Held rules that had ended by this day, RBI does not say when. The day is only the one on which
   * its site was read, so this is no change. */
  past: string[];
  /** The same of other rules. */
  pastOthers: string[];
  /** How many circulars had ended by this day in the same way, with those that only the chart counts. */
  undated: number;
  /** How many circulars RBI withdrew that we can tell apart, and its own count, if it gives one. */
  withdrawn: number;
  rbi_count: number | null;
}

/** Does nothing that we know of change on the day? */
export const isQuiet = (d: Day): boolean =>
  d.withdrawn === 0 &&
  [d.begin, d.end, d.unsettled, d.wider, d.changed, d.updated, d.endOthers].every((x) => x.length === 0);

/** Is it not known whether the rule holds, whatever the reason? */
const isOpen = (seen: Seen): boolean => seen.status.status === "unknown";

const byPlace = (a: Named, b: Named): number => (a.para < b.para ? -1 : a.para > b.para ? 1 : 0);

export class Changes {
  readonly #data: Data;
  readonly #days: string[];
  readonly #amends = new Map<string, Edge[]>();
  readonly #ends = new Map<string, Set<string>>();
  readonly #begins = new Map<string, string[]>();
  /** The held rules of which it is open from a day on whether they still applied, by that day. */
  readonly #asked = new Map<string, string[]>();
  readonly #known = new Map<string, Day>();
  /** By held rule, the days on which something amends it. */
  readonly #amended = new Map<string, Set<string>>();
  readonly #wider = new Map<string, string[]>();
  /** The updates by RBI that no amendment explains, by day and by rule. */
  readonly #updates = new Map<string, string[]>();
  readonly #updated = new Map<string, string[]>();

  constructor(data: Data) {
    this.#data = data;
    const { graph } = data;
    const days = new Set<string>(data.timeline.withdrawn.map((w) => w.day));
    const put = <T>(map: Map<string, T[]>, day: string, value: T) => {
      days.add(day);
      map.set(day, [...(map.get(day) ?? []), value]);
    };
    /** By held rule, the days on which its amendments apply, and those on which they were issued. */
    const explained = new Map<string, Set<string | null>>();
    const amended = (id: string, day: string, by: string) => {
      days.add(day);
      this.#amended.set(id, (this.#amended.get(id) ?? new Set()).add(day));
      const issued = data.docs.get(by)?.issued ?? data.stubs.get(by)?.date ?? null;
      explained.set(id, (explained.get(id) ?? new Set()).add(day).add(issued));
    };
    for (const id of data.docs.keys()) {
      const { start } = graph.startOf(id);
      if (start !== null) put(this.#begins, start, id);
      for (const c of changesIn(graph, id)) {
        amended(id, c.effective, c.by);
        if (c.by_ended !== null) amended(id, c.by_ended, c.by);
      }
      for (const a of graph.documentAmendments(id, "9999-12-31")) amended(id, a.effective, a.by);
    }
    for (const e of graph.edges.values()) {
      if (e.type === "REFERS_TO" || e.audience !== null) continue;
      if (e.type === "AMENDS") {
        // one whose document had ended before its day never took effect
        const ended = graph.endOf(e.src);
        if (!qualifies(e) || (ended !== null && ended < edgeDate(e))) continue;
        put(this.#amends, edgeDate(e), e);
        if (data.docs.has(graph.docOf(e.dst))) amended(graph.docOf(e.dst), edgeDate(e), graph.docOf(e.src));
        continue;
      }
      const dst = graph.docOf(e.dst);
      const ends = this.#ends.get(edgeDate(e)) ?? new Set();
      this.#ends.set(edgeDate(e), ends.add(dst));
      const twin = graph.twinOf(dst); // the page's other address ends with it
      if (twin !== null) ends.add(twin);
      days.add(edgeDate(e));
    }
    for (const { id, issued, version_date, updates = [], later = [], question_from } of data.docs.values()) {
      for (const { from } of later) put(this.#wider, from, id);
      if (question_from !== undefined) put(this.#asked, question_from, id);
      const row = graph.undatedEnd(id);
      if (row !== null && row.from > issued) put(this.#asked, row.from, id);
      const own = [...new Set([version_date, ...updates])].filter((d) => d > issued && !explained.get(id)?.has(d)).sort();
      this.#updated.set(id, own);
      for (const day of own) put(this.#updates, day, id);
    }
    this.#days = [...days].sort();
  }

  #numberOf(para: string): string | null {
    const at = para.lastIndexOf("/");
    return this.#data.files.graph.paragraphs[para.slice(0, at)]?.numbers[Number(para.slice(at + 1)) - 1] ?? null;
  }

  #changed(day: string): Day["changed"] {
    const { graph, docs } = this.#data;
    const out = new Map<string, Map<string, Amending>>();
    const of = (doc: string, by: string): Amending => {
      const bys = out.get(doc) ?? new Map<string, Amending>();
      out.set(doc, bys);
      const held = bys.get(by) ?? { by, named: [], adds: false, unplaced: null, over: false };
      bys.set(by, held);
      return held;
    };
    for (const e of this.#amends.get(day) ?? []) {
      const doc = graph.docOf(e.dst);
      if (!docs.has(doc)) continue;
      const amending = of(doc, graph.docOf(e.src));
      const para = graph.resolve(e.dst)!;
      if (para !== doc) {
        const own = (graph.changes.get(para) ?? []).find((c) => c.edge_id === e.id);
        amending.named.push({ para, number: this.#numberOf(para), effect: own?.effect ?? "amended" });
      } else if (this.#data.adds.has(e.id)) {
        amending.adds = true;
      } else if (e.ends !== undefined) {
        amending.ends = e.ends;
      }
    }
    for (const doc of docs.keys()) {
      for (const a of graph.warnings.get(doc) ?? []) if (a.effective === day) of(doc, a.by).unplaced = a;
      // a change whose own document ends on this day, which is no news if the rule itself has ended
      for (const c of changesIn(graph, doc)) {
        if (c.by_ended === day && c.effective < day && see(graph, doc, day).look !== "off") of(doc, c.by).over = true;
      }
    }
    for (const bys of out.values()) for (const a of bys.values()) a.named.sort(byPlace);
    return [...out]
      .sort(([a], [b]) => (a < b ? -1 : 1))
      .map(([doc, bys]) => ({ doc, by: [...bys.values()].sort((a, b) => (a.by < b.by ? -1 : 1)) }));
  }

  /** Every day of which the files say anything, in order. On some of them nothing changes. */
  get days(): readonly string[] {
    return this.#days;
  }

  /** What changes on the day. */
  on(day: string): Day {
    const known = this.#known.get(day);
    if (known) return known;
    const { graph, docs, timeline } = this.#data;
    const eve = addDays(day, -1);
    const withdrawn = timeline.withdrawn.find((w) => w.day === day);
    const out: Day = {
      day, begin: this.#begins.get(day) ?? [], end: [], unsettled: [], endOthers: [], past: [], pastOthers: [],
      wider: (this.#wider.get(day) ?? []).filter((id) => see(graph, id, day).look !== "off"),
      changed: this.#changed(day), updated: this.#updates.get(day) ?? [], undated: 0,
      withdrawn: withdrawn?.circulars ?? 0, rbi_count: withdrawn?.rbi_count ?? null,
    };
    for (const id of [...(this.#ends.get(day) ?? [])].sort()) {
      const [was, is] = [see(graph, id, eve), see(graph, id, day)];
      if (was.look === is.look || (isOpen(was) && isOpen(is))) continue;
      if (is.look === "off") {
        const by = is.status.by.map((e) => graph.edges.get(e)!);
        if (by.every((e) => e.effective === null)) (docs.has(id) ? out.past : out.pastOthers).push(id);
        else if (docs.has(id)) out.end.push(id);
        else if (by.every((e) => e.type !== "WITHDRAWN_BY")) out.endOthers.push(id);
      } else if (docs.has(id) && !out.begin.includes(id)) {
        out.unsettled.push(id);
      }
    }
    for (const id of this.#asked.get(day) ?? []) {
      const [was, is] = [see(graph, id, eve), see(graph, id, day)];
      const asks = was.look !== is.look && !isOpen(was) && (is.look === "doubt" || isOpen(is));
      if (asks && !out.begin.includes(id) && !out.unsettled.includes(id)) out.unsettled.push(id);
    }
    const named = out.past.length + out.pastOthers.length;
    // most of them are only counted, and until this day they are "not known"
    if (named > 0) out.undated = Math.max(named, heldOn(timeline, eve).unknown - heldOn(timeline, day).unknown);
    this.#known.set(day, out);
    return out;
  }

  /** What amends a held rule, day by day. */
  amending(id: string): { day: string; by: Amending[] }[] {
    return [...(this.#amended.get(id) ?? [])].sort().flatMap((day) => {
      const own = this.on(day).changed.find((c) => c.doc === id);
      return own ? [{ day, by: own.by }] : [];
    });
  }

  /** The days on which RBI changed the text of a held rule, and nothing here says how. */
  updated(id: string): readonly string[] {
    return this.#updated.get(id) ?? [];
  }

  /** The next days after `on` on which something changes, at most `limit` of them. */
  after(on: string, limit: number): Day[] {
    const out: Day[] = [];
    for (const day of this.#days) {
      if (day <= on) continue;
      if (out.length >= limit) break;
      const d = this.on(day);
      if (!isQuiet(d)) out.push(d);
    }
    return out;
  }

  /** The last day before `on` on which something changed. */
  before(on: string): Day | null {
    for (let i = this.#days.length - 1; i >= 0; i--) {
      if (this.#days[i]! < on && !isQuiet(this.on(this.#days[i]!))) return this.on(this.#days[i]!);
    }
    return null;
  }

  /** How many days there are after `on` on which something changes. */
  count(on: string): number {
    return this.#days.filter((day) => day > on && !isQuiet(this.on(day))).length;
  }
}
