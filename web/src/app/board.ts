// One tile for each page of RBI's that is held, newest first. It is lit while the rule is in force
// and nothing about it is in doubt. A list, for whoever cannot see it; each tile is a button with
// the name of the rule and its status in words.
import type { Data, DocRow } from "../shared/bundle.ts";
import { shortDate } from "../shared/dates.ts";
import { type Look, type Seen, see } from "../shared/look.ts";
import { nameOf, numberOf } from "../shared/names.ts";
import { count, pastLine } from "../shared/words.ts";
import { h, setSign, sign, timed } from "./dom.ts";

/** The words of the key, and what is left out of them to the eye. A tile says its own in full. */
const KEY: [Look, string, string?][] = [
  ["on", "in force"],
  ["part", "changed since the text we read"],
  ["doubt", "open question, or not in full"],
  ["unknown", "not known"],
  ["edition", "earlier edition"],
  ["later", "not yet", " in force"],
  ["off", "no longer", " in force"],
];

interface Tile {
  doc: DocRow;
  name: string;
  item: HTMLLIElement;
  button: HTMLButtonElement;
  sign: SVGSVGElement;
  seen: Seen | null;
}

export class Board {
  readonly #data: Data;
  readonly #tiles: Tile[];
  readonly #list: HTMLUListElement;
  readonly #counts = new Map<Look, HTMLElement>();
  readonly #tip: HTMLElement;
  readonly #rows: HTMLElement;
  #tipped: Tile | null = null;
  #current = 0;
  #on = "";

  constructor(root: HTMLElement, data: Data, open: (id: string) => void) {
    this.#data = data;
    const docs = [...data.docs.values()].sort((a, b) => (a.issued > b.issued || (a.issued === b.issued && a.id < b.id) ? -1 : 1));
    this.#tiles = docs.map((doc, i) => {
      const own = sign("later");
      const button = h("button", { type: "button", class: "tile", tabindex: i === 0 ? 0 : -1, onclick: () => open(doc.id) }, own);
      return { doc, name: nameOf(data, doc.id), button, sign: own, seen: null, item: h("li", {}, button) };
    });
    this.#list = h("ul", { class: "tiles", "aria-label": "The rules held here, newest first" });
    let year = "";
    for (const t of this.#tiles) {
      if (t.doc.issued.slice(0, 4) !== year) {
        year = t.doc.issued.slice(0, 4);
        this.#list.append(h("li", { class: "issued" }, year));
      }
      this.#list.append(t.item);
    }
    this.#tip = h("div", { class: "tip", "aria-hidden": "true", hidden: true });
    this.#rows = h("div", { class: "scroll", tabindex: 0, role: "group", "aria-label": "The rules held here, in words" });
    root.replaceChildren(
      h(
        "div", { class: "board-head" },
        h("h3", {}, `Of the ${count(docs.length)} rules held here`, h("span", { class: "of" }, ", newest first")),
        h(
          "ul", { class: "keys looks", "aria-label": "How many look like this on the date" },
          ...KEY.map(([look, words, rest]) => {
            const n = h("strong", { class: "num" }, "0");
            this.#counts.set(look, n);
            return h(
              "li", {}, h("span", { class: "tile small", "data-look": look }, sign(look)), n,
              h("span", {}, ` ${words}`, rest && h("span", { class: "hidden" }, rest)),
            );
          }),
        ),
        h("p", { class: "past-days" }, pastLine(data.timeline)),
      ),
      h("div", { class: "field" }, this.#list, this.#tip),
      h(
        "details", { class: "as-table", ontoggle: () => this.#fill() },
        h("summary", {}, "These rules as a list, with their names"),
        this.#rows,
      ),
    );
    this.#listen();
  }

  /** Shows the date. `calm` draws the words too, which nobody reads while the line moves. */
  update(on: string): Seen[] {
    const { graph } = this.#data;
    this.#on = on;
    const seen = timed("statuses", () => this.#tiles.map((t) => see(graph, t.doc.id, on)));
    const counts = new Map<Look, number>(KEY.map(([look]) => [look, 0]));
    this.#tiles.forEach((t, i) => {
      const now = seen[i]!;
      counts.set(now.look, counts.get(now.look)! + 1);
      if (t.seen?.look !== now.look) {
        t.item.dataset.look = now.look;
        setSign(t.sign, now.look);
      }
      if (t.seen?.label !== now.label) t.button.setAttribute("aria-label", `${t.name}: ${now.label}`);
      t.seen = now;
    });
    for (const [look, n] of counts) this.#counts.get(look)!.textContent = count(n);
    if (this.#tipped) this.#show(this.#tipped);
    return seen;
  }

  /** What takes longer than a frame may, once the date rests. */
  settle(): void {
    this.#fill();
  }

  mark(id: string | null): void {
    for (const t of this.#tiles) t.button.toggleAttribute("aria-current", t.doc.id === id);
    const at = this.#tiles.findIndex((t) => t.doc.id === id);
    if (at >= 0) this.#reach(at, false);
  }

  // ---- a tile under the pointer, or reached with the keys

  #show(t: Tile): void {
    this.#tipped = t;
    const { doc, seen } = t;
    this.#tip.replaceChildren(
      h("strong", {}, t.name),
      h("span", { class: "num" }, `${numberOf(this.#data, doc.id) ?? ""}`),
      h("span", { class: "state" }, sign(seen!.look), `On ${shortDate(this.#on)}: ${seen!.head}`),
    );
    this.#tip.hidden = false;
    const field = this.#tip.parentElement!.getBoundingClientRect();
    const own = t.button.getBoundingClientRect();
    const [wide, high] = [this.#tip.offsetWidth, this.#tip.offsetHeight];
    const left = own.left - field.left + own.width / 2 - wide / 2;
    const above = own.top - field.top - high - 8;
    this.#tip.style.left = `${Math.min(Math.max(left, 0), Math.max(field.width - wide, 0))}px`;
    this.#tip.style.top = `${own.top - high - 8 > 0 ? above : own.bottom - field.top + 8}px`;
  }

  #hide(): void {
    this.#tipped = null;
    this.#tip.hidden = true;
  }

  #reach(at: number, focus: boolean): void {
    this.#tiles[this.#current]!.button.tabIndex = -1;
    this.#current = at;
    this.#tiles[at]!.button.tabIndex = 0;
    if (focus) this.#tiles[at]!.button.focus();
  }

  #listen(): void {
    const of = (e: Event) => {
      const item = (e.target as Element).closest?.("li");
      return this.#tiles.find((t) => t.item === item) ?? null;
    };
    this.#list.addEventListener("pointerover", (e) => {
      const t = of(e);
      if (t && (e as PointerEvent).pointerType !== "touch") this.#show(t);
      else this.#hide();
    });
    this.#list.addEventListener("pointerleave", () => this.#hide());
    this.#list.addEventListener("focusin", (e) => {
      const t = of(e);
      if (!t) return;
      this.#reach(this.#tiles.indexOf(t), false); // whichever way it got there
      if (t.button.matches(":focus-visible")) this.#show(t);
    });
    this.#list.addEventListener("focusout", () => this.#hide());
    this.#list.addEventListener("keydown", (e) => {
      if (e.key === "Escape") return this.#hide();
      const last = this.#tiles.length - 1;
      const at = this.#current;
      const to =
        e.key === "ArrowRight" ? Math.min(at + 1, last)
        : e.key === "ArrowLeft" ? Math.max(at - 1, 0)
        : e.key === "Home" ? 0
        : e.key === "End" ? last
        : e.key === "ArrowDown" ? this.#beside(at, 1)
        : e.key === "ArrowUp" ? this.#beside(at, -1)
        : null;
      if (to === null) return;
      e.preventDefault();
      this.#reach(to, true);
    });
  }

  /** The tile in the next row, or the one before, that is nearest to being under or over this one. */
  #beside(at: number, way: 1 | -1): number {
    const box = (i: number) => this.#tiles[i]!.item.getBoundingClientRect();
    const own = box(at);
    let best = at;
    let row: number | null = null;
    for (let i = at + way; i >= 0 && i < this.#tiles.length; i += way) {
      const { top, left } = box(i);
      if (Math.abs(top - own.top) < 2) continue;
      row ??= top;
      if (Math.abs(top - row) > 2) break;
      if (best === at || Math.abs(left - own.left) < Math.abs(box(best).left - own.left)) best = i;
    }
    return best;
  }

  // ---- the same in words

  #fill(): void {
    if (!(this.#rows.parentElement as HTMLDetailsElement).open) return;
    this.#rows.replaceChildren(
      h(
        "table", {},
        h(
          "thead", {},
          h("tr", {}, ...["Rule", "Number", "Issued", `On ${shortDate(this.#on)}`].map((x) => h("th", { scope: "col" }, x))),
        ),
        h(
          "tbody", {},
          ...this.#tiles.map((t) =>
            h(
              "tr", {},
              h("th", { scope: "row" }, h("button", { type: "button", class: "to-rule", onclick: () => t.button.click() }, t.name)),
              h("td", { class: "num" }, numberOf(this.#data, t.doc.id)),
              h("td", { class: "num" }, shortDate(t.doc.issued)),
              h("td", { class: "state" }, sign(t.seen!.look), t.seen!.label),
            ),
          ),
        ),
      ),
    );
  }
}
