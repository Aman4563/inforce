// The sentences of the page: why a rule has its status, what about it is not settled, and what
// changes on a day. Every number and date in them comes from the data.
import type { Data } from "./bundle.ts";
import type { Amending, Day, Named } from "./changes.ts";
import { addDays, daysBetween, longDate, shortDate } from "./dates.ts";
import { type Relative, printedOn } from "./family.ts";
import { type Seen, changesIn, firmsText, isLate, laterOn, see } from "./look.ts";
import { type Known as Numbers, labelOf } from "./names.ts";
import { lateEndLine, questionLines } from "./reasons.ts";
import { type AmendmentOn, type Edge, type EdgeType, type Graph, type Note, edgeDate, onlyAsks } from "./status.ts";
import { type Withdrawal, biggestDay } from "./timeline.ts";

/** A piece of a sentence: words, the name of another rule that can be opened, or the name of a list
 * of rules: the first `most` that a search finds. */
export type Part = string | { id: string; text: string } | { find: string; most: number; text: string };
export type Line = Part[];

export const plain = (line: Line): string => line.map((p) => (typeof p === "string" ? p : p.text)).join("");

export const count = (n: number): string => n.toLocaleString("en-IN");
export const many = (n: number, one: string, more = `${one}s`): string => `${count(n)} ${n === 1 ? one : more}`;
export const inDays = (from: string, to: string): string => `in ${many(daysBetween(from, to), "day")}`;

function list(parts: readonly string[]): string {
  if (parts.length < 2) return parts[0] ?? "";
  return `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

type Known = Pick<Data, "graph"> & Numbers;
type Listed = Known & Pick<Data, "files">;

/** The document that a link comes from, to open if it is a rule, or one of RBI's lists by name. */
function source(data: Known, id: string): Part {
  const node = data.graph.resolve(id);
  const doc = node === null ? id : data.graph.docOf(node);
  const text = labelOf(data, doc);
  return data.docs.has(doc) || data.stubs.has(doc) ? { id: doc, text } : text;
}

const isList = (id: string): boolean => id.startsWith("rbi:list:");

const VERB: Partial<Record<EdgeType, string>> = {
  REPEALS: "repealed",
  RESCINDS_FOR: "rescinded",
  WITHDRAWN_BY: "withdrawn",
  SUPERSEDES: "replaced",
  CONSOLIDATES: "replaced",
  AMENDS: "amended",
  MAY_REPEAL: "repealed with an exception",
};
const NOUN: Partial<Record<EdgeType, string>> = {
  REPEALS: "repeal",
  RESCINDS_FOR: "rescission",
  WITHDRAWN_BY: "withdrawal",
  SUPERSEDES: "replacement",
  CONSOLIDATES: "replacement",
  AMENDS: "amendment",
  MAY_REPEAL: "repeal",
};

/** RBI's circular on storing payment data. It is in force, and is known here only because other
 * documents name it. */
const EXAMPLE = "DPSS.CO.OD No.2785/06.08.005/2017-2018";

/** Which rules in force the page lacks, with one that shows it if the files name it. */
export function missingLine(data: Pick<Data, "stubs">): Line {
  const lack = "Circulars in force that are not Master Directions are not in here";
  const one = [...data.stubs.values()].find((s) => s.ref === EXAMPLE);
  if (!one?.date) return [`${lack}.`];
  return [`${lack}, for example `, { id: one.id, text: `the one of ${one.date.slice(0, 4)} on storing payment data` }, "."];
}

/** A note of the status, in a sentence for people. */
export function noteLine(data: Known, note: Note): Line {
  switch (note.kind) {
    case "audience":
      return [`It has been ${VERB[note.type]} for ${firmsText(note.audience)} only.`];
    case "undated":
      return [
        `RBI gives no day for its ${NOUN[note.type]}. It was on RBI's list by ${longDate(note.observed)}, ` +
          "and may have ended before that.",
      ];
    case "two_dates":
      return ["RBI's documents give this number two dates, so it may be two circulars."];
    case "ended":
      return [
        `The amendment that changed it was itself withdrawn or replaced from ${longDate(note.day)}. ` +
          "What applies since is not known.",
      ];
    case "exception":
      return [
        "A later document repeals it in part, with an exception, or from a later day. Whether it still holds, or " +
          "holds in part, is for a reader of that document to judge.",
      ];
    case "several":
      return questionLines(note.kind, [], (id) => source(data, id))[0]!;
    case "edition":
      return questionLines(note.kind, [], (id) => source(data, id), note.by)[0]!;
    case "cited":
      return ["We know it only because other documents name it. We hold neither its page nor a list of RBI's that has it."];
    case "no_start":
      return [
        "We don't know when it began." + (note.shown === null ? "" : ` RBI showed it by ${longDate(note.shown)}.`),
      ];
    case "deemed":
      return [`The document that ended it says it was in force until ${longDate(note.until)}.`];
    case "later":
      return [`Added or changed later: not in force before ${longDate(note.day)}.`];
    case "late_end":
      return lateEndLine(note.day);
    case "in_part":
      return [
        "Changed in part by ", source(data, note.by),
        ` from ${longDate(note.from)}. The rest may still hold.`,
      ];
    case "wording":
      return [`RBI last updated its text on ${longDate(note.updated)}. What it said on ${longDate(note.on)} may differ.`];
  }
}

/** By which number RBI's list or notice has a rule, if by none that stands on the card. */
function listedLines(data: Listed, id: string, src: string): Line[] {
  const refs = data.files.graph.listed_as[src]?.[id] ?? [];
  if (refs.length === 0) return [];
  return [[`It stands there under ${refs.length === 1 ? "another number" : "other numbers"}: ${list(refs)}.`]];
}

/** What RBI's notice withdraws of a page of which it names only a part, once it is issued: a notification that is
 * printed there. That may be the most of the page, so no word here says how much it is. */
function partLines(data: Listed, seen: Seen): Line[] {
  return Object.entries(data.files.graph.listed_as).flatMap(([src, named]): Line[] => {
    const refs = named[seen.id];
    const day = data.docs.get(src)?.issued;
    if (refs === undefined || day === undefined || day > seen.on) return [];
    if (data.graph.endsOf(seen.id).some((e) => e.src === src)) return []; // it withdraws all of it
    return [startLine([source(data, src), ` withdraws from ${longDate(day)} the ${refs.length === 1 ? "text" : "texts"} ` +
      `that this page has as ${list(refs)}. It doesn't name the rest of the page.`])];
  });
}

/** "…names it and gives no day", for a link without a date. */
function undatedLine(data: Known, e: Edge, rest = `That was so by ${longDate(e.observed)}, and may have been earlier.`): Line {
  const says = isList(e.src) ? "names it" : `has ${VERB[e.type]} it`;
  return startLine([source(data, e.src), ` ${says} and gives no day. ${rest}`]);
}

/** "by RBI/2025-26/353.", for what ended a rule. */
function byLine(data: Known, e: Edge, stop = "."): Line {
  const printed = printedOn(data, e);
  const from = source(data, e.src);
  return printed === null
    ? ["by ", from, stop]
    : ["by a text that is printed in ", from, `, issued on ${longDate(printed)}${stop}`];
}

/** Whether a rule is one of those that a clause ends by their subject was not decided by code. */
const readingLine = (e: Edge): Line[] =>
  e.evidence?.matched_by !== "subject" ? [] : [[
    "It ends the older rules on its subject and doesn't name this one. A language model read that this is one of them, and " +
      "nobody has confirmed that yet.",
  ]];

/** The ends of a rule for some firms only, before their day and after it. */
function someLines(data: Known, seen: Seen): Line[] {
  return data.graph.endsOf(seen.id).filter((e) => e.audience !== null).flatMap((e) => {
    const day = longDate(edgeDate(e));
    const ends = e.effective === null ? `ended by ${day}` : e.effective <= seen.on ? `ended on ${day}` : `ends only on ${day}`;
    return [[`For ${firmsText(e.audience!)} it ${ends}, ${VERB[e.type]} `, ...byLine(data, e)], ...readingLine(e)];
  });
}

/** What ended a rule, and how we know. */
function endLines(data: Listed, seen: Seen, e: Edge): Line[] {
  const early = endOf(data.graph, seen.id)?.early === true;
  const since = `${longDate(seen.status.since!)}${early ? " at the latest" : ""}`;
  const out: Line[] =
    e.effective === null
      ? [undatedLine(data, e)]
      : isList(e.src)
        ? [[`${seen.label} from ${since}: it is on `, source(data, e.src), "."]]
        : [[`${seen.label} from ${since}${early ? "," : ""} `, ...byLine(data, e)]];
  if (e.type === "WITHDRAWN_BY") out.push(...listedLines(data, seen.id, e.src));
  if (e.effective !== null && e.effective === data.graph.startOf(seen.id).start) {
    out.push(["It is dated that day itself, so one of the two dates may be wrong."]);
  }
  const how = e.evidence?.matched_by;
  if (how === "date and subject") out.push(["RBI's list was matched to it by date and subject, not by its number."]);
  return [...out, ...readingLine(e)];
}

/** What leaves it open whether a rule still holds. */
function openLines(data: Listed, seen: Seen): Line[] {
  const edges = seen.status.by.map((id) => data.graph.edges.get(id)!);
  return seen.status.notes.flatMap((n): Line[] => {
    if (n.kind === "undated") {
      return edges
        .filter((e) => e.effective === null && e.observed === n.observed && e.type === n.type)
        .flatMap((e) => [undatedLine(data, e), ...listedLines(data, seen.id, e.src)]);
    }
    if (n.kind === "exception") {
      return edges
        .filter((e) => e.type === "MAY_REPEAL" && !onlyAsks(e))
        .map((e) => startLine([
          source(data, e.src),
          e.in_part ? `${unsaidPart(e)} Whether a part of it still holds is for a reader of the two texts to judge.`
            : " repeals it with an exception, or from a later day. Whether it still holds, in whole or in " +
              "part, is for a reader of that document to judge.",
        ]));
    }
    if (n.kind === "several") return questionLines(n.kind, edges, (id) => source(data, id)).map(startLine);
    return ["two_dates", "ended", "edition", "cited", "no_start"].includes(n.kind) ? [noteLine(data, n)] : [];
  });
}

/** Notes on a rule that may have ended before the day that is known. */
const ENDS_EARLY: Note["kind"][] = ["undated", "two_dates", "exception", "several", "edition", "cited"];
const mayHaveEnded = (seen: Seen): boolean =>
  isLate(seen.status) || (seen.status.status === "unknown" && seen.status.notes.some((n) => ENDS_EARLY.includes(n.kind)));

/** The day of a rule's end, and whether it may have ended before it. */
export function endOf(graph: Graph, id: string): { day: string; early: boolean } | null {
  const day = graph.endOf(id);
  return day === null ? null : { day, early: mayHaveEnded(see(graph, id, addDays(day, -1))) };
}

/** The first day on which it is open whether the rule still holds. It stays so up to its end, if that is
 * known. Null if it never is, or no more. */
export function openFrom(graph: Graph, id: string): string | null {
  const end = graph.endOf(id);
  const isOpen = (on: string) => mayHaveEnded(see(graph, id, on));
  const last = end === null ? "9999-12-31" : addDays(end, -1);
  if (!isOpen(last)) return null;
  const row = graph.docs.get(id) ?? graph.stubs.get(id);
  const asking = graph.statusOn(id, last).by.map((e) => graph.edges.get(e)!.effective);
  const days = [graph.startOf(id).start, row?.question_from, graph.undatedEnd(id)?.from, ...asking];
  return days.filter((d): d is string => d != null && d !== "" && d <= last).sort().find(isOpen) ?? null;
}

/** From when to when a rule held, in short, as for a drawing. */
export function lifeText(graph: Graph, id: string): string {
  const { start } = graph.startOf(id);
  const end = endOf(graph, id);
  if (end === null) return start === null ? "" : `from ${shortDate(start)}`;
  if (start === null) return `${end.early ? "ended by" : "until"} ${shortDate(end.day)}`;
  return `${shortDate(start)} – ${end.early ? "by " : ""}${shortDate(end.day)}`;
}

/** What is known already to end the rule on a later day, and from when before that it is not sure
 * that the rule still applied. Once it isn't, `doubts` says so, with the end, or `openLines`. */
function aheadLines(data: Known, seen: Seen): Line[] {
  const { graph } = data;
  const own = [seen.id, graph.twinOf(seen.id)];
  const ending = seen.status.pending
    .map((id) => graph.edges.get(id)!)
    .filter((e) => e.type !== "AMENDS" && e.audience === null && own.includes(graph.resolve(e.dst)));
  const may = ending.find((e) => e.type === "MAY_REPEAL");
  const end = ending.find((e) => e.type !== "MAY_REPEAL");
  const out: Line[] = [];
  if (may && (!end || may.effective! < end.effective!)) {
    out.push([
      `From ${longDate(may.effective!)} it may ${may.in_part ? "hold only in part, if at all" : "no longer hold"}: `, source(data, may.src),
      may.in_part ? " repeals it, in whole or in part." : " repeals it with an exception, or from a later day.",
    ]);
  }
  if (end && !isLate(seen.status)) {
    const same = end.effective === graph.startOf(seen.id).start;
    const day = same ? "the same day" : `${longDate(end.effective!)}${endOf(graph, seen.id)?.early ? " at the latest" : ""}`;
    const open = (data.docs.get(seen.id) ?? data.stubs.get(seen.id))?.question_from;
    const rest =
      same ? ", so one of the two dates may be wrong."
      : open !== undefined && seen.status.status === "in_force" ? `. From ${longDate(open)} on it is not sure that it still applied.`
      : ".";
    out.push(isList(end.src)
      ? [`It ends on ${day}: it is on `, source(data, end.src), rest]
      : [`It ends on ${day}, ${VERB[end.type]} `, ...byLine(data, end, rest)], ...readingLine(end));
  }
  const row = seen.status.status === "in_force" ? graph.undatedEnd(seen.id) : null;
  if (row !== null) out.push(undatedLine(data, row.by, `So from ${longDate(row.from)} on we don't know if it still applied.`));
  return out;
}

/** What a rule in the list of what replaced this one did to it, or this one to a rule in the list of
 * what it replaced: "repealed it from 4 December 2026". A repeal is not called a replacement. */
export function relativeText(r: Relative, list: "after" | "before"): string {
  const did = r.type === "REPEALS" ? "repealed" : "replaced";
  const firms = r.audience === null ? "" : `for ${firmsText(r.audience)} `;
  const day = firms + (r.day === null ? `by ${longDate(r.observed)}, RBI gives no day` : `from ${longDate(r.day)}`);
  if (list === "before") return `${did} ${day}${r.printed === null ? "" : ", by the text printed here"}`;
  return `${r.printed === null ? "" : "prints the text that "}${did} it ${day}`;
}

/** The Directions held here of a day. A search for that day finds them first. */
interface Place {
  day: string;
  n: number;
  forNbfcs: boolean;
}

type Lists = Pick<Data, "docs" | "timeline" | "files">;

function placeOf({ docs }: Lists, day: string | undefined): Place[] {
  const own = [...docs.values()].filter((d) => d.kind === "md" && d.issued === day);
  return day === undefined || own.length < 2 ? [] : [{ day, n: own.length, forNbfcs: own.every((d) => d.entity_types.includes("nbfc")) }];
}

/** The Directions of the day on which the Department of Supervision issued its own, and of the day on which RBI
 * withdrew the most circulars. */
const bothPlaces = (data: Lists): Place[] =>
  [...placeOf(data, data.files.graph.signpost?.day), ...placeOf(data, biggestDay(data.timeline)?.day)];

/** Where to look for what took the place of a rule: the Directions of the day on which RBI withdrew the most
 * circulars. If only the list of the Department of Supervision ends it, they are those of the day on which
 * that department issued its own, or of both days if nothing says to which of them it belongs. */
function placesOf(data: Known & Lists, id: string): Place[] {
  const sign = data.files.graph.signpost;
  const ends = data.graph.endsOf(id).filter((e) => e.audience === null);
  if (sign === null || ends.length === 0 || ends.some((e) => e.src !== sign.list)) return placeOf(data, biggestDay(data.timeline)?.day);
  const only = sign.only[id];
  return only === undefined ? bothPlaces(data) : placeOf(data, only);
}

const namedPlaces = (places: Place[]): Line =>
  places.flatMap(({ day, n }, i): Line => [
    i === 0 ? "" : " or ",
    { find: longDate(day), most: n, text: `the ${count(n)}${i === 0 ? " Directions" : ""} of ${longDate(day)}` },
  ]);

/** Where to look if a search finds nothing: the lists of the newest Directions. */
export function listsLine(data: Lists): Line {
  const places = bothPlaces(data);
  return places.length === 0 ? [] : ["Look through ", ...namedPlaces(places), " held here."];
}

/** The rules that have search words, so that a search finds them by their subject: how many, and which. */
export function withWords(data: Pick<Data, "docs" | "timeline" | "graph">): { rules: number; which: string } {
  const rules = [...data.docs.values()].filter((d) => d.search_words !== undefined);
  const read = data.timeline.as_of;
  const on = read ?? rules.map((d) => d.issued).sort().at(-1) ?? "";
  // the others are newer ones that had ended by then
  const [oldest] = rules.filter((d) => data.graph.statusOn(d.id, on).status !== "in_force").map((d) => d.issued).sort();
  const which = `rules that were in force ${read === null ? "when we read RBI's lists" : `on ${longDate(read)}`}` +
    (oldest === undefined ? "" : ` or issued since ${oldest.slice(0, 4)}`);
  return { rules: rules.length, which };
}

/** Not every rule can be found by its subject. This stands where one was. */
export function subjectScope(data: Pick<Data, "docs" | "timeline" | "graph">): string {
  const { rules, which } = withWords(data);
  return `By subject a search finds only ${which}: ${count(rules)} of those held here.`;
}

/** Why a search may find nothing although the rule is here: most rules have no title in these files. */
export function untitledText(rules: number): string {
  if (rules === 0) return "";
  return `${many(rules, "rule")} ${rules === 1 ? "has" : "have"} no title here. ${rules === 1 ? "It" : "They"} can be found by number or date. `;
}

/** Above what a search found: how many, and how many of them by their subject only, with the `scope` of that.
 * `later` says if RBI issued all of them after the date, and `part` if none has more than a part of what was typed. */
export function foundText(total: number, bySubject: number, scope: string, later: string | null = null, part = false): string {
  const its = bySubject === 1 ? "its subject" : "their subject";
  const how = bySubject === 0 ? "" : bySubject === total ? ` by ${its}` : `, ${count(bySubject)} of them by ${its}`;
  const found = part ? `Nothing here has all of that. ${many(total, "rule")} ${total === 1 ? "has" : "have"} a part of it as ${its}.`
    : `${many(total, "rule")} found${how}.`;
  return [found, later, bySubject === 0 ? null : scope].filter((s) => s !== null).join(" ");
}

/** What RBI says of a circular on a list of circulars "or part thereof repealed". */
const unsaidPart = (e: Edge): string =>
  ` repeals it from ${longDate(edgeDate(e))}, in whole or in part: RBI's list doesn't say which.`;

/** What stands under "What replaced it" if nothing is known to have done so. */
export function nothingLine(data: Known & Pick<Data, "timeline" | "files">, seen: Seen, edition: string | null): Line {
  if (seen.status.possible.length > 0) return ["Nothing that anyone has confirmed. What may have is named above."];
  if (edition !== null) return ["RBI doesn't say. A later edition of it exists: ", source(data, edition), "."];
  if (data.graph.endOf(seen.id) === null) {
    const [repeal] = data.graph.heldBackRepeals(seen.id);
    if (repeal !== undefined) {
      return startLine([source(data, repeal.src), repeal.in_part ? unsaidPart(repeal) : " repeals it, with an exception or from a later day."]);
    }
    const parts = [
      ...data.graph.partEnds(seen.id).map((e) => startLine([source(data, e.src), ` repeals ${partText(e.ends!)} of it from ${longDate(edgeDate(e))}.`])),
      ...(data.files.graph.taken_in_part[seen.id] ?? []).map((id) => {
        const by = data.docs.get(id)!; // only a page that is held can say so
        return startLine([source(data, id), ` takes in a part of it from ${longDate(by.effective ?? by.issued)}.`]);
      }),
    ];
    if (parts.length === 0) return ["Nothing, as far as we know."];
    return ["Nothing that replaces all of it, as far as we know.", ...parts.flatMap((line) => [" ", ...line])];
  }
  const known = "We don't know which rule took its place. That doesn't mean there is none";
  const places = placesOf(data, seen.id);
  if (places.length === 0) return [`${known}.`];
  return [
    `${known}: ${places.every((p) => p.forNbfcs) ? "for NBFCs, " : ""}look for its subject among `, ...namedPlaces(places).slice(1),
    " held here." + (places.length === 1 ? "" : " The first are by the Department of Supervision, on whose list it is."),
  ];
}

/** Above a list of rules of which none applied yet on the date, as RBI issued all of them later. */
export function laterLine(data: Known, ids: readonly string[], on: string): string | null {
  const days = ids.map((id) => data.graph.issuedOn(id)).filter((d) => d !== null).sort();
  const [first, last] = [days[0], days.at(-1)];
  if (first === undefined || last === undefined || days.length < ids.length || first <= on) return null;
  if (ids.some((id) => see(data.graph, id, on).look !== "later")) return null;
  const when = first === last ? `on ${longDate(first)}` : `from ${longDate(first)} on`;
  const [these, none, show] = ids.length === 1 ? ["it", "it did not apply", "It shows"] : ["these", "none of them applied", "They show"];
  return `RBI issued ${these} only ${when}, so ${none} on ${longDate(on)}. ${show} what came later on a subject, not what held then.`;
}

/** Notes after which nothing on the card says where to read on. An edition and an exception name the
 * later document. */
const NO_LEAD: Note["kind"][] = ["undated", "two_dates", "several", "cited"];

/** What to do next with a rule that may not have begun, or may have lapsed, or null if the card names what
 * to read. */
export function stepLine(data: Known, seen: Seen): string | null {
  const { status, look } = seen;
  if (look === "doubt" && isUnread(data, seen.id) && data.graph.mayBeginLater(seen.id, seen.on)) {
    return "Look up its own text at RBI: it should say from when it applies.";
  }
  const lost = isLate(status) || (look === "unknown" && status.notes.some((n) => NO_LEAD.includes(n.kind)));
  return lost ? "Look for newer Directions on the subject from before this date. If none is here, ask RBI." : null;
}

/** The page of a rule known by its number, or of its other address, was not read by us. */
const isUnread = (data: Known, id: string): boolean =>
  !data.docs.has(id) && !data.docs.has(data.graph.twinOf(id) ?? "");

/** When a rule began, as far as we know, and what leaves that open. `first`: nothing stands before it. */
function beganLines(data: Known, seen: Seen, first: boolean): Line[] {
  const { graph } = data;
  const { look, status, id } = seen;
  const { start, shown } = graph.startOf(id);
  const issued = graph.issuedOn(id);
  const row = data.docs.get(id) ?? data.docs.get(graph.twinOf(id) ?? "") ?? data.stubs.get(id)!;
  const ahead = look === "later";
  const may = `it may ${ahead ? "begin" : "have begun"} later`;
  const holds = look !== "off" && status.status !== "unknown";
  const since = ahead ? "Begins on" : !holds || isLate(status) ? "It began on" : "In force since";
  const from = issued === null ? "" : `${first ? "Issued" : "It was issued"} on ${longDate(issued)}.`;
  const { along } = data.docs.get(id)?.early ?? {};
  const early: Line[] =
    !ahead || data.docs.get(id)?.early === undefined ? []
    : along === undefined ? [[`From its issue on ${longDate(issued!)} a firm can choose to begin earlier, with all of it at once.`]]
    : [["If a firm begins earlier with ", source(data, along), ", this begins for it on the same day."]];
  if (row.begins?.with !== undefined) {
    return [[`${from} It begins with ${row.begins.with} that is not in here, so ${may}.`]];
  }
  if (!isUnread(data, id)) {
    if (!holds) return [];
    const late = issued !== null && start! < issued ? ` It ${ahead ? "is" : "was"} issued only on ${longDate(issued)}.` : "";
    return [[`${since} ${longDate(start!)}.${late}`], ...early];
  }
  const unread = "We haven't read its own page.";
  if (issued === null) return holds ? [noteLine(data, { kind: "no_start", shown }), [unread]] : [];
  if (row.begins?.by !== undefined) {
    return [[`${since} ${longDate(start!)}, as `, source(data, row.begins.by), " says."], [`${from} ${unread}`]];
  }
  if (row.later !== undefined) return [[`${from} ${unread}`]];
  if (status.notes.some((n) => n.kind === "two_dates")) return [];
  return [[`${from} We haven't read its page, so ${may}.`]];
}

/** When RBI updated the text, if what it said on the date may differ, or if nothing here says what
 * changed. `updates` are the days of which that is so, in order. */
function textLines(data: Known, seen: Seen, updates: readonly string[]): Line[] {
  const note = seen.status.notes.find((n) => n.kind === "wording");
  const own = updates.at(-1);
  if (own === undefined) return note ? [noteLine(data, note)] : [];
  const last = own === data.graph.updatedOn(seen.id);
  return [
    [
      `RBI ${last ? "last " : ""}updated this text on ${longDate(own)}. What changed isn't known here` +
        (note && note.on < own ? `, so what it said on ${longDate(note.on)} may differ.` : "."),
    ],
    ...(note && !last ? [noteLine(data, note)] : []), // of the last one, an amendment is known
  ];
}

/** How many of the pages held here give a text that isn't on them, or nothing if none does. */
export function coversText(data: Pick<Data, "docs">): string {
  const docs = [...data.docs.values()];
  const covers = docs.filter((d) => d.cover).length, letters = docs.filter((d) => d.encloses).length;
  const notes = `${many(covers, "page")} of these ${covers === 1 ? "is" : "are"} only a cover note: the text that ` +
    `${covers === 1 ? "it announces or encloses is" : "they announce or enclose is"} in a separate file, which is not in here. `;
  const more = `${covers > 0 ? `${count(letters)} more` : `${many(letters, "page")} of these`} ${letters === 1 ? "says" : "say"} what changes, ` +
    `but the notifications that ${letters === 1 ? "it encloses" : "they enclose"} are not in here. `;
  return (covers === 0 ? "" : notes) + (letters === 0 ? "" : more);
}

/** Of a page that is not the rule itself. */
const COVER = "RBI's page is only a cover note. The text that it announces or encloses is in a separate file, which is not in here: a program has read the page alone.";

/** Of a page that is the rule, or most of it. */
const LETTER = "RBI's page says what changes. The notifications that it encloses are not in here.";

/** Why a rule has its status, and until when. The first line is the main reason. `updates` are the
 * days on which RBI changed its text and nothing here says how. */
export function why(data: Listed, seen: Seen, updates: readonly string[] = []): Line[] {
  const { graph } = data;
  const { status, look } = seen;
  const notes = (...kinds: Note["kind"][]) =>
    status.notes.filter((n) => kinds.includes(n.kind)).map((n) => noteLine(data, n));
  const main =
    look === "off" ? endLines(data, seen, graph.edges.get(status.by[0]!)!)
    : status.status === "unknown" ? openLines(data, seen)
    : [];
  const lines = [...main, ...partLines(data, seen), ...beganLines(data, seen, main.length === 0), ...(main.length === 0 ? notes("deemed") : [])];
  const some = someLines(data, seen);
  const before = main.length > 0; // the surest of what is known comes first
  return [
    ...(before ? some : []), ...lines, ...(look === "off" ? [] : aheadLines(data, seen)), ...(before ? [] : some),
    ...textLines(data, seen, updates),
    ...(data.docs.get(seen.id)?.cover ? [[COVER]] : []), ...(data.docs.get(seen.id)?.encloses ? [[LETTER]] : []),
  ];
}

/** On a later date than RBI's site was read: that it was. A rule that has ended needs it not. */
export function readLine(data: Pick<Data, "timeline">, seen: Seen, on: string): Line | null {
  const read = data.timeline.as_of;
  if (read === null || on <= read || seen.look === "off") return null;
  return [`This is what RBI's site said on ${longDate(read)}. What it has published since is not in here.`];
}

function unplacedLine(data: Known, a: AmendmentOn): Line {
  const by = source(data, a.by);
  const from = longDate(a.effective);
  switch (a.why) {
    case "paragraphs": {
      if (a.names === null) return [by, ` changes it from ${from}, in paragraphs that we could not identify.`];
      const ends = a.edge_id !== null && data.graph.edges.get(a.edge_id)?.ends !== undefined;
      return [by, ` ${ends ? "ends" : "changes"} ${a.names} from ${from}. We don't hold that text.`];
    }
    case "annex":
      return [by, ` changes ${a.names} from ${from}. We don't hold that annex.`];
    case "page":
      return [
        `RBI lists an amendment to it of ${from}, `, by,
        ". We have not read that page, so what it changes, and from when, is not known.",
      ];
    case "target":
      return [by, ` of ${from} may amend it. Which document it amends is not settled.`];
    case "wording":
      return [by, ` amends it from ${from}, and no note on RBI's page says so. Its text may not have the change.`];
    case "date":
      return [by, ` amends it. From which day is not certain: ${from} or later.`];
  }
}

/** What an unconfirmed link says that another document may have done. */
function mayLine(data: Known, e: Edge): Line {
  return [
    source(data, e.src),
    ` may have ${VERB[e.type]} it from ${longDate(edgeDate(e))}. Nobody has confirmed this link.`,
  ];
}

/** What about a rule in force is changed or not settled on the date, one line for each. */
export function doubts(data: Data | (Known & Pick<Data, "files">), seen: Seen, on: string): Line[] {
  if (seen.look === "off" || seen.look === "later") return [];
  const { graph } = data;
  const groups = new Map<string, { by: string; from: string; ended: string | null; named: Map<string, Named> }>();
  for (const c of changesIn(graph, seen.id)) {
    if (c.effective > on) continue;
    const key = `${c.effective} ${c.by}`;
    const g = groups.get(key) ?? { by: c.by, from: c.effective, ended: c.by_ended, named: new Map() };
    groups.set(key, g);
    if (c.para_id === c.named || !g.named.has(c.named)) {
      const effect = c.para_id === c.named ? c.effect : "amended";
      g.named.set(c.named, { para: c.named, number: paragraphNumber(data, c.named), effect });
    }
  }
  const out: Line[] = [];
  if (graph.mayBeginLater(seen.id, on)) {
    const [begun, end] = [graph.begunBy(graph.issuedOn(seen.id)!), graph.endOf(seen.id)];
    out.push([
      `It may not have begun yet: rules that we have read began up to ${many(data.files.graph.wait.days, "day")} after their issue.` +
        (end === null || begun < end ? ` From ${longDate(begun)} on we take it as begun.` : ""),
    ]);
  }
  for (const n of seen.status.notes) {
    if (n.kind === "late_end") out.push(lateEndLine(n.day, source(data, graph.edges.get(graph.statusOn(seen.id, n.day).by[0]!)!.src)));
  }
  for (const { group, part, from, by } of laterOn(graph, seen.id, on)) {
    const what = group !== undefined ? `Not for everyone yet: ${group}` : `Not all of it yet: ${part}`;
    out.push([`${what} from ${longDate(from)}`, ...(by === undefined ? ["."] : [", as ", source(data, by), " says."])]);
  }
  /** The amendments of which some paragraphs are known, and others are not. */
  const inPart = new Set<string>();
  for (const a of graph.documentAmendments(seen.id, on)) {
    if (!a.in_effect) continue;
    const key = `${a.effective} ${a.by}`;
    if (a.why === "paragraphs" && a.names === null && groups.has(key)) {
      inPart.add(key);
      continue;
    }
    out.push(unplacedLine(data, a));
    if (a.ended !== null) {
      out.push([source(data, a.by), ` itself ended on ${longDate(a.ended)}. What applies since is not known.`]);
    }
  }
  for (const id of seen.status.possible) {
    const e = graph.edges.get(id)!;
    if (edgeDate(e) <= on) out.push(mayLine(data, e));
  }
  for (const [key, g] of [...groups].sort(([a], [b]) => (a < b ? -1 : 1))) {
    const named = [...g.named.values()].sort((a, b) => (a.para < b.para ? -1 : 1));
    const text = amendingText({ by: g.by, named, adds: false, unplaced: null, over: false });
    const others = inPart.has(key) ? ", and changes others that we could not identify" : "";
    out.push([`From ${longDate(g.from)}, `, source(data, g.by), ` ${text}${others}.`]);
    if (g.ended !== null && g.ended <= on) {
      out.push([source(data, g.by), ` itself ended on ${longDate(g.ended)}. What applies to them since is not known.`]);
    }
  }
  return out.map(startLine);
}

/** A line begins with a capital, also where a name such as "a circular of …" comes first. */
function startLine(line: Line): Line {
  const [first, ...rest] = line;
  if (typeof first !== "string") return line;
  return [first.charAt(0).toUpperCase() + first.slice(1), ...rest];
}

export function paragraphNumber(data: Pick<Data, "files">, para: string): string | null {
  const at = para.lastIndexOf("/");
  return data.files.graph.paragraphs[para.slice(0, at)]?.numbers[Number(para.slice(at + 1)) - 1] ?? null;
}

/** "paragraphs 5 to 7, 98 and 101": three or more in a row are given by the first and last. */
export function paragraphsText(numbers: readonly (string | null)[]): string {
  const own = numbers.filter((n) => n !== null);
  const runs: string[][] = [];
  for (const n of own) {
    const run = runs.at(-1);
    if (run && /^\d+$/.test(n) && Number(run.at(-1)) + 1 === Number(n)) run.push(n);
    else runs.push([n]);
  }
  const said = runs.flatMap((r) => (r.length >= 3 ? [`${r[0]} to ${r.at(-1)}`] : r));
  const without = numbers.length - own.length;
  return list([
    ...(own.length > 0 ? [`paragraph${own.length > 1 ? "s" : ""} ${list(said)}`] : []),
    ...(without === 0 ? [] : [without === 1 ? "a passage without a number" : `${count(without)} passages without a number`]),
  ]);
}

/** The part that a list names, "para 5 and 6", in the words of the other lines: "paragraphs 5 and 6". */
const partText = (part: string): string =>
  part.replace(/\bparas?(?= (\d+)(,| and \d| to \d)?)/i, (_, _number, more) => (more === undefined ? "paragraph" : "paragraphs"));

/** What an amendment does: "replaces paragraphs 26 and 27, and adds new text". */
export function amendingText(a: Amending): string {
  if (a.over) return "itself ends, and what applies since to what it changed is not known";
  const verbs = [["amended", "changes"], ["replaced", "replaces"], ["deleted", "deletes"]] as const;
  const parts = verbs.flatMap(([effect, verb]) => {
    const own = a.named.filter((n) => n.effect === effect).map((n) => n.number);
    return own.length > 0 ? [`${verb} ${paragraphsText(own)}`] : [];
  });
  if (a.ends !== undefined) parts.push(`ends ${partText(a.ends)}`);
  else if (a.unplaced !== null) {
    parts.push(a.unplaced.names === null ? "changes something we could not identify" : `changes ${a.unplaced.names}`);
  }
  if (a.adds) parts.push("adds new text");
  return parts.length > 0 ? list(parts) : "amends it, we can't say where";
}

/** How many paragraphs a day's amendments name. */
export const paragraphsOn = (day: Day): number =>
  new Set(day.changed.flatMap((c) => c.by.flatMap((a) => a.named.map((n) => n.para)))).size;

/** How many circulars RBI withdrew on a day: its own number, if the files have it. Ours may be too
 * small, as those on one page count once in it, so "at least" has to stand before that. */
export function withdrawal({ circulars, rbi_count }: Omit<Withdrawal, "day">): { n: number; least: boolean } {
  return { n: rbi_count ?? circulars, least: rbi_count == null };
}

/** What a notice withdrew, by day. If it gives a number, that is of all its days. */
export function withdrewLine(days: readonly Withdrawal[]): Line {
  const own = days.reduce((sum, w) => sum + (w.rbi_count ?? 0), 0);
  const ours = days.reduce((sum, w) => sum + w.circulars, 0);
  const least = (n: number, i: number) => `at least ${i === 0 ? many(n, "circular") : count(n)}`;
  const parts = list(days.map((w, i) => `${own === 0 ? least(w.circulars, i) : count(w.circulars)} from ${longDate(w.day)}`));
  const here = own === ours ? "" : `, which are ${count(ours)} here, as those on one page count once`;
  const all = own === 0 ? "" : `${many(own, "circular")} by RBI's own count${here}: `;
  return [`It withdrew ${all}${parts}. It does not say which rule took the place of which.`];
}

/** Why the chart may count fewer than RBI. */
export function apartLine(days: readonly Withdrawal[]): string {
  const others = days.filter((w) => w.rbi_count != null && w.rbi_count !== w.circulars)
    .map((w) => ` RBI's notice of ${longDate(w.day)} counts ${count(w.rbi_count!)}, and here ${count(w.circulars)} end on that day.`);
  return `Circulars on one page count once.${others.join("")}`;
}

/** Why so many rules are not certain on a past date, for beside the key. */
export function pastLine(timeline: Data["timeline"]): string {
  const big = biggestDay(timeline);
  const why = "On past dates much stays open, as RBI often doesn't say when a rule stopped applying";
  if (big === null) return `${why}.`;
  const { n, least } = withdrawal(big);
  return `${why}: on ${longDate(big.day)} it withdrew ${least ? "at least " : ""}${many(n, "circular")} at once, some of them obsolete by then.`;
}

/** What changes on a day, in a few short sentences. */
export function dayLines(day: Day): Line[] {
  const out: string[] = [];
  if (day.withdrawn > 0) {
    const { n, least } = withdrawal({ circulars: day.withdrawn, rbi_count: day.rbi_count });
    const both = n === day.withdrawn ? "" : ` by its own count, and ${count(day.withdrawn)} by ours`;
    out.push(`RBI withdraws ${least ? "at least " : ""}${many(n, "circular")}${both}.`);
  }
  // each amended rule counts once, by the most that is known of its amendments
  const rules = { named: 0, adds: 0, less: 0, other: 0 };
  const uncertain = new Set(day.unsettled);
  for (const { doc, by } of day.changed) {
    if (by.some((a) => a.named.length > 0)) rules.named++;
    else if (by.every((a) => a.adds)) rules.adds++;
    else if (by.every((a) => a.over)) uncertain.add(doc);
    else if (by.every((a) => a.ends !== undefined)) rules.less++;
    else rules.other++;
  }
  const inParagraphs = `in ${many(paragraphsOn(day), "paragraph")}`;
  const held = [
    [day.begin.length, "begins", "begin"],
    [day.end.length, "ends", "end"],
    [day.wider.length, "applies more widely", "apply more widely"],
    [uncertain.size, "becomes uncertain", "become uncertain"],
    [rules.named, `changes ${inParagraphs}`, `change ${inParagraphs}`],
    [rules.adds, "gets new text", "get new text"],
    [rules.less, "loses a part", "lose a part"],
    [rules.other, "changes, we can't say where", "change, we can't say where"],
  ] as const;
  const parts = held.filter(([n]) => n > 0).map(([n, one, more]) => `${count(n)} ${n === 1 ? one : more}`);
  if (parts.length > 0) out.push(`Of the rules held here, ${list(parts)}.`);
  if (day.updated.length > 0) {
    const text = parts.length > 0 ? `also updates the text of ${count(day.updated.length)}` : `updates the text of ${many(day.updated.length, "rule")} held here`;
    out.push(`RBI ${text}: what changed isn't known.`);
  }
  if (day.endOthers.length > 0) {
    out.push(`${count(day.endOthers.length)} known by number ${day.endOthers.length === 1 ? "ends" : "end"}.`);
  }
  if (day.undated > 0) {
    const held = day.past.length;
    out.push(`RBI's site, read on this day, names ${many(day.undated, "circular")} as ended, but not when.`);
    if (held > 0) out.push(`${count(held)} ${held === 1 ? "is" : "are"} held here.`);
  }
  return (out.length > 0 ? out : ["Nothing that we know of changes on this day."]).map((s) => [s]);
}
