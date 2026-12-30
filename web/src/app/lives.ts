// A rule, what it replaced and what replaced it, as lines on one time axis: each from the day it
// began to the day it ended. From the day on which it is open whether it still held, a line has the
// colour of that question. The chosen date crosses all of them.
import type { Data } from "../shared/bundle.ts";
import type { Changes } from "../shared/changes.ts";
import { addDays, dayNumber, longDate, shortDate } from "../shared/dates.ts";
import type { Families, Relative } from "../shared/family.ts";
import { type Look, see } from "../shared/look.ts";
import { nameOf } from "../shared/names.ts";
import { count, endOf, lifeText, openFrom } from "../shared/words.ts";
import { h } from "./dom.ts";

/** How many of a kind are drawn. The others are counted, and listed below. */
const MOST = 3;

interface Life {
  id: string;
  role: "before" | "self" | "after";
  start: string | null;
  end: string | null;
  /** It may have ended before that day. */
  early: boolean;
  /** The day from which on it is open whether it still held, how it looks then, and how before. */
  asks: { from: string; look: Look; was: Look } | null;
}

export class Lives {
  readonly root: HTMLElement;
  readonly #data: Data;
  readonly #lives: Life[];
  readonly #from: number;
  readonly #to: number;
  readonly #now: HTMLElement;
  readonly #rows = new Map<string, HTMLElement>();

  constructor(data: Data, changes: Changes, families: Families, id: string, open: (id: string) => void) {
    this.#data = data;
    const { graph } = data;
    const life = (role: Life["role"]) => ({ id }: { id: string }): Life => {
      const [end, from] = [endOf(graph, id), openFrom(graph, id)];
      const asks = from === null ? null : { from, look: see(graph, id, from).look, was: see(graph, id, addDays(from, -1)).look };
      return { id, role, start: graph.startOf(id).start, end: end?.day ?? null, early: end?.early ?? false, asks };
    };
    const { before, after } = families.of(id);
    // the newest of what it replaced say the most about it
    const near = (all: Relative[]) =>
      [...all].sort((a, b) => ((graph.startOf(a.id).start ?? "") < (graph.startOf(b.id).start ?? "") ? 1 : -1)).slice(0, MOST).reverse();
    this.#lives = [...near(before).map(life("before")), life("self")({ id }), ...near(after).map(life("after"))];
    const marks = [
      ...changes.amending(id).map(({ day }) => [day, "Amended"] as const),
      ...changes.updated(id).map((day) => [day, "Updated by RBI"] as const),
    ];
    const days = [...this.#lives.flatMap((l) => [l.start, l.asks?.from ?? null, l.end]), ...marks.map(([day]) => day)].filter((d) => d !== null).map(dayNumber);
    const [first, last] = [Math.min(...days), Math.max(...days)];
    const pad = Math.max((last - first) * 0.06, 200);
    [this.#from, this.#to] = [first - pad, last + pad];

    this.#now = h("div", { class: "now" }, h("span", {}));
    const lane = (l: Life) => {
      const name = nameOf(data, l.id);
      const bar = (from: number, to: number, own: Record<string, string>) => {
        const el = h("div", own);
        el.style.left = `${this.#at(from)}%`;
        el.style.right = `${100 - this.#at(to)}%`;
        return el;
      };
      const first = l.start === null ? this.#from : dayNumber(l.start);
      const last = l.end === null ? this.#to : dayNumber(l.end);
      const split = l.asks === null ? last : Math.max(dayNumber(l.asks.from), first);
      const bars = [
        split > first && bar(first, split, { class: l.asks === null ? "bar" : "bar sure" }),
        l.asks !== null && bar(split, last, {
          class: "bar open", "data-look": l.asks.look, title: `From ${longDate(l.asks.from)} on it is not sure that it still applied`,
        }),
      ];
      const row = h(
        "li", { class: "life", "data-role": l.role, "data-early": l.early && l.asks === null },
        l.role === "self"
          ? h("span", { class: "life-name" }, name)
          : h("button", { type: "button", class: "life-name to-rule", onclick: () => open(l.id) }, name),
        h("span", { class: "life-days num" }, lifeText(graph, l.id)),
        h(
          "div", { class: "track" }, ...bars,
          ...(l.role === "self" ? marks.map(([day, what]) => {
            const mark = h("i", { class: "amended", title: `${what} on ${longDate(day)}`, "data-day": day });
            mark.style.left = `${this.#at(dayNumber(day))}%`;
            return mark;
          }) : []),
        ),
      );
      this.#rows.set(l.id, row);
      return row;
    };
    const more = (all: Relative[], where: string) =>
      all.length > MOST ? h("p", { class: "life-more" }, `${count(all.length - MOST)} more ${where} it ${all.length - MOST === 1 ? "is" : "are"} listed below.`) : null;
    this.root = h(
      "div", { class: "lives" },
      more(before, "before"),
      h("div", { class: "lanes" }, h("ul", {}, ...this.#lives.map(lane)), h("div", { class: "nows", "aria-hidden": "true" }, this.#now)),
      more(after, "after"),
    );
  }

  #at(day: number): number {
    return ((day - this.#from) / (this.#to - this.#from)) * 100;
  }

  update(on: string): void {
    const at = this.#at(dayNumber(on));
    const inside = at >= 0 && at <= 100;
    this.#now.hidden = !inside;
    this.#now.style.left = `${at}%`;
    this.#now.dataset.side = at > 70 ? "left" : "right";
    this.#now.firstElementChild!.textContent = shortDate(on);
    const { graph } = this.#data;
    for (const { id, asks } of this.#lives) {
      const row = this.#rows.get(id)!;
      const { look } = see(graph, id, on);
      row.dataset.look = look;
      // for a date in the time of the question, the part before it stays as it was
      const first = row.querySelector<HTMLElement>(".bar:not(.open)");
      if (first) first.dataset.look = asks !== null && on >= asks.from && look !== "off" ? asks.was : look;
      for (const mark of row.querySelectorAll<HTMLElement>(".amended")) mark.toggleAttribute("data-past", mark.dataset.day! <= on);
    }
  }
}

/** Without a day on which it began or ended there is nothing to draw. */
export const drawable = (data: Data, id: string): boolean =>
  data.graph.startOf(id).start !== null || data.graph.endOf(id) !== null;

