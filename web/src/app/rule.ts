// One rule: what it is called, what holds on the date and why, what it replaced and what replaced
// it, every amendment, and where RBI has it.
import type { Data } from "../shared/bundle.ts";
import type { Changes } from "../shared/changes.ts";
import { longDate, shortDate } from "../shared/dates.ts";
import type { Families, Relative } from "../shared/family.ts";
import { see } from "../shared/look.ts";
import { labelOf, nameOf, numberOf, numbersOf } from "../shared/names.ts";
import { amendingText, count, doubts, nothingLine, readLine, relativeText, stepLine, why, withdrewLine } from "../shared/words.ts";
import { copyText, DateField, goTo, h, line, sign, type List } from "./dom.ts";
import { Lives, drawable } from "./lives.ts";
import type { Span } from "./scale.ts";

/** Longer lists show this many, and the others when asked. */
const SHOWN = 6;

export class RuleCard {
  readonly #root: HTMLElement;
  readonly #data: Data;
  readonly #changes: Changes;
  readonly #families: Families;
  readonly #open: (id: string) => void;
  readonly #find: List;
  #id = "";
  #on = "";
  #lives: Lives | null = null;
  readonly #state = h("div", { class: "rule-state" });
  /** The date, beside the answer to it. */
  readonly #field: DateField;
  readonly #ask: HTMLElement;
  readonly #said = h("p", { class: "hidden", role: "status" });
  /** The signs beside other rules, which go with the date too. */
  #others: { id: string; el: HTMLElement }[] = [];
  #replaced: HTMLElement | null = null;
  /** All that stands on the card if a new search has other rules than this one. */
  readonly #still = h("p", { class: "still" });
  #edition: string | null = null;

  /** `open` takes a rule that a visitor wants to see, `go` a date that they ask about here, and `find`
   * what they want to have a list of. */
  constructor(
    root: HTMLElement, data: Data, changes: Changes, families: Families, span: Span,
    open: (id: string) => void, go: (day: string) => void, find: List,
  ) {
    this.#root = root;
    this.#field = new DateField("rule-date", span.first, span.last, "card", (day) => this.#at(day, go));
    this.#ask = h("div", { class: "ask-day" }, h("label", {}, h("span", {}, "On another date"), this.#field.input), this.#field.said);
    this.#data = data;
    this.#changes = changes;
    this.#families = families;
    this.#open = open;
    this.#find = find;
  }

  get heading(): HTMLElement {
    return this.#root.querySelector<HTMLElement>("#rule-name")!;
  }

  /** Folds the card to the name of its rule, or shows all of it again. */
  fold(yes: boolean): void {
    this.#root.toggleAttribute("data-folded", yes);
  }

  /** Goes to a date that was put in here. The answer stays where it is on the screen, and is said. */
  #at(day: string, go: (day: string) => void): void {
    const top = () => this.#field.input.getBoundingClientRect().top;
    const before = top();
    go(day);
    scrollBy({ top: top() - before, behavior: "instant" });
    this.#said.textContent = `${nameOf(this.#data, this.#id)} on ${longDate(day)}: ${see(this.#data.graph, this.#id, day).head}.`;
  }

  /** Shows another rule. */
  show(id: string, on: string): void {
    this.#id = id;
    this.#others = [];
    const data = this.#data;
    const doc = data.docs.get(id);
    const own = data.stubs.get(id);
    const family = this.#families.of(id);
    this.#lives = drawable(data, id) ? new Lives(data, this.#changes, this.#families, id, this.#open) : null;
    const issued = doc?.issued ?? own?.date ?? null;
    const numbers = numbersOf(data, id);
    const besides = numbers.given.filter((n) => n !== nameOf(data, id));
    this.#replaced = h("p", { class: "none" });
    this.#edition = family.edition;
    this.#said.textContent = "";
    this.fold(false);
    this.#still.replaceChildren(
      h("span", {}, "Still open: ", h("strong", {}, nameOf(data, id))),
      h("button", { type: "button", class: "more", onclick: () => { this.fold(false); goTo(this.heading); } }, "Show it again"),
    );
    this.#root.replaceChildren(
      this.#still,
      h("h3", { id: "rule-name", tabindex: -1 }, nameOf(data, id)),
      h(
        "p", { class: "numbers" },
        ...numbers.own.filter((n) => n !== nameOf(data, id)).map((n) => h("span", { class: "num" }, n)),
        besides.length === 0 ? null : h("span", {}, "Also known as ", ...besides.flatMap((n, i) => [i > 0 ? ", " : "", h("span", { class: "num" }, n)])),
        issued === null ? null : h("span", {}, `${own?.updated ? "Updated" : "Issued"} ${longDate(issued)}`),
      ),
      this.#ask,
      this.#said,
      this.#state,
      ...(this.#lives ? [this.#lives.root] : []),
      this.#part(
        "What replaced it",
        family.after.length > 0 ? this.#list(family.after, (r) => relativeText(r, "after")) : this.#replaced,
      ),
      family.before.length + family.withdrew.length > 0
        ? this.#part(
            "What it replaced",
            family.withdrew.length > 0 ? h("p", {}, ...line(withdrewLine(family.withdrew), this.#open)) : null,
            family.before.length > 0 ? this.#list(family.before, (r) => relativeText(r, "before")) : null,
          )
        : "",
      this.#amendments(),
      doc ? this.#address(doc.address) : h(
        "p", { class: "not-held" },
        "Its own page is not in here. We know of this circular from RBI's lists or from other documents.",
      ),
    );
    this.update(on);
  }

  #part(title: string, ...children: (Node | string | null)[]): HTMLElement {
    return h("section", { class: "part" }, h("h4", {}, title), ...children);
  }

  /** Other rules, each with its own sign for the date. */
  #list(all: Relative[], text: (r: Relative) => string): HTMLElement {
    const item = (r: Relative) => {
      const el = h("span", { class: "sign-slot" });
      this.#others.push({ id: r.id, el });
      const name = nameOf(this.#data, r.id);
      const number = numberOf(this.#data, r.id);
      return h(
        "li", {}, el,
        h(
          "div", {},
          h("button", { type: "button", class: "to-rule", onclick: () => this.#open(r.id) }, name),
          h("p", { class: "small" }, number !== null && number !== name ? h("span", { class: "num" }, number, " ") : null, text(r)),
        ),
      );
    };
    const newest = [...all].reverse();
    const list = h("ul", { class: "others" }, ...newest.slice(0, SHOWN).map(item));
    if (newest.length > SHOWN) {
      const rest = newest.slice(SHOWN);
      const more = h(
        "button",
        {
          type: "button", class: "more",
          onclick: () => {
            const items = rest.map(item);
            list.append(...items);
            more.remove();
            items[0]!.querySelector("button")!.focus();
            this.#signs();
          },
        },
        `Show ${count(rest.length)} more`,
      );
      return h("div", {}, list, more);
    }
    return list;
  }

  #amendments(): HTMLElement | string {
    const days = [
      ...this.#changes.amending(this.#id),
      ...this.#changes.updated(this.#id).map((day) => ({ day, by: null })),
    ];
    if (days.length === 0) return "";
    const newest = days.sort((a, b) => (a.day > b.day ? -1 : 1));
    const row = ({ day, by }: (typeof days)[number]) =>
      h(
        "li", { "data-day": day },
        h("span", { class: "num day-of" }, shortDate(day)),
        h(
          "div", {},
          by === null && h("p", {}, "RBI updated this text. What changed isn't known here."),
          ...(by ?? []).map((a) => {
            const known = this.#data.docs.has(a.by) || this.#data.stubs.has(a.by);
            const name = labelOf(this.#data, a.by);
            return h("p", {}, ...line([known ? { id: a.by, text: name } : name, ` ${amendingText(a)}.`], this.#open));
          }),
        ),
      );
    const list = h("ol", { class: "amendments" }, ...newest.slice(0, SHOWN).map(row));
    const rest = newest.slice(SHOWN);
    const more = rest.length > 0 && h(
      "button",
      { type: "button", class: "more", onclick: () => { list.append(...rest.map(row)); more && more.remove(); this.#past(); } },
      `Show ${count(rest.length)} more`,
    );
    return h("section", { class: "part" }, h("h4", {}, "Amendments to it"), list, more);
  }

  #address(address: string): HTMLElement {
    const text = h("code", { class: "num", tabindex: -1 }, address);
    const said = h("span", { role: "status", class: "said" });
    const button = h(
      "button",
      {
        type: "button", class: "copy",
        onclick: async () => {
          const done = await copyText(address, text);
          said.textContent = done ? "Copied" : "Selected: copy it with your keyboard";
          setTimeout(() => (said.textContent = ""), 4000);
        },
      },
      "Copy address",
    );
    return h(
      "section", { class: "part" },
      h("h4", {}, "RBI's own page"),
      h("p", { class: "small" }, "Read the rule there before you rely on it. RBI asks others not to link to its pages without permission, so here is the address as text."),
      h("p", { class: "address" }, text, button, said),
    );
  }

  /** What goes with the date and is drawn while the line is dragged. */
  drag(on: string): void {
    this.#lives?.update(on);
  }

  update(on: string): void {
    this.#on = on;
    this.#lives?.update(on);
    const data = this.#data;
    const seen = see(data.graph, this.#id, on);
    this.#field.set(on);
    const open = doubts(data, seen, on);
    const [step, read] = [stepLine(data, seen), readLine(data, seen, on)];
    const said = [
      h("p", { class: "verdict" }, h("span", { class: "then" }, `On ${longDate(on)}:`), sign(seen.look), h("strong", {}, seen.head)),
      ...why(data, seen, this.#changes.updated(this.#id)).map((l) => h("p", {}, ...line(l, this.#open))),
      open.length > 0 ? h("ul", { class: "doubts" }, ...open.map((l) => h("li", {}, ...line(l, this.#open)))) : "",
      step === null ? "" : h("p", { class: "step" }, step),
      read === null ? "" : h("p", { class: "read" }, ...line(read, this.#open)),
    ];
    // the look and the words change together
    this.#state.dataset.look = seen.look;
    this.#state.replaceChildren(...said);
    this.#replaced?.replaceChildren(...line(nothingLine(data, seen, this.#edition), this.#open, this.#find));
    this.#signs();
    this.#past();
  }

  #signs(): void {
    for (const { id, el } of this.#others) {
      const { look, label } = see(this.#data.graph, id, this.#on);
      el.replaceChildren(sign(look), h("span", { class: "hidden" }, `${label}: `));
    }
  }

  #past(): void {
    for (const li of this.#root.querySelectorAll<HTMLElement>(".amendments > li")) {
      li.toggleAttribute("data-past", li.dataset.day! <= this.#on);
    }
  }
}
