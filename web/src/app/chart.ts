// How many circulars had begun and were not yet withdrawn over the years, with the chosen date as a
// line that can be dragged, or moved with the keys. It doesn't call them in force: RBI withdrew most
// of them long after some had become obsolete.
import type { Data } from "../shared/bundle.ts";
import { addDays, dayNumber, fromDayNumber, longDate, monthsIn, shortDate } from "../shared/dates.ts";
import { biggestDay, heldOn } from "../shared/timeline.ts";
import { apartLine, count, many, missingLine, withdrawal } from "../shared/words.ts";
import { fold, h, line, s } from "./dom.ts";
import { type Span, TimeScale } from "./scale.ts";

/** Room below the plot for the years. That above it, for the numbers at the line, is `--room` in page.css. */
const BOTTOM = 34;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Round numbers from 0 to at least `most`, four to six of them. */
export function ticks(most: number): number[] {
  const rough = Math.max(most, 1) / 5;
  const ten = 10 ** Math.floor(Math.log10(rough));
  const step = Math.max(1, [1, 2, 5, 10].map((k) => k * ten).find((k) => k >= rough)!);
  const out = [0];
  while (out.at(-1)! < most) out.push(out.at(-1)! + step);
  return out;
}

export class Chart {
  readonly #data: Data;
  readonly #span: Span;
  readonly #set: (day: string) => void;
  readonly #plot: HTMLElement;
  readonly #handle: HTMLElement;
  readonly #flag: HTMLElement;
  readonly #story: HTMLElement | null;
  readonly #ends: () => void;
  #scale!: TimeScale;
  #past: SVGRectElement | null = null;
  #on: string;

  /** `set` takes the day that a visitor moves the line to, `ends` hears when they let go, and `open`
   * takes a rule that they want to see. */
  constructor(
    root: HTMLElement, data: Data, span: Span, on: string, set: (day: string) => void, ends: () => void,
    open: (id: string) => void,
  ) {
    this.#data = data;
    this.#span = span;
    this.#set = set;
    this.#ends = ends;
    this.#on = on;
    const t = data.timeline;
    const big = biggestDay(t);
    this.#handle = h(
      "div",
      {
        class: "handle", role: "slider", tabindex: 0, "aria-label": "Date", "aria-orientation": "horizontal",
        "aria-valuemin": dayNumber(span.first), "aria-valuemax": dayNumber(span.last),
      },
      h("span", { class: "grip", "aria-hidden": "true" }, s("svg", { viewBox: "0 0 24 24" }, s("path", { d: "M9 7l-5 5 5 5M15 7l5 5-5 5" }))),
    );
    this.#flag = h("div", { class: "flag", "aria-hidden": "true" });
    const { n, least } = withdrawal(big ?? { circulars: 0 });
    this.#story =
      big === null || big.circulars < 2
        ? null
        : h(
            "p", { class: "story", "aria-hidden": "true" },
            least && "at least ", h("strong", { class: "num" }, count(n)), "withdrawn on ", h("span", {}, longDate(big.day)),
          );
    this.#plot = h("div", { class: "plot" });
    const counted = (...text: (Node | string)[]) => h("p", { class: "counted" }, ...text);
    const meaning =
      "“Not yet withdrawn” means begun, and not ended by anything that we found. Such a circular may not have applied any more." +
      (big === null || big.circulars < 2
        ? ""
        : ` RBI withdrew ${count(big.circulars)} of them only on ${longDate(big.day)}: its new Directions have taken in what they said, ` +
          "or they had become obsolete.");
    root.replaceChildren(
      h(
        "figcaption", {},
        h("h3", {}, "Circulars not yet withdrawn ", h("span", { class: "of" }, `of the ${count(t.known)} we know of`)),
        h(
          "ul", { class: "keys" },
          h("li", {}, h("span", { class: "key in-force", "aria-hidden": "true" }), "Not yet withdrawn"),
          h("li", {}, h("span", { class: "key not-known", "aria-hidden": "true" }), "Not known"),
        ),
      ),
      this.#plot,
      h("p", { class: "counted meaning" }, meaning),
      fold(["What is counted here"], counted(
        `This counts RBI's lists of withdrawn circulars and the ${many(data.docs.size, "page")} held here, which means ` +
          `that a program read them. ${apartLine(t.withdrawn)}`,
      ),
      counted(
        "Rules in force for banks and other firms are not in it, so the fall looks deeper than it was. ",
        ...line(missingLine(data), open),
      ),
      counted(
        "“Not known” are mostly circulars that RBI lists as withdrawn without giving the day. " +
          `The years from ${span.split.slice(0, 4)} on are drawn wider.`,
      )),
      this.#table(big?.day ?? null),
    );
    this.#listen();
    new ResizeObserver(() => this.#draw()).observe(this.#plot);
    this.#draw();
  }

  // ---- the drawing

  #draw(): void {
    const width = this.#plot.clientWidth;
    const height = this.#plot.clientHeight;
    if (width === 0 || height === 0) return;
    const t = this.#data.timeline;
    const scale = new TimeScale(this.#span, width, width < 600 ? 0.32 : 0.4);
    this.#scale = scale;
    const most = Math.max(...t.in_force.map((n, i) => n + t.unknown[i]!));
    const marks = ticks(most);
    const room = parseFloat(getComputedStyle(this.#plot).getPropertyValue("--room"));
    const base = height - BOTTOM;
    const y = (n: number) => base - (n / marks.at(-1)!) * (base - room);

    // one value for each pixel is all that can be seen; a day at which many end falls between two
    const at = Array.from({ length: Math.floor(width) + 1 }, (_, x) => ({ x, ...heldOn(t, scale.day(x)) }));
    const top = at.map((p) => `${p.x},${y(p.in_force).toFixed(1)}`).join("L");
    const upper = at.map((p) => `${p.x},${y(p.in_force + p.unknown).toFixed(1)}`);
    const area = `M0,${base}L${top}L${at.at(-1)!.x},${base}Z`;
    const band = `M${top}L${[...upper].reverse().join("L")}Z`;

    this.#past = s("rect", { x: 0, y: 0, height });
    const line = (x: number, name: string) => s("line", { class: name, x1: x, x2: x, y1: room, y2: base });
    const svg = s(
      "svg", { width, height, viewBox: `0 0 ${width} ${height}`, "aria-hidden": "true" },
      s(
        "defs", {},
        s("clipPath", { id: "past" }, this.#past),
        s(
          "pattern", { id: "hatch", width: 6, height: 6, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
          s("rect", { class: "hatch-ground", width: 6, height: 6 }), s("line", { class: "hatch-line", x1: 0, x2: 0, y1: 0, y2: 6 }),
        ),
      ),
      ...marks.slice(1).map((n) => s("line", { class: "grid", x1: 0, x2: width, y1: y(n), y2: y(n) })),
      s("path", { class: "area", d: area }),
      s("path", { class: "area past", d: area, "clip-path": "url(#past)" }),
      s("path", { class: "band", d: band }),
      s("path", { class: "top-line", d: `M${top}` }),
      line(scale.splitAt, "split"),
      s("line", { class: "base", x1: 0, x2: width, y1: base, y2: base }),
      ...marks.slice(1).filter((_, i, all) => all.length < 5 || i % 2 === 1).map((n) => s("text", { class: "tick", x: 0, y: y(n) - 5 }, count(n))),
      ...this.#years(scale, base),
    );
    const held = document.activeElement === this.#handle;
    this.#plot.replaceChildren(svg, ...(this.#story ? [this.#story] : []), this.#flag, this.#handle);
    if (held) this.#handle.focus({ preventScroll: true });
    this.#place();
    this.update(this.#on);
  }

  #years(scale: TimeScale, base: number): SVGElement[] {
    const { first, split, last } = this.#span;
    const label = (x: number, text: string, name = "") =>
      s("text", { class: `year ${name}`, x, y: base + 20, "text-anchor": x > scale.width - 24 ? "end" : "start" }, text);
    const tick = (x: number, long: boolean) => s("line", { class: "base", x1: x, x2: x, y1: base, y2: base + (long ? 7 : 4) });
    const out: SVGElement[] = [];
    // decades, as many as there is room for before the wider part
    const every = [10, 20, 50].find((n) => scale.x(`${Number(split.slice(0, 4)) - 1}-01-01`) - scale.x(`${Number(split.slice(0, 4)) - 1 - n}-01-01`) >= 46) ?? 100;
    for (let year = Math.ceil(Number(first.slice(0, 4)) / every) * every; `${year}-01-01` < split; year += every) {
      const x = scale.x(`${year}-01-01`);
      out.push(tick(x, true));
      if (x + 36 < scale.splitAt) out.push(label(x, String(year)));
    }
    const months = monthsIn(split, last);
    const wide = months.length > 1 ? scale.x(months[1]!) - scale.x(months[0]!) : 0;
    for (const month of months) {
      const [year, m] = [month.slice(0, 4), Number(month.slice(5, 7))];
      const x = scale.x(month);
      out.push(tick(x, m === 1));
      if (m === 1) out.push(label(x, year, "main"));
      else if (m % 3 === 1 && wide * 3 >= 46 && x < scale.width - 24) out.push(label(x, MONTHS[m - 1]!));
    }
    return out;
  }

  /** Puts the words about the biggest day beside its fall, if there is room under the line. */
  #place(): void {
    const big = biggestDay(this.#data.timeline);
    if (!this.#story || !big) return;
    const x = this.#scale.x(big.day);
    this.#story.hidden = x < 250;
    this.#story.style.right = `${this.#scale.width - x + 14}px`;
  }

  // ---- the line

  /** The day as a place on the axis, and the other way round, for whoever moves the line. */
  place(day: string): number {
    return this.#scale?.x(day) ?? 0;
  }
  dayAt(place: number): string {
    return this.#scale?.day(place) ?? this.#on;
  }

  update(on: string): void {
    this.#on = on;
    if (!this.#past) return;
    const { in_force, unknown } = heldOn(this.#data.timeline, on);
    const x = this.#scale.x(on);
    this.#past.setAttribute("width", String(x));
    this.#handle.style.transform = `translateX(${x}px)`;
    this.#flag.replaceChildren(h("span", { class: "flag-day" }, shortDate(on)), h("strong", { class: "num" }, count(in_force)), " not yet withdrawn", h("span", {}, `${count(unknown)} not known`));
    const wide = this.#flag.offsetWidth;
    this.#flag.style.transform = `translateX(${Math.min(Math.max(x - wide / 2, 0), this.#scale.width - wide)}px)`;
    this.#handle.setAttribute("aria-valuenow", String(dayNumber(on)));
    this.#handle.setAttribute(
      "aria-valuetext", `${longDate(on)}: ${many(in_force, "circular")} not yet withdrawn, ${count(unknown)} not known`);
  }

  #listen(): void {
    const plot = this.#plot;
    let grab: { from: number; offset: number; moved: boolean } | null = null;
    const at = (e: PointerEvent) => e.clientX - plot.getBoundingClientRect().left;
    const big = biggestDay(this.#data.timeline)?.day ?? null;
    const move = (e: PointerEvent) => {
      const x = at(e) + grab!.offset;
      const day = this.#scale.day(x);
      // a pixel is some days wide: close to the biggest change it is that day, or the one before
      const off = big === null ? Infinity : x - this.#scale.x(big);
      this.#set(Math.abs(off) > 5 ? day : off < 0 ? addDays(big!, -1) : big!);
    };
    plot.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      const line = this.#scale.x(this.#on);
      const near = Math.abs(line - at(e)) <= 24;
      // a finger may be about to scroll the page: it moves the line once it goes sideways, or lifts
      grab = { from: e.clientX, offset: near ? line - at(e) : 0, moved: e.pointerType !== "touch" };
      plot.setPointerCapture(e.pointerId);
      plot.classList.add("held");
      if (grab.moved && !near) move(e);
      this.#handle.focus({ preventScroll: true });
      e.preventDefault();
    });
    plot.addEventListener("pointermove", (e) => {
      if (!grab) return;
      grab.moved ||= Math.abs(e.clientX - grab.from) > 4;
      if (grab.moved) move(e);
    });
    const drop = (e: PointerEvent) => {
      if (!grab) return;
      if (e.type === "pointerup" && !grab.moved) move(e);
      grab = null;
      plot.classList.remove("held");
      this.#ends();
    };
    plot.addEventListener("pointerup", drop);
    plot.addEventListener("pointercancel", drop);
    this.#handle.addEventListener("keydown", (e) => {
      const { first, last } = this.#span;
      const by = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1, PageDown: -30, PageUp: 30 }[e.key];
      const day = by !== undefined ? addDays(this.#on, by) : e.key === "Home" ? first : e.key === "End" ? last : null;
      if (day === null || e.altKey || e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      this.#set(fromDayNumber(Math.min(Math.max(dayNumber(day), dayNumber(first)), dayNumber(last))));
      this.#ends();
    });
  }

  // ---- the same in a table

  #table(big: string | null): HTMLElement {
    const t = this.#data.timeline;
    const { first, last } = this.#span;
    const days = new Set<string>([first]);
    for (let year = Number(first.slice(0, 4)) + 1; `${year}-01-01` <= last; year++) days.add(`${year}-01-01`);
    if (big !== null) for (const d of [addDays(big, -1), big]) days.add(d);
    const rows = () =>
      [...days].sort().map((day) => {
        const { in_force, unknown } = heldOn(t, day);
        return h("tr", {}, h("th", { scope: "row" }, longDate(day)), h("td", {}, count(in_force)), h("td", {}, count(unknown)));
      });
    const body = h("tbody");
    const details = h(
      "details", { class: "as-table", ontoggle: () => body.childElementCount || body.append(...rows()) },
      h("summary", {}, "These numbers as a table"),
      h(
        "div", { class: "scroll", tabindex: 0, role: "group", "aria-label": "Circulars not yet withdrawn, as a table" },
        h(
          "table", {},
          h("thead", {}, h("tr", {}, h("th", { scope: "col" }, "On"), h("th", { scope: "col" }, "Not yet withdrawn"), h("th", { scope: "col" }, "Not known"))),
          body,
        ),
      ),
    );
    return details;
  }
}
