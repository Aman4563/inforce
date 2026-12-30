// The in-force calculator: what held of a rule on a date, and what replaced it.
//
// A port of inforce/graph/status.py, which says what each rule is for. tests/shared/status_cases.json
// holds both to the same results, and scripts/web_test_data.py with tests/unit/python.test.ts
// compares them on whole sets of rules.
//
// A date is a string, "2027-04-01", and strings of that form sort as the dates do. Nothing here
// reads the clock.
import { addDays, nextJuly, yearsAfter } from "./dates.ts";

export type Status = "in_force" | "not_yet_effective" | "superseded" | "repealed" | "withdrawn" | "unknown";

export type EdgeType =
  | "SUPERSEDES"
  | "REPEALS"
  | "AMENDS"
  | "CONSOLIDATES"
  | "RESCINDS_FOR"
  | "WITHDRAWN_BY"
  | "REFERS_TO"
  | "NEW_EDITION_OF"
  | "MAY_REPEAL";

/** A link between two rules: `src` is the newer one, or the one that acts. */
export interface Edge {
  id: string;
  type: EdgeType;
  src: string;
  dst: string;
  effective: string | null;
  observed: string;
  audience: string | null;
  provenance: "explicit" | "withdrawn_no_successor" | "inferred";
  review: "none" | "proposed" | "confirmed" | "rejected";
  deemed_until: string | null;
  /** The app's files hold only links that were checked, so they don't say it. */
  verified?: boolean;
  /** Of how the link was made, only how its source names `dst`. */
  evidence?: { matched_by: string | null };
  /** The part of its rule that an amendment ends, if it does no more than that. */
  ends?: string;
  /** Of a repeal that leaves a rule open: RBI ended a list of circulars "or part thereof" on that day and doesn't say
   * which end in part. There is no exception and no later day. */
  in_part?: true;
}

/** What a document has if only RBI's notice that withdrew thousands at once is known to have ended it:
 * the day from which it is open whether it still applied (inforce/graph/late_end.py). */
interface LateEnd {
  question_from?: string;
}

/** What was read of when a rule begins, where its page alone does not say it, or is not held
 * (inforce/graph/later.py). `by` is the document that says so, if it is another one. */
interface Beginning {
  /** The first day of all of it, or the event it begins with, of which the day is not known. */
  begins?: { from?: string; with?: string; by?: string };
  /** Whom it binds, or in what part it applies, only from a day after its first. */
  later?: Later[];
}

/** Whom, or what part of it, a rule binds only from a day after its first: one of the two. */
export interface Later {
  group?: string;
  part?: string;
  from: string;
  by?: string;
}

/** A document whose page is held. */
export interface Doc extends LateEnd, Beginning {
  /** A firm may begin with it before its first day: if it so decides, or once it begins with the rule
   * `along`. */
  early?: { along?: string };
  id: string;
  refs: readonly string[];
  issued: string;
  effective: string | null;
  version_date: string;
  wording_date: string;
}

/** A document that is known, and not held. */
export interface Stub extends LateEnd, Beginning {
  id: string;
  source: string;
  ref: string | null;
  date: string | null;
  updated: boolean;
  dates_differ: boolean;
  listed_on: string | null;
  aliases?: readonly string[];
}

/** What an amendment that the held wording does not have yet does to one paragraph. `named` is the
 * paragraph it names: this one, or the one it belongs to. */
export interface ParagraphChange {
  para_id: string;
  named: string;
  effect: "deleted" | "replaced" | "amended";
  by: string;
  effective: string;
  edge_id: string;
  by_ended: string | null;
}

/** A change to a document whose effect on its text is not known. */
export interface DocumentAmendment {
  by: string;
  effective: string;
  edge_id: string | null;
  ended: string | null;
  why: "paragraphs" | "date" | "wording" | "annex" | "page" | "target";
  names: string | null;
}

export interface GraphData {
  docs: readonly Doc[];
  /** How many paragraphs each held document has. Their ids are "<document>/0001" and on. */
  paragraphs: ReadonlyMap<string, number>;
  stubs: readonly Stub[];
  edges: readonly Edge[];
  /** Two ids of one page. */
  twins: readonly (readonly [string, string])[];
  added_later: Readonly<Record<string, string>>;
  last_endnote: Readonly<Record<string, string>>;
  /** For so many years after its issue it is open whether a rule has begun of which nothing says it. */
  wait?: { years: number };
  /** By paragraph, by date and then link. */
  changes?: ReadonlyMap<string, readonly ParagraphChange[]>;
  /** By document, by date and then link. */
  warnings?: ReadonlyMap<string, readonly DocumentAmendment[]>;
}

/** Why a status is what it is. `noteText` gives the sentence that the Python code writes. */
export type Note =
  | { kind: "audience"; type: EdgeType; audience: string }
  | { kind: "undated"; type: EdgeType; observed: string }
  | { kind: "two_dates" }
  | { kind: "ended"; day: string }
  | { kind: "exception" }
  | { kind: "several" }
  | { kind: "edition"; by: string }
  | { kind: "cited" }
  | { kind: "no_start"; shown: string | null }
  | { kind: "deemed"; until: string }
  | { kind: "later"; day: string }
  | { kind: "late_end"; day: string }
  | { kind: "in_part"; by: string; from: string }
  | { kind: "wording"; updated: string; on: string };

export interface StatusResult {
  status: Status;
  since: string | null;
  by: string[];
  pending: string[];
  possible: string[];
  notes: Note[];
}

const LAST_DAY = "9999-12-31";
/** Kinds of stub that no list of withdrawn circulars names. */
const CITED = new Set(["link", "ref", "page"]);
const REPLACING = new Set<EdgeType>(["SUPERSEDES", "CONSOLIDATES", "REPEALS", "AMENDS"]);

const STATUS_OF: Partial<Record<EdgeType, Status>> = {
  REPEALS: "repealed",
  RESCINDS_FOR: "repealed",
  WITHDRAWN_BY: "withdrawn",
  SUPERSEDES: "superseded",
  CONSOLIDATES: "superseded",
  MAY_REPEAL: "unknown",
  NEW_EDITION_OF: "unknown",
};
/** On one day the strongest change decides. */
const RANK: Partial<Record<Status, number>> = { repealed: 0, withdrawn: 1, superseded: 2 };
const NOUN: Partial<Record<EdgeType, string>> = {
  REPEALS: "repeal",
  RESCINDS_FOR: "rescission",
  WITHDRAWN_BY: "withdrawal",
  SUPERSEDES: "supersession",
  CONSOLIDATES: "consolidation",
  AMENDS: "amendment",
  MAY_REPEAL: "repeal",
  NEW_EDITION_OF: "new edition",
};
const VERB: Partial<Record<EdgeType, string>> = {
  REPEALS: "repealed",
  RESCINDS_FOR: "rescinded",
  WITHDRAWN_BY: "withdrawn",
  SUPERSEDES: "superseded",
  CONSOLIDATES: "superseded",
  AMENDS: "amended",
  MAY_REPEAL: "repealed with an exception",
  NEW_EDITION_OF: "followed by a new edition",
};

export function noteText(note: Note): string {
  switch (note.kind) {
    case "audience":
      return `${VERB[note.type]} for ${note.audience}`;
    case "undated":
      return `${NOUN[note.type]} date not stated; on RBI's list by ${note.observed}`;
    case "two_dates":
      return "RBI's documents give this number two dates; it may be two circulars";
    case "ended":
      return (
        `the amendment that ended it was withdrawn or replaced from ${note.day}; what applies since ` +
        "is not known"
      );
    case "exception":
      return "a repeal is stated in part, with an exception or from a later date; read the passage";
    case "several":
      return (
        "a repeal names a text that several documents hold, this one among them; it is not known if " +
        "this one still applies"
      );
    case "edition":
      return `a later edition exists: ${note.by}; RBI does not say when this one stopped applying`;
    case "cited":
      return "known only from a citation; RBI's page or list entry for it is not held";
    case "no_start":
      return "its start is not known" + (note.shown === null ? "" : `; first shown on ${note.shown}`);
    case "deemed":
      return `the document that ends it says it was in force until ${note.until}`;
    case "later":
      return (
        "added or changed later: by the page's endnotes or a document it names, not in force before " +
        note.day
      );
    case "late_end":
      return (
        `RBI withdrew it only from ${note.day}, with thousands of others, and says that some of them had ` +
        "become obsolete before; it may not have applied any more on this date"
      );
    case "in_part":
      return `changed in part by ${note.by} from ${note.from}; the rest may still hold`;
    case "wording":
      return (
        `wording as updated on ${note.updated}; we don't have the text that applied on ${note.on}; ` +
        "it may differ"
      );
  }
}

/** A document's amendment as it stands on a date. */
export type AmendmentOn = DocumentAmendment & { in_effect: boolean };

export function amendmentNote(a: AmendmentOn): string {
  const from = a.effective;
  let text = `${a.in_effect ? "amended" : "upcoming: to be amended"} by ${a.by} from ${from}; `;
  if (a.why === "annex") {
    text = `${a.by} changes ${a.names} from ${from}; ${a.names} is not held here`;
  } else if (a.why === "page") {
    text = `${a.by} of ${from} amends this document, and its page is not held; what it changes, and from when, is not known`;
  } else if (a.why === "target") {
    text = `${a.by} may amend this document from ${from}; what it amends is not settled`;
  } else if (a.why === "wording") {
    text =
      `${a.by} amends this document from ${from}, and no endnote of it says so; the wording held ` +
      "may not have the change";
  } else if (a.why === "date") {
    text =
      `amended by ${a.by}; its date of effect is not certain (${from} or later), so the wording held ` +
      "may not have the change";
  } else if (a.names !== null) {
    text += `it names ${a.names}, and that text is not held`;
  } else {
    text += "paragraphs not identified";
  }
  return a.ended === null
    ? text
    : `${text}; ${a.by} was withdrawn or replaced from ${a.ended}, and what applies since is not known`;
}

/** May this link change a status? It is checked, not refused, and confirmed if it was inferred. */
export function qualifies(e: Edge): boolean {
  if (e.verified === false || e.review === "rejected") return false;
  return e.provenance !== "inferred" || e.review === "confirmed";
}

/** An inferred link that nobody has confirmed or refused yet. */
export const isPossible = (e: Edge): boolean =>
  e.verified !== false && e.provenance === "inferred" && e.review !== "confirmed" && e.review !== "rejected";

/** The end of a text that several documents hold, of which this rule is one. */
const ofSeveral = (e: Edge): boolean => e.type === "MAY_REPEAL" && e.evidence?.matched_by === "one of several";

/** A link that opens a question on its day: nothing says that it ends this very rule. */
export const onlyAsks = (e: Edge): boolean => e.type === "NEW_EDITION_OF" || ofSeveral(e);

/** `end` says when the rule ended that `row`, a list's, gives without a day: it names this very
 * text, or its subject as a language model read it, and the list came no earlier. */
const dates = (end: Edge, row: Edge): boolean =>
  (end.type === "REPEALS" || end.type === "SUPERSEDES") && end.effective !== null && end.effective <= row.observed &&
  ["title", "notification number", "subject"].includes(end.evidence?.matched_by ?? "");

/** Those of `edges`, all into one rule, that say it ended, give no day, and leave that open. */
const undated = (edges: readonly Edge[]): Edge[] =>
  edges.filter((e) => e.effective === null && !edges.some((x) => dates(x, e))).sort(byId);

/** The day a link holds from, or the day it was first seen if none is stated. */
export const edgeDate = (e: Edge): string => e.effective ?? e.observed;

const before = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0);
const byId = (a: Edge, b: Edge): number => before(a.id, b.id);
const byDate = (a: Edge, b: Edge): number => before(edgeDate(a), edgeDate(b)) || byId(a, b);
const least = (days: readonly string[]): string | null => days.reduce<string | null>(
  (least, d) => (least === null || d < least ? d : least), null);
const latest = (days: readonly string[]): string => days.reduce((last, d) => (d > last ? d : last));

function push<K, V>(map: Map<K, V[]>, key: K, value: V): void {
  const held = map.get(key);
  if (held) held.push(value);
  else map.set(key, [value]);
}

export class Graph {
  readonly docs: ReadonlyMap<string, Doc>;
  readonly stubs: ReadonlyMap<string, Stub>;
  readonly edges: ReadonlyMap<string, Edge>;
  readonly changes: ReadonlyMap<string, readonly ParagraphChange[]>;
  readonly warnings: ReadonlyMap<string, readonly DocumentAmendment[]>;
  readonly #data: GraphData;
  readonly #byRef = new Map<string, string>();
  readonly #stubTo = new Map<string, string>();
  readonly #alias = new Map<string, string>();
  readonly #twin = new Map<string, string>();
  readonly #into = new Map<string, Edge[]>();
  readonly #ends = new Map<string, string | null>();
  readonly #amended = new Map<string, string>();

  /** `refKeys` gives the canonical numbers in a line; it is needed only where a stub may name a held
   * document. In the app's own files none does. */
  constructor(data: GraphData, refKeys: (line: string) => string[] = () => []) {
    this.#data = data;
    this.changes = data.changes ?? new Map();
    this.warnings = data.warnings ?? new Map();
    const docs = [...data.docs].sort((a, b) => before(a.id, b.id));
    this.docs = new Map(docs.map((d) => [d.id, d]));
    for (const d of docs) {
      for (const key of d.refs.flatMap(refKeys)) if (!this.#byRef.has(key)) this.#byRef.set(key, d.id);
    }
    const stubs = [...data.stubs].sort((a, b) => before(a.id, b.id));
    this.stubs = new Map(stubs.filter((s) => !this.docs.has(s.id)).map((s) => [s.id, s]));
    for (const s of stubs) {
      this.#stubTo.set(s.id, this.#stubTarget(s, refKeys));
      for (const a of s.aliases ?? []) if (!this.#alias.has(a)) this.#alias.set(a, s.id);
    }
    this.edges = new Map(data.edges.map((e) => [e.id, e]));
    if (this.edges.size !== data.edges.length) throw new Error("two links have one id");
    for (const [md, nt] of data.twins) {
      this.#twin.set(md, nt);
      this.#twin.set(nt, md);
    }
    for (const e of [...data.edges].sort(byId)) {
      const dst = this.resolve(e.dst);
      if (dst === null) continue;
      const twin = this.#twin.get(dst);
      if (twin !== undefined && this.resolve(e.src) === twin) continue; // a page does not replace itself
      push(this.#into, dst, e);
      if (twin !== undefined) push(this.#into, twin, e);
    }
    for (const e of data.edges) this.#noteUse(e);
  }

  /** An amendment shows that RBI had its rule in use on the day on which it issued it. A row of a repeal
   * list that ends a part of a rule doesn't show it: such lists may name what had ended before. */
  #noteUse(e: Edge): void {
    const [src, dst] = [this.resolve(e.src), this.resolve(e.dst)];
    if (e.type !== "AMENDS" || !qualifies(e) || e.audience !== null || src === null || dst === null || e.ends !== undefined) return;
    const day = this.#issueDay(this.#documentOf(src));
    const own = this.#ids(this.#documentOf(dst));
    if (day === null || own.includes(this.#documentOf(src))) return;
    for (const id of own) if ((this.#amended.get(id) ?? "") < day) this.#amended.set(id, day);
  }

  // ---- nodes

  #stubTarget(s: Stub, refKeys: (line: string) => string[]): string {
    if (this.docs.has(s.id)) return s.id;
    const held = s.aliases?.find((a) => this.docs.has(a));
    if (held !== undefined) return held;
    const keys = s.ref === null ? [] : refKeys(s.ref);
    for (const id of [s.id, ...(s.aliases ?? [])]) {
      const key = id.startsWith("rbi:ref:") ? id.slice("rbi:ref:".length) : null;
      if (key !== null && refKeys(key).includes(key)) keys.push(key);
    }
    const found = keys.find((k) => this.#byRef.has(k));
    return found === undefined ? s.id : this.#byRef.get(found)!;
  }

  /** The document of a paragraph's id, or null if it is not the id of a paragraph held. */
  #paragraphOf(id: string): string | null {
    const at = id.lastIndexOf("/");
    if (at < 0 || !/^\d{4,}$/.test(id.slice(at + 1))) return null;
    const doc = id.slice(0, at);
    const n = Number(id.slice(at + 1));
    const count = this.#data.paragraphs.get(doc);
    return count !== undefined && n >= 1 && n <= count && paragraphId(doc, n) === id ? doc : null;
  }

  /** The one id of what `id` names, or null if it names nothing known. */
  resolve(id: string): string | null {
    if (this.docs.has(id)) return id;
    const stub = this.#stubTo.get(id) ?? this.#stubTo.get(this.#alias.get(id) ?? "");
    if (stub !== undefined) return stub;
    if (this.#paragraphOf(id) !== null) return id;
    return id.startsWith("rbi:ref:") ? (this.#byRef.get(id.slice("rbi:ref:".length)) ?? null) : null;
  }

  #node(id: string): string {
    const node = this.resolve(id);
    if (node === null) throw new Error(`"${id}" names no held document, paragraph or stub`);
    return node;
  }

  /** The document of a paragraph, or the node itself. */
  docOf(id: string): string {
    const node = this.#node(id);
    return this.#documentOf(node);
  }

  #documentOf(node: string): string {
    return this.docs.has(node) || this.stubs.has(node) ? node : this.#paragraphOf(node)!;
  }

  /** The other id of the same page of RBI's, if it has one. */
  twinOf(doc: string): string | null {
    return this.#twin.get(doc) ?? null;
  }

  #ids(doc: string): string[] {
    const twin = this.#twin.get(doc);
    return twin === undefined ? [doc] : [doc, twin];
  }

  /** The one or two rows of a page that is held, or else of one that is known by number. */
  #rows(doc: string): { held: Doc[]; stubs: Stub[] } {
    const ids = this.#ids(doc);
    const held = ids.flatMap((i) => this.docs.get(i) ?? []);
    return { held, stubs: held.length > 0 ? [] : ids.map((i) => this.stubs.get(i)!) };
  }

  /** When a document starts; if that is not known, the first day RBI is known to have shown it. */
  startOf(doc: string): { start: string | null; shown: string | null } {
    const { held, stubs } = this.#rows(doc);
    if (held.length > 0) return { start: least(held.map((d) => d.begins?.from ?? d.effective ?? d.issued)), shown: null };
    const read = least(stubs.flatMap((s) => s.begins?.from ?? []));
    return read === null ? this.#issued(stubs) : { start: read, shown: null };
  }

  /** The day of its issue, or null if we know only that of an update. */
  issuedOn(doc: string): string | null {
    const { held, stubs } = this.#rows(doc);
    return held.length > 0 ? least(held.map((d) => d.issued)) : this.#issued(stubs).start;
  }

  /** Whether a rule may still have to begin on a day after its issue, as nothing here says when it
   * did: it is open for as long as a rule that we have read took to begin. */
  mayBeginLater(doc: string, on: string): boolean {
    const { held, stubs } = this.#rows(doc);
    const open = held.length > 0
      ? held.some((d) => d.begins?.with !== undefined)
      : !stubs.some((s) => s.begins !== undefined || s.later !== undefined);
    const issued = this.issuedOn(doc);
    return open && issued !== null && issued <= on && on < this.begunBy(issued);
  }

  /** The day from which a rule of that day of issue is taken to have begun. */
  begunBy(issued: string): string {
    return yearsAfter(issued, this.#data.wait?.years ?? 0);
  }

  #issued(stubs: readonly Stub[]): { start: string | null; shown: string | null } {
    const start = least(stubs.flatMap((s) => (s.date !== null && !s.updated ? [s.date] : [])));
    const updated = stubs.flatMap((s) => (s.date !== null && s.updated ? [s.date] : []));
    if (start !== null && updated.every((d) => start <= d)) return { start, shown: null };
    return { start: null, shown: least([...updated, ...stubs.flatMap((s) => s.listed_on ?? [])]) };
  }

  /** The day of its issue. Of a row that gives only that of an update, that one. */
  #issueDay(doc: string): string | null {
    return this.issuedOn(doc) ?? this.#issued(this.#rows(doc).stubs).shown;
  }

  /** The day from which `row`, which says that a rule ended and gives no day, leaves it open whether the
   * rule still applied: the first 1 July after RBI last had it in use, by its issue or an amendment, as
   * RBI collected its circulars anew on that day. If the row was seen before that 1 July, it is the day
   * after the last amendment, and any day if there is none, as if the issue is not known. */
  #askedFrom(doc: string, row: Edge): string {
    const [issued, amended] = [this.#issueDay(doc), this.#amended.get(doc) ?? null];
    const used = [issued, amended].filter((d) => d !== null);
    const july = used.length === 0 ? LAST_DAY : nextJuly(latest(used));
    return july <= row.observed ? july : amended === null ? "" : addDays(amended, 1);
  }

  /** The link that says a rule ended and gives no day, and from which day that leaves it open whether
   * the rule still applied. Null if there is none, or if RBI gives the day elsewhere. */
  undatedEnd(doc: string): { by: Edge; from: string } | null {
    const by = undated(this.#deciding(doc, doc).map(([e]) => e).filter((e) => qualifies(e) && e.audience === null))[0];
    return by === undefined ? null : { by, from: this.#askedFrom(doc, by) };
  }

  /** The links that end a rule on or by a day, for everyone or for some firms only, the first one first. */
  endsOf(doc: string): Edge[] {
    return this.#deciding(doc, doc).filter(([e, status]) => qualifies(e) && status in RANK).map(([e]) => e).sort(byDate);
  }

  /** The links by which a document repeals this very one, but with an exception or from a day that is not
   * certain, the oldest first. Whatever the date. */
  heldBackRepeals(id: string): Edge[] {
    return this.#ids(this.docOf(id)).flatMap((i) => this.#into.get(i) ?? []).filter((e) => e.type === "MAY_REPEAL" && !onlyAsks(e))
      .filter((e, n, all) => all.indexOf(e) === n).sort(byDate);
  }

  /** The links by which a document ends a part of this very one and no more, the oldest first. Whatever the date. */
  partEnds(id: string): Edge[] {
    return (this.#into.get(this.docOf(id)) ?? []).filter((e) => e.ends !== undefined && qualifies(e)).sort(byDate);
  }

  /** The last day on which RBI is known to have changed the text of a held document, or that of its issue. */
  updatedOn(doc: string): string | null {
    const held = this.docs.get(doc);
    return held === undefined ? null : latest([held.version_date, this.#data.last_endnote[doc] ?? held.version_date]);
  }

  /** RBI's documents give the number two dates, so it may be two circulars. */
  #twoDates(doc: string): boolean {
    return this.#ids(doc).some((i) => this.stubs.get(i)?.dates_differ === true);
  }

  /** Neither a held page nor a list of RBI's names it. */
  #citedOnly(doc: string): boolean {
    return this.#ids(doc).every((i) => {
      const s = this.stubs.get(i);
      return s !== undefined && CITED.has(s.source) && s.listed_on === null;
    });
  }

  // ---- links

  /** The links that can set the status of `node`, each with the status it sets. */
  #deciding(node: string, doc: string): [Edge, Status][] {
    const out: [Edge, Status][] = [];
    for (const id of node === doc ? [doc] : [doc, node]) {
      for (const e of this.#into.get(id) ?? []) {
        const status = STATUS_OF[e.type];
        if (status !== undefined) out.push([e, status]);
      }
    }
    if (node !== doc) {
      for (const e of this.#amending(node, doc)) {
        if (!qualifies(e) || e.audience !== null) out.push([e, "superseded"]);
      }
      for (const c of this.changes.get(node) ?? []) {
        if (c.effect !== "amended") out.push([this.edges.get(c.edge_id)!, "superseded"]);
      }
    }
    return out;
  }

  /** The amendments that name the paragraph, less those that the held wording has already and those
   * that never took effect. */
  #amending(node: string, doc: string): Edge[] {
    const wording = this.docs.get(doc)!.wording_date;
    return (this.#into.get(node) ?? []).filter(
      (e) => e.type === "AMENDS" && edgeDate(e) > wording && !this.#neverApplied(e),
    );
  }

  /** The amendments that change a part of the paragraph, each with the day it ended. */
  #inPart(node: string): [Edge, string | null][] {
    return (this.changes.get(node) ?? [])
      .filter((c) => c.effect === "amended")
      .map((c) => [this.edges.get(c.edge_id)!, c.by_ended]);
  }

  /** When the document of `id` was withdrawn, repealed or superseded, if ever. */
  endOf(id: string): string | null {
    const node = this.resolve(id);
    if (node === null) return null;
    const doc = this.#documentOf(node);
    let end = this.#ends.get(doc);
    if (end === undefined) {
      const last = this.statusOn(doc, LAST_DAY);
      end = last.status in RANK ? last.since : null;
      this.#ends.set(doc, end);
    }
    return end;
  }

  #neverApplied(e: Edge): boolean {
    const ended = this.endOf(e.src);
    return ended !== null && ended < edgeDate(e);
  }

  // ---- status

  /** What holds of `id` on the date `on`. Throws if the id names nothing. */
  statusOn(id: string, on: string, audience: string | null = null): StatusResult {
    const node = this.#node(id);
    const doc = this.#documentOf(node);
    const { start, shown } = this.startOf(doc);
    const notes: Note[] = [];
    const applied: [Edge, Status][] = [];
    const possible: string[] = [];
    for (const [e, status] of this.#deciding(node, doc)) {
      const inScope = e.audience === null || e.audience === audience;
      if (isPossible(e)) {
        if (inScope || audience === null) possible.push(e.id);
      } else if (qualifies(e)) {
        if (inScope) applied.push([e, status]);
        else if (audience === null && edgeDate(e) <= on) {
          notes.push({ kind: "audience", type: e.type, audience: e.audience! });
        }
      }
    }

    const everyPart = this.#inPart(node);
    const pending = [...applied.map(([e]) => e), ...everyPart.map(([e]) => e)]
      .filter((e) => e.effective !== null && e.effective > on && !onlyAsks(e))
      .sort(byDate)
      .map((e) => e.id);
    const part = everyPart.filter(([e]) => edgeDate(e) <= on);
    const gone = part.filter((x): x is [Edge, string] => x[1] !== null && x[1] <= on);

    let status: Status;
    let by: string[] = [];
    let since: string | null = null;
    if (start !== null && on < start) {
      status = "not_yet_effective";
    } else if (this.#twoDates(doc)) {
      status = "unknown";
      notes.push({ kind: "two_dates" });
    } else {
      const dated = applied.filter(([e, st]) => st !== "unknown" && edgeDate(e) <= on);
      const doubts = applied.filter(([e, st]) => st === "unknown" && edgeDate(e) <= on).map(([e]) => e).sort(byId);
      const rows = undated(applied.map(([e]) => e)).filter((e) => this.#askedFrom(doc, e) <= on && on < e.observed);
      if (dated.length > 0) {
        const [first, sets] = dated.reduce((a, b) =>
          (before(edgeDate(a[0]), edgeDate(b[0])) || RANK[a[1]]! - RANK[b[1]]! || byId(a[0], b[0])) <= 0 ? a : b,
        );
        [status, since, by] = [sets, edgeDate(first), [first.id]];
        if (first.effective === null) {
          notes.push({ kind: "undated", type: first.type, observed: first.observed });
        }
        const ended = dated.map(([e]) => (e.type === "AMENDS" ? this.endOf(e.src) : null));
        const known = ended.filter((d): d is string => d !== null && d <= on);
        if (known.length === dated.length) {
          [status, since, by] = ["unknown", null, dated.map(([e]) => e.id).sort()];
          notes.push({ kind: "ended", day: latest(known) });
        }
      } else if (gone.length > 0) {
        [status, by] = ["unknown", [...new Set(gone.map(([e]) => e.id))].sort()];
        notes.push({ kind: "ended", day: latest(gone.map(([, ended]) => ended)) });
      } else if (rows.length > 0 || doubts.length > 0) {
        [status, by] = ["unknown", [...new Set([...rows, ...doubts].map((e) => e.id))].sort()];
        for (const e of rows) notes.push({ kind: "undated", type: e.type, observed: e.observed });
        if (!doubts.every(onlyAsks)) notes.push({ kind: "exception" });
        if (doubts.some(ofSeveral)) notes.push({ kind: "several" });
        for (const e of doubts) if (e.type === "NEW_EDITION_OF") notes.push({ kind: "edition", by: this.docOf(e.src) });
      } else {
        const cited = this.#citedOnly(doc);
        const deemed = applied.flatMap(([e]) =>
          e.deemed_until !== null && on < e.deemed_until ? [e.deemed_until] : [],
        );
        if (cited && deemed.length === 0) {
          status = "unknown";
          notes.push({ kind: "cited" });
        } else if (start === null && (shown === null || on < shown)) {
          status = "unknown";
          notes.push({ kind: "no_start", shown });
        } else {
          [status, since] = ["in_force", start];
          if (cited) notes.push({ kind: "deemed", until: latest(deemed) });
        }
      }
    }

    const later = node === doc ? undefined : this.#data.added_later[node];
    if (later !== undefined && on < later && (status === "in_force" || status === "unknown")) {
      [status, since, by] = ["not_yet_effective", null, []];
      notes.push({ kind: "later", day: later });
    }
    const asked = (this.docs.get(doc) ?? this.stubs.get(doc))!.question_from;
    if (status === "in_force") {
      if (asked !== undefined && asked <= on) notes.push({ kind: "late_end", day: this.endOf(doc)! });
      for (const [e] of part) notes.push({ kind: "in_part", by: this.docOf(e.src), from: edgeDate(e) });
    }
    const held = this.docs.get(doc);
    if (held !== undefined && status !== "not_yet_effective") {
      const updated = this.updatedOn(doc)!;
      if (on < updated && updated > held.issued) notes.push({ kind: "wording", updated, on });
    }
    const seen = new Set<string>();
    return {
      status,
      since,
      by,
      pending,
      possible: possible.sort(),
      notes: notes.filter((n) => !seen.has(noteText(n)) && seen.add(noteText(n))),
    };
  }

  // ---- what replaced it

  /** The links by which `id` was replaced by the date `on`, from rules in force on that date. */
  successorEdges(id: string, on: string): Edge[] {
    const node = this.#node(id);
    const doc = this.#documentOf(node);
    if (this.#twoDates(doc)) return []; // nothing says which of the two circulars it was
    const edges = new Set([
      ...this.#deciding(node, doc).map(([e]) => e),
      ...this.#inPart(node).map(([e]) => e),
    ]);
    const out: [string, Edge][] = [];
    for (const e of edges) {
      if (!REPLACING.has(e.type) || !qualifies(e) || e.audience !== null || edgeDate(e) > on) continue;
      const src = this.resolve(e.src);
      if (src === null) continue;
      const by = this.#documentOf(src);
      if (this.statusOn(by, on).status === "in_force") out.push([by, e]);
    }
    return out.sort((a, b) => before(a[0], b[0]) || byId(a[1], b[1])).map(([, e]) => e);
  }

  /** The documents that replaced `id` by the date `on` and are in force on it. */
  successors(id: string, on: string): string[] {
    return [...new Set(this.successorEdges(id, on).map((e) => this.docOf(e.src)))].sort();
  }

  // ---- amendments that we could not place

  /** The amendments of a document whose effect on its text is not known, as they stand on `on`. */
  documentAmendments(id: string, on: string): AmendmentOn[] {
    const node = this.#node(id);
    const held = this.docs.has(node);
    return (this.warnings.get(node) ?? [])
      .filter((a) => held || a.ended === null || a.ended > on)
      .map((a) => ({
        ...a,
        in_effect: a.effective <= on,
        ended: a.ended !== null && a.ended <= on ? a.ended : null,
      }));
  }
}

export const paragraphId = (doc: string, n: number): string => `${doc}/${String(n).padStart(4, "0")}`;
