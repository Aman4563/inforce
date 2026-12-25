// One rule: what it is called, what holds on the date and why, what it replaced and what replaced
// it, every amendment, and where RBI has it.
import type { Data } from "../shared/bundle.ts";
import type { Changes } from "../shared/changes.ts";
import { longDate, shortDate } from "../shared/dates.ts";
import type { Families, Relative } from "../shared/family.ts";
import { LOOKS, type Seen, see } from "../shared/look.ts";
import { labelOf, nameOf, numberOf } from "../shared/names.ts";
import { amendingText, count, doubts, many, readLine, why } from "../shared/words.ts";
import { copyText, h, line, sign } from "./dom.ts";
import { Lives, drawable } from "./lives.ts";

/** Longer lists show this many, and the others when asked. */
const SHOWN = 6;

/** "repealed it from 4 December 2026": a repeal is not called a replacement. */
function whenOf(r: Relative, it: string): string {
  const day = r.day === null ? `by ${longDate(r.observed)}, RBI gives no day` : `from ${longDate(r.day)}`;
  return `${r.type === "REPEALS" ? "repealed" : "replaced"} ${it}${day}`;
}

export class RuleCard {
  readonly #root: HTMLElement;
  readonly #data: Data;
  readonly #changes: Changes;
  readonly #families: Families;
  readonly #open: (id: string) => void;
  #id = "";
  #on = "";
  #lives: Lives | null = null;
  readonly #state = h("div", { class: "rule-state" });
  /** The signs beside other rules, which go with the date too. */
  #others: { id: string; el: HTMLElement }[] = [];
  #replaced: HTMLElement | null = null;

  constructor(root: HTMLElement, data: Data, changes: Changes, families: Families, open: (id: string) => void) {
    this.#root = root;
    this.#data = data;
    this.#changes = changes;
    this.#families = families;
    this.#open = open;
  }

  get heading(): HTMLElement {
    return this.#root.querySelector<HTMLElement>("#rule-name")!;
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
    const numbers = doc?.refs ?? (own?.ref ? [own.ref] : []);
    this.#replaced = h("p", { class: "none" });
    this.#root.replaceChildren(
      h("h3", { id: "rule-name", tabindex: -1 }, nameOf(data, id)),
      h(
        "p", { class: "numbers" },
        ...numbers.filter((n) => n !== nameOf(data, id)).map((n) => h("span", { class: "num" }, n)),
        issued === null ? null : h("span", {}, `Issued ${longDate(issued)}`),
      ),
      this.#state,
      ...(this.#lives ? [this.#lives.root] : []),
      this.#part(
        "What replaced it",
        family.after.length > 0 ? this.#list(family.after, (r) => whenOf(r, "it ")) : this.#replaced,
      ),
      family.before.length + family.withdrew > 0
        ? this.#part(
            "What it replaced",
            family.withdrew > 0
              ? h("p", {}, `It withdrew ${many(family.withdrew, "circular")}. RBI does not say which of them its own rules replace.`)
              : null,
            family.before.length > 0 ? this.#list(family.before, (r) => whenOf(r, "")) : null,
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
    const days = this.#changes.amending(this.#id);
    if (days.length === 0) return "";
    const newest = [...days].reverse();
    const row = ({ day, by }: (typeof days)[number]) =>
      h(
        "li", { "data-day": day },
        h("span", { class: "num day-of" }, shortDate(day)),
        h(
          "div", {},
          ...by.map((a) => {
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
    const open = doubts(data, seen, on);
    const read = readLine(data, seen, on);
    const said = [
      h("p", { class: "verdict" }, sign(seen.look), h("span", {}, h("strong", {}, LOOKS[seen.look]), " ", h("span", { class: "then" }, `on ${longDate(on)}`))),
      ...why(data, seen).map((l) => h("p", {}, ...line(l, this.#open))),
      open.length > 0 ? h("ul", { class: "doubts" }, ...open.map((l) => h("li", {}, ...line(l, this.#open)))) : "",
      read === null ? "" : h("p", { class: "read" }, ...line(read, this.#open)),
    ];
    // the look and the words change together
    this.#state.dataset.look = seen.look;
    this.#state.replaceChildren(...said);
    if (this.#replaced) this.#replaced.textContent = this.#nothing(seen);
    this.#signs();
    this.#past();
  }

  #nothing(seen: Seen): string {
    if (seen.status.possible.length > 0) return "Nothing that anyone has confirmed. What may have is named above.";
    if (this.#data.graph.endOf(seen.id) !== null) return "We found no rule that RBI names in its place, and we don't guess.";
    return "Nothing, as far as we know.";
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
