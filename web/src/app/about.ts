// What the page knows and what it doesn't, and how it was checked, with the numbers of its data.
import type { Data } from "../shared/bundle.ts";
import type { Changes } from "../shared/changes.ts";
import { longDate } from "../shared/dates.ts";
import { type Line, count, many, missingLine } from "../shared/words.ts";
import { h, line } from "./dom.ts";

export function about(root: HTMLElement, data: Data, changes: Changes, open: (id: string) => void): void {
  const { counts, timeline } = data;
  const read = timeline.as_of === null ? "" : ` on ${longDate(timeline.as_of)}`;
  const left = counts.stubs_left_out ?? 0;
  const bare = [...data.stubs.values()].filter((s) => s.ref === null).length;
  const held = [...data.docs.keys()];
  const doubtful = held.filter((id) => (data.graph.warnings.get(id) ?? []).length > 0).length;
  const updated = held.filter((id) => changes.updated(id).length > 0).length;
  const edges = [...data.graph.edges.values()];
  const earlier = new Set(edges.filter((e) => e.type === "NEW_EDITION_OF" && data.docs.has(e.dst)).map((e) => e.dst)).size;
  const part = (title: string, ...text: Line) => h("section", {}, h("h3", {}, title), h("p", {}, ...line(text, open)));
  root.replaceChildren(
    part(
      `${many(data.docs.size, "page")} of RBI's, held here`,
      `Directions, circulars and notifications for NBFCs and payment firms, read in full from RBI's site${read}. ` +
        "Of each you see its title and numbers, its dates, what ended it and every amendment that we found. " +
        "One that RBI's site has at two addresses counts twice, here and in the chart.",
    ),
    part(
      `${many(data.stubs.size, "circular")} known by number`,
      "These pages or RBI's lists name them, and we have not read their own pages. Of each you see its number, its " +
        "date and whether it still holds." +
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
    part(
      "Where it is not sure",
      `A program read these pages, not a lawyer. ${many(doubtful, "page")} held here ${doubtful === 1 ? "has" : "have"} an amendment that it ` +
        "could not place. Such a rule has a sign of its own from the day of the amendment, and says what is open. " +
        `RBI has updated ${many(updated, "page")} held here on a day for which we found no amendment, and their cards say so.` +
        (earlier === 0 ? "" : ` ${many(earlier, "page")} held here ${earlier === 1 ? "is an earlier edition" : "are earlier editions"} of a ` +
          "yearly text. RBI doesn't say when an edition stopped applying, so it is “Not known” from the day of the next one " +
          "until RBI withdrew it."),
    ),
  );
}

/** Pairs of a rule and a date drawn by lot, when, of how many nothing that the page said was false,
 * and in how many of the others it was the wording alone, which is right by now. */
const DRAWN = { on: "2026-12-25", pairs: 40, right: 32, worded: 7 };

export function checked(root: HTMLElement, { counts }: Data): void {
  const part = (title: string, text: string) => h("section", {}, h("h3", {}, title), h("p", {}, text));
  root.replaceChildren(
    part(
      "What was hard",
      "RBI's page of a rule doesn't say when the rule ended. Another document does, or a list, often years later and " +
        `sometimes without a day. So a program keeps ${count(counts.edges!)} links between the documents, each with the ` +
        "place where RBI says it, and works out how every rule stood on every date.",
    ),
    part(
      "How it was compared",
      `${count(DRAWN.pairs)} pairs of a rule and a date were drawn by lot on ${longDate(DRAWN.on)}, half of them where a status had ` +
        "just been corrected. What the page said of each was compared with RBI's own pages, sentence by sentence. " +
        `For ${count(DRAWN.right)} nothing was false, for ${count(DRAWN.pairs - DRAWN.right)} something was. In ${count(DRAWN.worded)} of ` +
        "those it was the wording, which has been corrected since. No lawyer has checked it.",
    ),
    part(
      "What is still open",
      "The last of those faults is still here: it only amended another rule, and looks in force for years after that " +
        "one ended, because RBI withdrew it much later. Other amendments look in force too long in the same way, and " +
        "so do rules whose successor is not held here. The rule's card warns of it.",
    ),
  );
}
