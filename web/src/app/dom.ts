// Small helpers to build the page. Text goes in as text, never as HTML: the policy of the site
// (vercel.json) forbids the other way.
import type { Line } from "../shared/words.ts";
import type { Look } from "../shared/look.ts";
import { longDate } from "../shared/dates.ts";

type Child = Node | string | null | undefined | false;
type Attributes = Record<string, string | number | boolean | null | undefined | ((e: any) => void)>;

const SVG = "http://www.w3.org/2000/svg";

function fill<E extends Element>(el: E, attributes: Attributes, children: Child[]): E {
  for (const [key, value] of Object.entries(attributes)) {
    if (value === null || value === undefined || value === false) continue;
    if (typeof value === "function") el.addEventListener(key.replace(/^on/, ""), value);
    else el.setAttribute(key, value === true ? "" : String(value));
  }
  el.append(...children.filter((c): c is Node | string => c !== null && c !== undefined && c !== false));
  return el;
}

export const h = <K extends keyof HTMLElementTagNameMap>(tag: K, attributes: Attributes = {}, ...children: Child[]) =>
  fill(document.createElement(tag), attributes, children);

export const s = <K extends keyof SVGElementTagNameMap>(tag: K, attributes: Attributes = {}, ...children: Child[]) =>
  fill(document.createElementNS(SVG, tag), attributes, children);

export const byId = <T extends HTMLElement>(id: string): T => document.getElementById(id) as T;

/** The sign of a look. What it means is always in words beside it, or in the name of its button. */
export function sign(look: Look): SVGSVGElement {
  return s("svg", { class: "sign", "aria-hidden": "true", "data-look": look }, s("use", { href: `#sign-${look}` }));
}

export function setSign(el: SVGSVGElement, look: Look): void {
  if (el.dataset.look === look) return;
  el.dataset.look = look;
  el.firstElementChild!.setAttribute("href", `#sign-${look}`);
}

/** A part that a visitor can open. What stands beside it has to be true without it. */
export const fold = (name: Child[], ...children: Child[]) => h("details", { class: "fold" }, h("summary", {}, ...name), ...children);

/** The name of such a part under a heading, which a screen reader hears with it. */
export const more = (title: string): Child[] => ["More", h("span", { class: "hidden" }, `: ${title}`)];

/** Shows the first `most` rules that a search for `query` finds. */
export type List = (query: string, most: number) => void;

/** A sentence, with the names of rules as buttons that open them, and that of a list as one that shows it. */
export function line(parts: Line, open: (id: string) => void, list?: List): (Node | string)[] {
  const button = (text: string, onclick: () => void) => h("button", { type: "button", class: "to-rule", onclick }, text);
  return parts.map((p) => {
    if (typeof p === "string") return p;
    if ("id" in p) return button(p.text, () => open(p.id));
    return list === undefined ? p.text : button(p.text, () => list(p.find, p.most));
  });
}

/** How long the typing in a date field rests before the page says that there is no such day. */
const TYPED = 900;

/** A field for a day between two others. `go` takes every whole one that is put in. Of any other the field
 * says what is wrong with it, and which day `what` (the page, the card) still shows. */
export class DateField {
  readonly input: HTMLInputElement;
  /** What is wrong with the day, to stand beside the field. */
  readonly said: HTMLElement;
  readonly #span: string;
  readonly #what: string;
  readonly #go: (day: string) => void;
  #day = "";
  #rest: ReturnType<typeof setTimeout> | undefined;

  constructor(id: string, first: string, last: string, what: string, go: (day: string) => void) {
    this.#span = `This page goes from ${longDate(first)} to ${longDate(last)}.`;
    this.#what = what;
    this.#go = go;
    this.said = h("p", { id: `${id}-said`, class: "wrong-day", role: "status" });
    // a browser tells of a change with each figure of a year, so a wrong day may only be on its way to a right one
    const wait = () => {
      clearTimeout(this.#rest);
      this.#rest = setTimeout(() => this.#rested(), TYPED);
    };
    this.input = h("input", {
      type: "date", id, min: first, max: last, "aria-describedby": this.said.id,
      onchange: () => {
        if (this.#right()) go(this.input.value);
        else wait();
      },
      onkeydown: wait,
      onblur: () => this.#check(),
    });
  }

  /** Shows a day, and leaves alone what someone is typing if it is that day already. */
  set(day: string): void {
    this.#day = day;
    if (this.input.value !== day) this.input.value = day;
    this.#check();
  }

  #right(): boolean {
    return this.input.value !== "" && this.input.validity.valid;
  }

  /** Safari tells of a change only when the field is left: a day that was typed there counts after a rest too. */
  #rested(): void {
    if (this.#right() && this.input.value !== this.#day) this.#go(this.input.value);
    this.#check();
  }

  #check(): void {
    clearTimeout(this.#rest);
    const right = this.#right();
    const wrong = this.input.value === "" ? "There is no such day, or a part of it is missing." : this.#span;
    const text = right ? "" : `${wrong} The ${this.#what} still shows ${longDate(this.#day)}.`;
    if (this.said.textContent !== text) this.said.textContent = text;
    if (right) this.input.removeAttribute("aria-invalid");
    else this.input.setAttribute("aria-invalid", "true");
  }
}

export const reducedMotion = (): boolean => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Brings a part of the page into view, unless its top is there already, and the keyboard with it. */
export function goTo(el: HTMLElement, cursor = el): void {
  cursor.focus({ preventScroll: true });
  const { top } = el.getBoundingClientRect();
  if (top >= 0 && top < innerHeight / 2) return;
  el.scrollIntoView({ behavior: reducedMotion() ? "auto" : "smooth", block: "start" });
}

/** Puts a text on the clipboard. Where a browser does not allow it, the text is selected instead. */
export async function copyText(text: string, shown: HTMLElement): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    const range = document.createRange();
    range.selectNodeContents(shown);
    const selection = getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
    return false;
  }
}

/** Does some work, and tells whoever watches the page (a PerformanceObserver) how long it took. */
export function timed<T>(name: string, work: () => T): T {
  const start = performance.now();
  const done = work();
  performance.measure(name, { start });
  performance.clearMeasures(name); // the watcher has it, and the list would grow with every step
  return done;
}
