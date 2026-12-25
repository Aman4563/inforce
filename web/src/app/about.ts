// What the page knows and what it doesn't, with the numbers of the data it has.
import type { Data } from "../shared/bundle.ts";
import { longDate } from "../shared/dates.ts";
import { count, many } from "../shared/words.ts";
import { h } from "./dom.ts";

export function about(root: HTMLElement, data: Data): void {
  const { counts, timeline } = data;
  const read = timeline.as_of === null ? "" : ` on ${longDate(timeline.as_of)}`;
  const left = counts.stubs_left_out ?? 0;
  const doubtful = [...data.docs.keys()].filter((id) => (data.graph.warnings.get(id) ?? []).length > 0).length;
  const part = (title: string, ...text: string[]) => h("section", {}, h("h3", {}, title), ...text.map((t) => h("p", {}, t)));
  root.replaceChildren(
    part(
      `${many(data.docs.size, "page")} of RBI's, held here`,
      `Directions, circulars and notifications for NBFCs and payment firms, read from RBI's site${read}. ` +
        "Of each you see its title and numbers, its dates, every amendment and what replaced it. " +
        "One that RBI's site has at two addresses counts twice, here and in the chart.",
    ),
    part(
      `${many(data.stubs.size, "circular")} known by number`,
      "These pages or RBI's lists name them. Of each you see its number, its date and whether it still holds." +
        (left > 0 ? ` Another ${count(left)} from RBI's lists of withdrawn circulars are only counted in the chart.` : ""),
    ),
    part(
      "Not in here",
      "RBI's rules for banks and other firms, unless a page held here refers to them." +
        (timeline.as_of === null ? "" : ` Anything RBI has published since ${longDate(timeline.as_of)}.`) +
        " And RBI's own words: read the rule on its site before you rely on it.",
    ),
    part(
      "Where it is not sure",
      `A program read these pages, not a lawyer. ${many(doubtful, "page")} held here ${doubtful === 1 ? "has" : "have"} an amendment that it ` +
        "could not place. Such a rule has a sign of its own from the day of the amendment, and says what is open.",
    ),
  );
}
