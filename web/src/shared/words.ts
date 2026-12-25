// The sentences of the page: why a rule has its status, what about it is not settled, and what
// changes on a day. Every number and date in them comes from the data.
import type { Data } from "./bundle.ts";
import type { Amending, Day, Named } from "./changes.ts";
import { addDays, daysBetween, longDate, shortDate } from "./dates.ts";
import { type Seen, changesIn, see } from "./look.ts";
import { labelOf } from "./names.ts";
import { isQuestion, questionLines } from "./reasons.ts";
import { type AmendmentOn, type Edge, type EdgeType, type Graph, type Note, edgeDate, onlyAsks } from "./status.ts";

/** A piece of a sentence: words, or the name of another rule that can be opened. */
export type Part = string | { id: string; text: string };
export type Line = Part[];

export const plain = (line: Line): string => line.map((p) => (typeof p === "string" ? p : p.text)).join("");

export const count = (n: number): string => n.toLocaleString("en-IN");
export const many = (n: number, one: string, more = `${one}s`): string => `${count(n)} ${n === 1 ? one : more}`;
export const inDays = (from: string, to: string): string => `in ${many(daysBetween(from, to), "day")}`;

function list(parts: readonly string[]): string {
  if (parts.length < 2) return parts[0] ?? "";
  return `${parts.slice(0, -1).join(", ")} and ${parts.at(-1)}`;
}

type Known = Pick<Data, "docs" | "stubs" | "graph">;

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

/** A note of the status, in a sentence for people. */
export function noteLine(data: Known, note: Note): Line {
  switch (note.kind) {
    case "audience":
      return [`It has been ${VERB[note.type]} for ${note.audience} only.`];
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
        "A later document repeals it with an exception, or from a later day. Whether it still holds, or " +
          "holds in part, is for a reader of that document to judge.",
      ];
    case "several":
      return questionLines(note.kind, [], () => "")[0]!;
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
    case "in_part":
      return [
        "Changed in part by ", source(data, note.by),
        ` from ${longDate(note.from)}. The rest may still hold.`,
      ];
    case "wording":
      return [`RBI last updated its text on ${longDate(note.updated)}. What it said on ${longDate(note.on)} may differ.`];
  }
}

/** "…names it and gives no day", for a link without a date. */
function undatedLine(data: Known, e: Edge): Line {
  const says = isList(e.src) ? "names it" : `has ${VERB[e.type]} it`;
  return startLine([
    source(data, e.src), ` ${says} and gives no day. That was so by ${longDate(e.observed)}, and may have been earlier.`,
  ]);
}

/** What ended a rule, and how we know. */
function endLines(data: Known, seen: Seen, e: Edge): Line[] {
  const since = longDate(seen.status.since!);
  const from = source(data, e.src);
  const out: Line[] =
    e.effective === null
      ? [undatedLine(data, e)]
      : isList(e.src)
        ? [[`${seen.label} from ${since}: it is on `, from, "."]]
        : [[`${seen.label} from ${since} by `, from, "."]];
  if (e.effective !== null && e.effective === data.graph.startOf(seen.id).start) {
    out.push(["It is dated that day itself, so one of the two dates may be wrong."]);
  }
  const row = e as Edge & { evidence?: { matched_by: string | null } };
  if (row.evidence?.matched_by === "date and subject") {
    out.push(["RBI's list was matched to it by date and subject, not by its number."]);
  }
  return out;
}

/** What leaves it open whether a rule still holds. */
function openLines(data: Known, seen: Seen): Line[] {
  const edges = seen.status.by.map((id) => data.graph.edges.get(id)!);
  return seen.status.notes.flatMap((n): Line[] => {
    if (n.kind === "undated") {
      return edges.filter((e) => e.effective === null && e.observed === n.observed && e.type === n.type).map((e) => undatedLine(data, e));
    }
    if (n.kind === "exception") {
      return edges
        .filter((e) => e.type === "MAY_REPEAL" && !onlyAsks(e))
        .map((e) => startLine([
          source(data, e.src),
          " repeals it with an exception, or from a later day. Whether it still holds, in whole or in " +
            "part, is for a reader of that document to judge.",
        ]));
    }
    if (isQuestion(n.kind)) return questionLines(n.kind, edges, (id) => source(data, id));
    return ["two_dates", "ended", "cited", "no_start"].includes(n.kind) ? [noteLine(data, n)] : [];
  });
}

/** Notes on a rule that may have ended before the day that is known. */
const ENDS_EARLY: Note["kind"][] = ["undated", "two_dates", "exception", "several", "cited"];
const mayHaveEnded = (seen: Seen): boolean => seen.look === "unknown" && seen.status.notes.some((n) => ENDS_EARLY.includes(n.kind));

/** The day of a rule's end, and whether it may have ended before it. */
export function endOf(graph: Graph, id: string): { day: string; early: boolean } | null {
  const day = graph.endOf(id);
  return day === null ? null : { day, early: mayHaveEnded(see(graph, id, addDays(day, -1))) };
}

/** From when to when a rule held, in short, as for a drawing. */
export function lifeText(graph: Graph, id: string): string {
  const { start } = graph.startOf(id);
  const end = endOf(graph, id);
  if (end === null) return start === null ? "" : `from ${shortDate(start)}`;
  if (start === null) return `${end.early ? "ended by" : "until"} ${shortDate(end.day)}`;
  return `${shortDate(start)} – ${end.early ? "by " : ""}${shortDate(end.day)}`;
}

/** What is known already to end the rule on a later day. */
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
      `From ${longDate(may.effective!)} it may no longer hold: `, source(data, may.src),
      " repeals it with an exception, or from a later day.",
    ]);
  }
  if (end) {
    const from = source(data, end.src);
    const same = end.effective === graph.startOf(seen.id).start;
    const day = same ? "the same day" : `${longDate(end.effective!)}${mayHaveEnded(seen) ? " at the latest" : ""}`;
    const rest = same ? ", so one of the two dates may be wrong." : ".";
    out.push(isList(end.src) ? [`It ends on ${day}: it is on `, from, rest] : [`It ends on ${day}, ${VERB[end.type]} by `, from, rest]);
  }
  return out;
}

/** Why a rule has its status, and until when. The first line is the main reason. */
export function why(data: Known, seen: Seen): Line[] {
  const { graph } = data;
  const { status, look } = seen;
  const notes = (...kinds: Note["kind"][]) =>
    status.notes.filter((n) => kinds.includes(n.kind)).map((n) => noteLine(data, n));
  const { start, shown } = graph.startOf(seen.id);
  let lines: Line[];
  if (look === "later") {
    lines = [[`Begins on ${longDate(start!)}.`]];
  } else if (look === "off") {
    lines = endLines(data, seen, graph.edges.get(status.by[0]!)!);
  } else if (look === "unknown") {
    lines = openLines(data, seen);
  } else {
    lines = [
      start !== null ? [`In force since ${longDate(start)}.`] : noteLine(data, { kind: "no_start", shown }),
      ...(data.docs.has(seen.id)
        ? []
        : [["The date is the one that RBI's documents give for it. We have not read its own page."]]),
      ...notes("deemed"),
    ];
  }
  return [...lines, ...(look === "off" ? [] : aheadLines(data, seen)), ...notes("audience", "wording")];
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
    case "paragraphs":
      return a.names === null
        ? [by, ` changes it from ${from}, in paragraphs that we could not identify.`]
        : [by, ` changes ${a.names} from ${from}. We don't hold that text.`];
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

/** What an amendment does: "replaces paragraphs 26 and 27, and adds new text". */
export function amendingText(a: Amending): string {
  if (a.over) return "itself ends, and what applies since to what it changed is not known";
  const verbs = [["amended", "changes"], ["replaced", "replaces"], ["deleted", "deletes"]] as const;
  const parts = verbs.flatMap(([effect, verb]) => {
    const own = a.named.filter((n) => n.effect === effect).map((n) => n.number);
    return own.length > 0 ? [`${verb} ${paragraphsText(own)}`] : [];
  });
  if (a.unplaced !== null) {
    parts.push(a.unplaced.names === null ? "changes something we could not identify" : `changes ${a.unplaced.names}`);
  }
  if (a.adds) parts.push("adds new text");
  return parts.length > 0 ? list(parts) : "amends it, we can't say where";
}

/** How many paragraphs a day's amendments name. */
export const paragraphsOn = (day: Day): number =>
  new Set(day.changed.flatMap((c) => c.by.flatMap((a) => a.named.map((n) => n.para)))).size;

/** What changes on a day, in a few short sentences. */
export function dayLines(day: Day): Line[] {
  const out: string[] = [];
  if (day.withdrawn > 0) {
    out.push(`RBI withdraws ${many(day.withdrawn, "circular")}.`);
  }
  // each amended rule counts once, by the most that is known of its amendments
  const rules = { named: 0, adds: 0, other: 0 };
  const uncertain = new Set(day.unsettled);
  for (const { doc, by } of day.changed) {
    if (by.some((a) => a.named.length > 0)) rules.named++;
    else if (by.every((a) => a.adds)) rules.adds++;
    else if (by.every((a) => a.over)) uncertain.add(doc);
    else rules.other++;
  }
  const inParagraphs = `in ${many(paragraphsOn(day), "paragraph")}`;
  const held = [
    [day.begin.length, "begins", "begin"],
    [day.end.length, "ends", "end"],
    [uncertain.size, "becomes uncertain", "become uncertain"],
    [rules.named, `changes ${inParagraphs}`, `change ${inParagraphs}`],
    [rules.adds, "gets new text", "get new text"],
    [rules.other, "changes, we can't say where", "change, we can't say where"],
  ] as const;
  const parts = held.filter(([n]) => n > 0).map(([n, one, more]) => `${count(n)} ${n === 1 ? one : more}`);
  if (parts.length > 0) out.push(`Of the rules held here, ${list(parts)}.`);
  if (day.endOthers.length > 0) {
    out.push(`${count(day.endOthers.length)} known by number ${day.endOthers.length === 1 ? "ends" : "end"}.`);
  }
  const [past, others] = [day.past.length, day.pastOthers.length];
  if (past + others > 0) {
    const rules =
      past === 0 ? `${many(others, "rule")} known by number`
      : `${many(past, "rule")} held here${others > 0 ? ` and ${many(others, "other")}` : ""}`;
    out.push(`RBI's site, read on this day, names ${rules} as ended, but not when.`);
  }
  return (out.length > 0 ? out : ["Nothing that we know of changes on this day."]).map((s) => [s]);
}
