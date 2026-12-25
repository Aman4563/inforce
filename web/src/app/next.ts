// The next days on which something changes, seen from the chosen date.
import type { Data } from "../shared/bundle.ts";
import type { Changes, Day } from "../shared/changes.ts";
import { longDate } from "../shared/dates.ts";
import { labelOf, nameOf, numberOf } from "../shared/names.ts";
import { amendingText, count, dayLines, inDays, many } from "../shared/words.ts";
import { h, line } from "./dom.ts";

const DAYS = 4;
/** More rules than this on one day are counted, and named when asked. */
const NAMES = 6;

export class Next {
  readonly #root: HTMLElement;
  readonly #data: Data;
  readonly #changes: Changes;
  readonly #open: (id: string) => void;
  readonly #go: (day: string) => void;
  #days = DAYS;
  #on = "";

  constructor(root: HTMLElement, data: Data, changes: Changes, open: (id: string) => void, go: (day: string) => void) {
    this.#root = root;
    this.#data = data;
    this.#changes = changes;
    this.#open = open;
    this.#go = go;
  }

  update(on: string): void {
    this.#on = on;
    const all = this.#changes.count(on);
    const days = this.#changes.after(on, this.#days);
    const asOf = this.#data.timeline.as_of;
    const rest = all - days.length;
    this.#root.replaceChildren(
      h(
        "p", { class: "next-lead" },
        days.length > 0
          ? `After ${longDate(on)}, something we know of changes on ${many(all, "day")}.`
          : `Nothing that we know of changes after ${longDate(on)}.`,
        asOf === null ? "" : ` RBI may have announced more since ${longDate(asOf)}, when its site was read.`,
      ),
      h("ol", { class: "days-ahead" }, ...days.map((d) => this.#day(d))),
      rest > 0
        ? h(
            "button",
            {
              type: "button", class: "more",
              onclick: () => {
                const before = days.length;
                this.#days += DAYS * 2;
                this.update(this.#on);
                this.#root.querySelectorAll<HTMLElement>(".days-ahead > li h3 button")[before]?.focus();
              },
            },
            `Show later days (${count(rest)})`,
          )
        : "",
    );
  }

  #name(id: string): HTMLElement {
    const [name, number] = [nameOf(this.#data, id), numberOf(this.#data, id)];
    return h(
      "li", {},
      h("button", { type: "button", class: "to-rule", onclick: () => this.#open(id) }, name),
      number !== null && number !== name ? h("span", { class: "num small" }, ` ${number}`) : null,
    );
  }

  #names(title: string, ids: string[]): HTMLElement | null {
    if (ids.length === 0) return null;
    const list = h("ul", {}, ...ids.slice(0, NAMES).map((id) => this.#name(id)));
    const rest = ids.slice(NAMES);
    const more = rest.length > 0 && h(
      "button",
      {
        type: "button", class: "more",
        onclick: () => {
          const items = rest.map((id) => this.#name(id));
          list.append(...items);
          if (more) more.remove();
          items[0]!.querySelector("button")!.focus();
        },
      },
      `Show ${count(rest.length)} more`,
    );
    return h("div", { class: "group" }, h("h4", {}, title), list, more);
  }

  #day(d: Day): HTMLElement {
    const data = this.#data;
    const changed = d.changed.map(({ doc, by }) =>
      h(
        "li", {},
        h("button", { type: "button", class: "to-rule", onclick: () => this.#open(doc) }, nameOf(data, doc)),
        ...by.map((a) => {
          const known = data.docs.has(a.by) || data.stubs.has(a.by);
          const name = labelOf(data, a.by);
          return h("p", { class: "small" }, ...line([known ? { id: a.by, text: name } : name, ` ${amendingText(a)}.`], this.#open));
        }),
      ),
    );
    return h(
      "li", {},
      h(
        "div", { class: "ahead" },
        h("h3", {}, h("button", { type: "button", onclick: () => this.#go(d.day), title: "Show this day above" }, longDate(d.day))),
        h("p", { class: "small" }, inDays(this.#on, d.day)),
      ),
      h(
        "div", { class: "what" },
        ...dayLines(d).map((l) => h("p", {}, ...line(l, this.#open))),
        changed.length > 0 ? h("div", { class: "group" }, h("h4", {}, "Changed"), h("ul", {}, ...changed)) : null,
        this.#names("Begins", d.begin),
        this.#names("Ends", d.end),
        this.#names("Applies more widely", d.wider),
        this.#names("No longer certain", d.unsettled),
        this.#names("Text updated by RBI, what changed isn't known here", d.updated),
        this.#names("Ends, known by number only", d.endOthers),
      ),
    );
  }
}
