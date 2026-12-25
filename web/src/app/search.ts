// The field that finds a rule by its number, its date or words of its title, while someone types.
import type { Data } from "../shared/bundle.ts";
import type { Changes } from "../shared/changes.ts";
import { longDate, shortDate } from "../shared/dates.ts";
import { Finder } from "../shared/find.ts";
import { see } from "../shared/look.ts";
import { nameOf, numberOf } from "../shared/names.ts";
import { biggestDay } from "../shared/timeline.ts";
import { type Line, count, laterLine, many, missingLine } from "../shared/words.ts";
import { h, line, sign, timed } from "./dom.ts";

const MOST = 8;
const SOON = 5;
/** Words to try, of which the page shows the first that finds something. */
const WORDS = ["digital lending", "know your customer", "outsourcing", "credit facilities"];

export class Search {
  readonly #data: Data;
  readonly #changes: Changes;
  readonly #finder: Finder;
  readonly #open: (id: string) => void;
  readonly #input: HTMLInputElement;
  readonly #found: HTMLElement;
  readonly #said: HTMLElement;
  #on = "";
  /** How many of the rules found are shown. */
  #most = MOST;

  constructor(root: HTMLElement, data: Data, changes: Changes, example: string, open: (id: string) => void) {
    this.#data = data;
    this.#changes = changes;
    this.#finder = new Finder(data);
    this.#open = open;
    this.#input = h("input", {
      id: "query", type: "search", autocomplete: "off", autocapitalize: "off", spellcheck: "false", enterkeyhint: "search",
      placeholder: "Number, date, or words of the title", "aria-describedby": "query-said",
    });
    this.#said = h("p", { id: "query-said", class: "said", role: "status" });
    this.#found = h("ul", { class: "found", "aria-label": "Rules found" });
    const big = biggestDay(data.timeline);
    const words = WORDS.find((w) => this.#finder.find(w).hits.length > 0);
    const tries = [numberOf(data, example), words, big && longDate(big.day)].filter((t): t is string => !!t);
    root.append(
      h(
        "label", { for: "query" },
        `By number, date or title, among ${count(data.docs.size)} rules held here and ${count(data.stubs.size)} known only ` +
          "by their number or date, because other documents name them.",
      ),
      h("div", { class: "query" }, this.#input),
      h(
        "p", { class: "tries" }, "Try ",
        ...tries.flatMap((t, i) => [
          i > 0 ? " " : "",
          h("button", { type: "button", class: "try", onclick: () => this.#ask(t) }, t),
        ]),
      ),
      this.#said,
      this.#found,
    );
    this.#input.addEventListener("input", () => {
      this.#most = MOST;
      this.#draw();
    });
    this.#input.addEventListener("keydown", (e) => {
      const first = this.#found.querySelector("button");
      if (!first) return;
      if (e.key === "ArrowDown") {
        e.preventDefault();
        first.focus();
      } else if (e.key === "Enter") {
        e.preventDefault();
        first.click();
      }
    });
    this.#found.addEventListener("keydown", (e) => {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const all = [...this.#found.querySelectorAll("button")];
      const at = all.indexOf(document.activeElement as HTMLButtonElement);
      if (at < 0) return;
      e.preventDefault();
      if (e.key === "ArrowUp" && at === 0) this.#input.focus();
      else all[Math.min(Math.max(at + (e.key === "ArrowDown" ? 1 : -1), 0), all.length - 1)]!.focus();
    });
  }

  #ask(text: string): void {
    this.list(text);
    this.#input.focus();
  }

  /** Shows the first `most` rules that `query` finds, as if a visitor had typed it. */
  list(query: string, most = MOST): void {
    this.#input.value = query;
    this.#most = most;
    this.#draw();
  }

  update(on: string): void {
    this.#on = on;
    const at = [...this.#found.querySelectorAll("button")].indexOf(document.activeElement as HTMLButtonElement);
    this.#draw();
    if (at >= 0) this.#found.querySelectorAll("button")[at]?.focus({ preventScroll: true });
  }

  #draw(): void {
    const query = this.#input.value;
    if (query.trim() === "") return this.#soon();
    const { graph } = this.#data;
    const standing = (id: string) => (["on", "part", "doubt"].includes(see(graph, id, this.#on).look) ? 0 : 1);
    const { hits, total } = timed("find", () => this.#finder.find(query, this.#most, standing));
    const left = this.#data.counts.stubs_left_out ?? 0;
    const nothing: Line = [
      "Nothing to show has that number, date or title. The circular may still exist. ", ...missingLine(this.#data),
      " Nor are RBI's rules for banks" + (left > 0 ? `, and ${count(left)} withdrawn circulars are only counted in the chart.` : "."),
    ];
    const later = laterLine(this.#data, hits.map((h) => h.id), this.#on);
    const found = `${many(total, "rule")} found.${later === null ? "" : ` ${later}`}${total > hits.length ? ` The first ${count(hits.length)}:` : ""}`;
    this.#said.replaceChildren(...(total > 0 ? [found] : line(nothing, this.#open)));
    this.#found.replaceChildren(...hits.map((hit) => this.#item(hit.id, hit.number, null)));
  }

  /** Before anything is typed: the rules that change next. */
  #soon(): void {
    const soon = new Map<string, string>();
    for (const d of this.#changes.after(this.#on, 3)) {
      for (const c of d.changed) if (!soon.has(c.doc)) soon.set(c.doc, `changes on ${shortDate(d.day)}`);
      for (const id of d.end) if (!soon.has(id)) soon.set(id, `ends on ${shortDate(d.day)}`);
      for (const id of d.updated) if (!soon.has(id)) soon.set(id, `updated by RBI on ${shortDate(d.day)}`);
    }
    this.#said.textContent = soon.size > 0 ? `Changing next, after ${longDate(this.#on)}:` : "";
    this.#found.replaceChildren(...[...soon].slice(0, SOON).map(([id, what]) => this.#item(id, null, what)));
  }

  #item(id: string, fits: string | null, what: string | null): HTMLElement {
    const data = this.#data;
    const seen = see(data.graph, id, this.#on);
    const name = nameOf(data, id);
    const number = fits ?? numberOf(data, id);
    const held = data.docs.get(id);
    const date = held?.issued ?? data.stubs.get(id)?.date ?? null;
    const facts = [
      number !== null && number !== name ? h("span", { class: "num" }, number) : null,
      what === null && date !== null ? `issued ${shortDate(date)}` : null,
      held ? null : "known by number only",
    ].filter((f) => f !== null);
    return h(
      "li", {},
      h(
        "button", { type: "button", onclick: () => this.#open(id) },
        sign(seen.look),
        h(
          "span", { class: "hit" },
          h("strong", held ? {} : { class: "num" }, name),
          h("span", { class: "small" }, ...facts.flatMap((f, i) => (i > 0 ? [" · ", f] : [f]))),
          h("span", { class: "small" }, seen.label, what === null ? null : `, ${what}`),
        ),
      ),
    );
  }
}
