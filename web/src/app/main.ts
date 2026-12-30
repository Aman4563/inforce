// Puts the page together: one date and one rule, and everything that shows them.
import { BundleError, type Data, type Reader, readData } from "../shared/bundle.ts";
import { Changes, type Day } from "../shared/changes.ts";
import { addDays, daysBetween, longDate, shortDate, todayInIndia } from "../shared/dates.ts";
import { Families } from "../shared/family.ts";
import { biggestDay, heldOn } from "../shared/timeline.ts";
import { count, dayLines, many, paragraphsOn, plain, withdrawal } from "../shared/words.ts";
import { about, checked } from "./about.ts";
import { Board } from "./board.ts";
import { Chart } from "./chart.ts";
import { byId, DateField, goTo, h, sign, timed } from "./dom.ts";
import { Next } from "./next.ts";
import { RuleCard } from "./rule.ts";
import { type Span, spanOf } from "./scale.ts";
import { Search } from "./search.ts";
import { tour } from "./tour.ts";

declare const __BUNDLE_HASH__: string;

/** One column, and a phone. page.css has the same two widths. */
const [COLUMN, PHONE] = [matchMedia("(max-width: 1040px)"), matchMedia("(max-width: 720px)")];

/** The date rests when it has not moved for so long. Only then is all drawn that takes longer. */
const REST = 140;

const read: Reader = async (path) => {
  const answer = await fetch(new URL(`bundle/${path}`, document.baseURI), { credentials: "omit" });
  if (!answer.ok) throw new Error(`HTTP ${answer.status}`);
  return answer.arrayBuffer();
};

/** After so many days without a new reading of RBI's site the page calls its data old. */
const OLD = 30;

/** The rule to begin with: the one of which most paragraphs change next. */
function firstRule(data: Data, changes: Changes, today: string): string {
  const next = changes.after(today, 1e6).find((d) => paragraphsOn(d) > 0) ?? changes.after("0001-01-01", 1e6).reverse().find((d) => paragraphsOn(d) > 0);
  const most = next?.changed
    .map((c) => ({ doc: c.doc, n: c.by.reduce((n, a) => n + a.named.length, 0) }))
    .sort((a, b) => b.n - a.n)[0];
  return most?.doc ?? [...data.docs.keys()][0]!;
}

/** What a day brings, as it is said below the date. */
const brings = (day: Day): string => dayLines(day).map(plain).join(" ");

class Page {
  readonly #data: Data;
  readonly #changes: Changes;
  readonly #span: Span;
  readonly #chart: Chart;
  readonly #board: Board;
  readonly #card: RuleCard;
  readonly #search: Search;
  readonly #next: Next;
  readonly #first: string;
  readonly #field: DateField;
  readonly #ask: HTMLElement;
  readonly #days = byId("days");
  readonly #asOf = byId("as-of");
  readonly #said = h("p", { class: "hidden", role: "status" });
  /** The part of the address that this page wrote or followed last. */
  #kept = location.hash;
  #today = todayInIndia(new Date());
  #on: string;
  #rule: string;
  #frame = 0;
  #rest: ReturnType<typeof setTimeout> | undefined;
  /** Does the line move, so that a screen reader hears the date from it already? */
  #dragged = false;

  constructor(data: Data) {
    this.#data = data;
    this.#changes = new Changes(data);
    this.#span = spanOf(data.timeline, this.#changes.days, this.#today);
    this.#first = firstRule(data, this.#changes, this.#today);
    const asked = this.#asked();
    this.#on = asked?.on ?? this.#today;
    this.#rule = asked?.rule ?? this.#first;

    const open = (id: string) => this.open(id);
    this.#chart = new Chart(byId("chart"), data, this.#span, this.#on, (day) => {
      this.#dragged = true;
      this.show(day);
    }, () => this.#settle(), open);
    this.#board = new Board(byId("board"), data, open);
    this.#card = new RuleCard(byId("rule"), data, this.#changes, new Families(data), this.#span, open, (day) => {
      this.show(day);
      this.#dragged = true; // the card says itself how its rule stands
      this.#settle();
    }, (query, most) => {
      this.#search.list(query, most);
      goTo(byId("find"));
    });
    this.#search = new Search(byId("find-box"), data, this.#changes, this.#first, open, (found) => {
      this.#card.fold(found !== null && !found.includes(this.#rule));
    });
    this.#next = new Next(byId("next-days"), data, this.#changes, open, (day) => {
      this.jump(day);
      goTo(byId("day"));
    });
    about(byId("about-text"), data, this.#changes, open);
    checked(byId("checked-text"), data);
    byId("credit").textContent = data.attribution;
    this.#field = new DateField("date", this.#span.first, this.#span.last, "page", (day) => this.jump(day));
    this.#ask = h("label", { class: "field-date" }, h("span", {}, "Any date"), this.#field.input);
    this.#days.append(this.#ask, this.#field.said);
    byId("day").after(this.#said);
    this.#age();
    // room for the longest of what a day may bring, so that nothing below it moves with the date
    const longest = [...new Set(this.#changes.days.map((d) => brings(this.#changes.on(d))))].sort((a, b) => b.length - a.length);
    this.#arrange();
    for (const width of [COLUMN, PHONE]) {
      width.addEventListener("change", () => {
        this.#age();
        this.#arrange();
      });
    }
    byId("day-note").after(...longest.slice(0, 8).map((text) => h("p", { class: "room", "aria-hidden": "true" }, text)));

    this.#card.show(this.#rule, this.#on);
    this.#board.mark(this.#rule);
    byId("odd").textContent = asked?.odd ?? "";
    // Back and Forward tell of it first, before the browser puts the page back to where it was
    for (const type of ["popstate", "hashchange"]) addEventListener(type, () => this.#follow());
    document.addEventListener("visibilitychange", () => this.#newDay());
    for (const a of document.querySelectorAll<HTMLAnchorElement>("a[href^='#']")) {
      a.addEventListener("click", (e) => {
        e.preventDefault(); // the address holds the date and the rule
        goTo(byId(a.hash.slice(1)), a.hash === "#find" ? byId("query") : undefined);
      });
    }
    this.#draw();
    this.#settle();
    if (asked === null) this.#tour();
  }

  /** From when the data are, on a phone in one line. Once they are old it says so in the colour of doubt. */
  #age(): void {
    const read = this.#data.timeline.as_of;
    if (read === null) return;
    const days = daysBetween(read, this.#today);
    this.#asOf.toggleAttribute("data-old", days > OLD);
    this.#asOf.replaceChildren(
      ...(days > OLD
        ? [sign("doubt"), h("span", {}, `These data are ${many(days, "day")} old: this is what RBI's site said on ${longDate(read)}. What it has published since is not in here.`)]
        : [PHONE.matches ? `RBI's site as of ${longDate(read)}, not later.`
          : `As RBI's site had it on ${longDate(read)}. What RBI has published since is not in here.`]),
    );
  }

  /** On a narrow page the chart comes right after the date, and what else belongs to the date after
   * the chart. Only that the data are old stays with the date, and on a phone always how old they are. It
   * moves in the page itself and not only to the eye, so the keys and a screen reader go through it as it is seen. */
  #arrange(): void {
    const held = document.activeElement;
    const old = this.#asOf.hasAttribute("data-old");
    const [day, notes] = [byId("day"), byId("day-note").parentElement!];
    const plot = byId("chart").querySelector(".plot")!;
    day.parentElement!.append(this.#days, ...(old ? [this.#asOf, notes] : [notes, this.#asOf]));
    if (COLUMN.matches) (old || PHONE.matches ? this.#said : plot).after(this.#asOf);
    if (PHONE.matches) plot.after(notes, this.#days);
    day.closest<HTMLElement>(".desk")!.dataset.columns = COLUMN.matches ? "1" : "2";
    if (held instanceof HTMLElement && held !== document.activeElement) held.focus({ preventScroll: true });
  }

  // ---- the date

  show(day: string): void {
    const { first, last } = this.#span;
    this.#on = day < first ? first : day > last ? last : day;
    if (this.#frame === 0) {
      this.#frame = requestAnimationFrame(() => {
        this.#frame = 0;
        this.#draw();
      });
    }
    clearTimeout(this.#rest);
    this.#rest = setTimeout(() => this.#settle(), REST);
  }

  /** Goes to a day at once, with all that is drawn for it. */
  jump(day: string): void {
    this.show(day);
    this.#dragged = false;
    this.#settle();
  }

  /** What is drawn on every step of the line. */
  #draw(): void {
    const on = this.#on;
    timed("step", () => {
      byId("day").textContent = longDate(on);
      byId("day-note").textContent = brings(this.#changes.on(on));
      this.#chart.update(on);
      this.#board.update(on);
      this.#card.drag(on);
      for (const b of this.#days.querySelectorAll<HTMLElement>("[data-day]")) b.setAttribute("aria-pressed", String(b.dataset.day === on));
      this.#field.set(on);
    });
  }

  /** What is drawn when the line rests. */
  #settle(): void {
    clearTimeout(this.#rest);
    if (this.#frame !== 0) {
      cancelAnimationFrame(this.#frame);
      this.#frame = 0;
      this.#draw();
    }
    const on = this.#on;
    this.#card.update(on);
    this.#board.settle();
    this.#next.update(on);
    this.#search.update(on);
    this.#marks();
    if (!this.#dragged) {
      const { in_force, unknown } = heldOn(this.#data.timeline, on);
      this.#said.textContent = `${longDate(on)}: ${count(in_force)} circulars not yet withdrawn, ${count(unknown)} not known.`;
    }
    this.#dragged = false;
    this.#keep();
  }

  /** The days to go to. */
  #marks(): void {
    const big = biggestDay(this.#data.timeline);
    const { n, least } = withdrawal(big ?? { circulars: 0 });
    const days: [string, string, string | null][] = [
      ["today", "Today", this.#today],
      ...(big === null ? [] : [
        ["eve", "Before the big change", addDays(big.day, -1)],
        ["big", `${count(n)}${least ? "+" : ""} withdrawn`, big.day],
      ] as [string, string, string][]),
      ["next", "Next change", this.#changes.after(this.#on, 1)[0]?.day ?? null],
    ];
    const held = document.activeElement instanceof HTMLElement ? document.activeElement.dataset.mark : undefined;
    for (const b of this.#days.querySelectorAll("button")) b.remove();
    this.#ask.before( // which stays where it is, as someone may be typing in it
      ...days.map(([key, name, day]) =>
        h(
          "button",
          {
            type: "button", "data-mark": key, "data-day": day, "aria-disabled": day === null && "true",
            "aria-pressed": day !== null && String(day === this.#on), onclick: () => day !== null && this.jump(day),
          },
          h("span", {}, name), h("strong", {}, day === null ? "None known" : shortDate(day)),
        ),
      ),
    );
    if (held) this.#days.querySelector<HTMLElement>(`[data-mark="${held}"]`)?.focus({ preventScroll: true });
  }

  /** A page left open overnight goes on with the new day, if it showed today. */
  #newDay(): void {
    const today = todayInIndia(new Date());
    if (document.hidden || today === this.#today) return;
    const follows = this.#on === this.#today;
    this.#today = today;
    this.#age();
    this.#arrange();
    if (follows) this.jump(today);
    else this.#settle();
  }

  /** From some weeks before the biggest change, over it with a short stop, to today. */
  #tour(): void {
    const big = biggestDay(this.#data.timeline)?.day ?? null;
    if (big === null || big >= this.#today) return;
    const [from, fall, today] = [addDays(big, -40), big, this.#today].map((d) => this.#chart.place(d)) as [number, number, number];
    if (today - fall < 20) return;
    tour([[0, from], [450, from], [950, fall], [1600, fall], [2700, today]], (place) => {
      this.#dragged = true; // nobody asked for it, so nobody has to hear it
      this.show(this.#chart.dayAt(place));
    }, () => {
      if (this.#on === this.#today) return;
      this.#dragged = true;
      this.show(this.#today);
    });
  }

  // ---- the rule

  /** Shows a rule that a visitor asked for. The one before is a step back away. */
  open(id: string): void {
    const other = id !== this.#rule;
    if (other) this.#keep(); // the step before has the date that was shown last
    this.#turn(id);
    this.#keep(other);
    byId("odd").textContent = "";
    goTo(this.#card.heading);
  }

  #turn(id: string): void {
    this.#rule = id;
    this.#card.show(id, this.#on);
    this.#board.mark(id);
  }

  // ---- the address of the page, which holds both

  /** What the address asks for, or null if it asks for nothing. What it lacks, or names and is not
   * here, is null; `odd` then says so. */
  #asked(): { on: string | null; rule: string | null; odd: string } | null {
    const given = new URLSearchParams(location.hash.slice(1));
    if (!given.has("date") && !given.has("rule")) return null;
    const { first, last } = this.#span;
    const [day, rule] = [given.get("date") ?? "", given.get("rule") ?? ""];
    const real = /^\d{4}-\d\d-\d\d$/.test(day) && addDays(day, 0) === day && day >= first && day <= last;
    const known = this.#data.docs.has(rule) || this.#data.stubs.has(rule);
    const odd = [
      real || !given.has("date") ? "" : `The address asks for a date that this page doesn't have: it goes from ${longDate(first)} to ${longDate(last)}. You see today.`,
      known || !given.has("rule") ? "" : "The address asks for a rule that is not in here. You see another one.",
    ];
    return { on: real ? day : null, rule: known ? rule : null, odd: odd.filter((o) => o !== "").join(" ") };
  }

  /** Writes date and rule into the address, as a step of its own if a visitor may want to go back. */
  #keep(step = false): void {
    // a new address that the browser has not told of yet
    if (location.hash !== this.#kept) return this.#follow();
    const own = [
      ...(this.#on === this.#today ? [] : [`date=${this.#on}`]),
      ...(this.#rule === this.#first ? [] : [`rule=${this.#rule}`]),
    ].join("&");
    const url = own === "" ? location.pathname + location.search : `#${own}`;
    if (own !== location.hash.slice(1)) history[step ? "pushState" : "replaceState"](null, "", url);
    this.#kept = location.hash;
  }

  /** Shows what a new address asks for: one that somebody typed, or that of an earlier step. */
  #follow(): void {
    if (location.hash === this.#kept) return;
    this.#kept = location.hash;
    const asked = this.#asked();
    if (asked === null && location.hash !== "") return; // a place on the page, nothing of ours
    byId("odd").textContent = asked?.odd ?? "";
    const rule = asked?.rule ?? this.#first;
    if (rule !== this.#rule) {
      const lost = byId("rule").contains(document.activeElement);
      this.#turn(rule);
      if (lost) this.#card.heading.focus({ preventScroll: true });
    }
    this.jump(asked?.on ?? this.#today);
  }
}

/** Other files than the page was made for could show a rule as in force that is not. So it says
 * what is wrong, and shows no rule at all. */
function refuse(e: unknown): void {
  if (!document.getElementById("app")) return; // it has said so already
  const why = e instanceof BundleError ? e.why : "fault";
  const words = {
    unreachable: ["The rules could not be loaded.", "Check your connection, then load the page again."],
    other: [
      "The rules that came with this page are not the ones it was made for.",
      "It shows none rather than a wrong one. The site may have been updated a moment ago: load the page again.",
    ],
    damaged: [
      "The rules did not arrive whole.",
      "The page checks every file and shows no rule from a damaged one. Load the page again.",
    ],
    fault: ["Something in this page is broken.", "It shows no rule rather than a wrong one. Loading it again may help."],
  }[why];
  console.error(e);
  byId("app").remove();
  document.querySelectorAll("a[href^='#']").forEach((a) => a.remove()); // they lead nowhere now
  const box = byId("trouble");
  box.hidden = false;
  box.append(
    h("div", { class: "trouble", role: "alert" },
      h("h2", {}, words[0]!), h("p", {}, words[1]!),
      h("button", { type: "button", class: "strong", onclick: () => location.reload() }, "Load again")),
  );
}

// A fault while the page is used could leave the words of one date under another. Only one in the
// page's own code counts: a browser's extension may have faults too.
addEventListener("error", ({ error }) => {
  if (error instanceof Error && error.stack?.includes(import.meta.url)) refuse(error);
});

try {
  const data = await readData(read, __BUNDLE_HASH__);
  new Page(data);
  byId("app").removeAttribute("aria-busy");
} catch (e) {
  refuse(e);
}
