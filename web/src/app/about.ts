// What the page knows and what it doesn't, and how it was checked, with the numbers of its data.
import type { Data } from "../shared/bundle.ts";
import type { Changes } from "../shared/changes.ts";
import { daysBetween, longDate } from "../shared/dates.ts";
import { biggestDay } from "../shared/timeline.ts";
import { type Line, count, coversText, many, missingLine, withWords } from "../shared/words.ts";
import { fold, h, line, more } from "./dom.ts";

export function about(root: HTMLElement, data: Data, changes: Changes, open: (id: string) => void): void {
  const { counts, timeline } = data;
  const { wait } = data.files.graph;
  // the longest time that some firms, or a part of a rule held here, got after its issue
  const longest = Math.max(0, ...[...data.docs.values()].flatMap(({ issued, later = [] }) => later.map((l) => daysBetween(issued, l.from))));
  const read = timeline.as_of === null ? "" : ` on ${longDate(timeline.as_of)}`;
  const left = counts.stubs_left_out ?? 0;
  const bare = [...data.stubs.values()].filter((s) => s.ref === null).length;
  const held = [...data.docs.keys()];
  const doubtful = held.filter((id) => (data.graph.warnings.get(id) ?? []).length > 0).length;
  const updated = held.filter((id) => changes.updated(id).length > 0).length;
  const edges = [...data.graph.edges.values()];
  const earlier = new Set(edges.filter((e) => e.type === "NEW_EDITION_OF" && data.docs.has(e.dst)).map((e) => e.dst)).size;
  const late = held.filter((id) => data.docs.get(id)!.question_from !== undefined).length;
  const undated = [...held, ...data.stubs.keys()].filter((id) => data.graph.undatedEnd(id) !== null).length;
  // what a language model read, as code can't: ends that name a subject only, and first days
  const ends = new Set(edges.filter((e) => e.evidence?.matched_by === "subject").map((e) => e.dst)).size;
  const begin = [...data.docs.values(), ...data.stubs.values()].filter((r) => r.begins !== undefined || r.later !== undefined || "early" in r).length;
  const readings = [
    ends === 0 ? "" : `when ${many(ends, "rule")} ended, as RBI's text names only ${ends === 1 ? "its" : "their"} subject`,
    begin === 0 ? "" : `how ${begin === 1 ? "1 rule begins" : `${count(begin)} rules begin`}, for whom or in what part`,
  ].filter((r) => r !== "");
  const big = biggestDay(timeline);
  const part = (title: string, ...text: Line) => h("section", {}, h("h3", {}, title), h("p", {}, ...line(text, open)));
  // what is no doubt can wait until somebody asks
  const folded = (title: string, point: string, rest: string) => {
    const own = part(title, point);
    own.append(fold(more(title), h("p", {}, rest)));
    return own;
  };
  const unsure = part(
    "Where it is not sure",
    `A program read these pages, not a lawyer. ${many(doubtful, "page")} held here ${doubtful === 1 ? "has" : "have"} an amendment that it ` +
      "could not place. Such a rule has a sign of its own from the day of the amendment, and says what is open. " +
      `RBI has updated ${many(updated, "page")} held here on a day for which we found no amendment, and their cards say so.` +
      (earlier === 0 ? "" : ` ${many(earlier, "page")} held here ${earlier === 1 ? "is an earlier edition" : "are earlier editions"} of a ` +
        "yearly text. RBI doesn't say when an edition stopped applying, so it has a sign of its own from the day of the next one " +
        "until RBI withdrew it.") +
      (undated === 0 ? "" : ` Of ${many(undated, "rule")} we know that RBI ended ${undated === 1 ? "it" : "them"}, but not when. ` +
        `${undated === 1 ? "It is" : "They are"} “Not known” from the first 1 July after ${undated === 1 ? "its" : "their"} issue on, or after ` +
        `the last amendment to ${undated === 1 ? "it" : "them"} that is linked here.`),
  );
  unsure.className = "long";
  if (readings.length > 0) {
    unsure.append(h("p", {}, `What the program could not read, a language model did: ${readings.join(", and ")}. ` +
      `Nobody has confirmed ${ends + begin === 1 ? "this reading" : "these readings"} yet.`));
  }
  if (late > 0 && big !== null) {
    unsure.append(h(
      "p", {},
      `${many(late, "page")} held here ${late === 1 ? "has" : "have"} the sign of an open question from the first 1 July after the day ` +
        `of issue, or later. We know no other end for ${late === 1 ? "it" : "them"} than RBI's notice of ${longDate(big.day)}, which ` +
        "withdrew thousands of circulars at once and says that some had become obsolete before. RBI used to collect its circulars " +
        "anew every 1 July. Directions that it kept up to date don't get the sign. Nor do amendments while a text is certain that they " +
        "change, as far as a link here shows it, or a footnote of RBI's that the program can read.",
    ));
  }
  root.replaceChildren(
    folded(
      `${many(data.docs.size, "page")} of RBI's, held here`,
      `Directions, circulars and notifications for NBFCs and payment firms. ${coversText(data)}`.trim(),
      `A program read them from RBI's site${read}. ` +
        "Of each you see its title and numbers, its dates, what ended it and every amendment that we found. " +
        "One that RBI's site has at two addresses counts twice, here and in the chart.",
    ),
    folded(
      `${many(data.stubs.size, "circular")} known by number`,
      "These pages or RBI's lists name them, and we have not read their own pages.",
      "Of each you see its number, its date and whether it still holds. " +
        `Only a rule's own page says when it begins. Of the ${many(wait.held, "page")} held here ${count(wait.later)} name a first day ` +
        `after their issue, the last of them ${many(wait.days, "day")} after it. So a circular known by number has the sign of an open ` +
        `question for the first ${wait.years === 1 ? "year" : `${count(wait.years)} years`} after its issue. ` +
        (longest > 0 ? `Some firms, or a part of a rule, get more time, here up to ${many(longest, "day")}. ` : "") +
        "So its card says for good that it may have begun later." +
        (bare > 0 ? ` ${count(bare)} of them ${bare === 1 ? "has" : "have"} no number there, only a date.` : "") +
        (left > 0 ? ` Another ${count(left)} from RBI's lists of withdrawn circulars are only counted in the chart.` : ""),
    ),
    part(
      "Not in here",
      ...missingLine(data),
      " Nor are RBI's rules for banks and other firms, unless a page held here refers to them" +
        (timeline.as_of === null ? "" : `, and anything RBI has published since ${longDate(timeline.as_of)}`) +
        ". RBI's own words are not here either: read the rule on its site before you rely on it.",
    ),
    ...subjects(data, part),
    unsure,
  );
}

/** Where the search words come from, by which some rules are found by their subject. */
function subjects(data: Data, part: (title: string, ...text: Line) => HTMLElement): HTMLElement[] {
  const own = [...data.docs.values()].flatMap((d) => d.search_words ?? []);
  const { rules, which } = withWords(data);
  if (rules === 0) return [];
  const example = own.find((w) => w === "gold loan") ?? own.find((w) => w.includes("gold")) ?? own[0]!;
  return [part(
    "By subject",
    `RBI's titles name few subjects. So ${many(rules, "rule")} held here ${rules === 1 ? "has" : "have"} search words besides, such as “${example}”: ` +
      `only ${which}. ` +
      "A language model wrote these words, from the first part of a short rule and from some headings and paragraphs of a long one, " +
      "and nobody has confirmed them yet. " +
      "They say what a rule is about, not what it says.",
  )];
}

/** Pairs of a rule and a date that were drawn by lot and that a language model read on RBI's pages: when, how
 * many, and of how many nothing that the page said was false. What was false for the others is right by now. */
const DRAWN = { on: "2026-12-25", pairs: 40, right: 32 };
/** More of them, only of rules that the page had in force without an open question on a day before the
 * one named here. Nothing spoke against any; some didn't begin on the day that the page gave, and do now. */
const SURE = { before: "2025-11-28", pairs: 20, begin: 2 };

export function checked(root: HTMLElement, { counts }: Data): void {
  const part = (title: string, point: string, rest?: string) =>
    h("section", {}, h("h3", {}, title), h("p", {}, point), rest === undefined ? null : fold(more(title), h("p", {}, rest)));
  root.replaceChildren(
    part(
      "What was hard",
      "RBI's page of a rule doesn't say when the rule ended.",
      "Another document does, or a list, often years later and " +
        `sometimes without a day. So a program keeps ${count(counts.edges!)} links between the documents, each with the ` +
        "place where RBI says it, and works out how every rule stood on every date.",
    ),
    part(
      "How it was compared",
      `A language model compared ${count(DRAWN.pairs + SURE.pairs)} pairs of a rule and a date with RBI's own pages. ` +
        `Something was wrong for ${count(DRAWN.pairs - DRAWN.right + SURE.begin)} of them, and has been corrected since. ` +
        "No person has repeated this yet, and no lawyer has checked any of it.",
      `${count(DRAWN.pairs)} pairs of a rule and a date were drawn by lot on ${longDate(DRAWN.on)}, half of them where a status had ` +
        "just been corrected. A language model compared what the page said of each with RBI's own pages, sentence by sentence. " +
        `For ${count(DRAWN.right)} nothing was false. What was false for the other ${count(DRAWN.pairs - DRAWN.right)} has been corrected since. ` +
        `Then ${count(SURE.pairs)} more were drawn, only of rules that the page has in force without an open question on a day before ` +
        `${longDate(SURE.before)}. Nothing on RBI's pages speaks against any of the ${count(SURE.pairs)}. For ${count(SURE.begin)} of them the ` +
        "page gave the day of issue as the first day, though RBI's text names another beginning, and their cards say so now.",
    ),
    part(
      "What is still open",
      "We don't know which of the rules with the sign of an open question still applied. RBI's notice says that some of its " +
        "circulars had become obsolete, but not which ones, nor since when. A rule without the sign can have ended earlier than " +
        "the page says too, if the one that took its place is not held here.",
    ),
  );
}
