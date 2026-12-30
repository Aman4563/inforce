// Finds a rule by its number, by words of its title, by its date, or by its subject, while someone types.
import type { Data } from "./bundle.ts";
import { parseDate } from "./dates.ts";
import { shortName } from "./names.ts";
import { type Numbered, given, numbered } from "./numbers.ts";

export interface Hit {
  id: string;
  held: boolean;
  by: "number" | "date" | "title" | "subject";
  /** The number that fits, if one does. A rule can have several, and is shown by its first. */
  number: string | null;
  /** By subject: the search words that fit. */
  words: string[];
}

/** One of the search words of a rule: "gold loan". */
interface Subject {
  text: string;
  words: string[];
  forms: string[];
  plain: string;
}

interface Entry {
  id: string;
  held: boolean;
  date: string;
  numbers: Numbered[];
  words: string[];
  subjects: Subject[];
  /** It changes another rule, by its title. */
  changes: boolean;
}

/** The words of a text, as titles and questions have them: letters or figures. One that is spelled with an s
 * or with a z, such as "organisation", has the s here. */
const wordsOf = (text: string): string[] => text.toLowerCase().replace(/iz(?=[aei]|\b)/g, "is").match(/[\p{L}\p{N}]+/gu) ?? [];

/** The short names that people use, and the words that the titles have for them. */
export const SHORT: Readonly<Record<string, string>> = {
  aa: "account aggregator",
  cic: "core investment company",
  hfc: "housing finance company",
  kyc: "know your customer",
  mgc: "mortgage guarantee company",
  nbfc: "non banking financial company",
  p2p: "peer to peer",
  pa: "payment aggregator",
  ppi: "prepaid payment instrument",
  spd: "standalone primary dealer",
};
/** By short name, the beginnings of its words that fit "company" and "companies" alike. */
const LONG = new Map(Object.entries(SHORT).map(([name, words]) => [name, wordsOf(words).map((w) => w.replace(/y$/, ""))]));

/** What was typed: its words, and those of one or two letters before others. These are whole words, as "co" in
 * "co-lending" is not "companies", while any other may be the beginning of one. */
interface Typed {
  words: string[];
  whole: ReadonlySet<string>;
}

const typed = (words: string[]): Typed => ({ words, whole: new Set(words.slice(0, -1).filter((w) => w.length < 3)) });

const begins = (words: readonly string[], w: string, whole = false): boolean => words.some((x) => (whole ? x === w : x.startsWith(w)));

// inforce/index/search_words.py has the same small words, and the same endings
const SMALL = new Set("a against an and at by for from in of on or the to with".split(" "));
const ITIES = /ities$/;
const ENDING = /^(.{4,}?)(?:i[sz]ations?|ations?|ments?|i[sz]ing|i[sz]e[ds]?|ings?|ies|ers?|ors?|ed|es|al|e|(?<!it)y)$/;
const PLURAL = /^(.{2,}[^s])s$/;

/** What the forms of a word have in common: "lend" for lending and lenders. */
export function form(word: string): string {
  const shorter = word.replace(ITIES, "ity").replace(ENDING, "$1").replace(PLURAL, "$1");
  return shorter === word ? word : form(shorter);
}

function subject(text: string): Subject {
  const words = wordsOf(text);
  return { text, words, forms: words.map(form), plain: words.join("") };
}

/** Whether a word that was typed, perhaps not to the end, is one of the subject in some form. */
const names = (s: Subject, w: string, asForm: string, whole: boolean): boolean => begins(s.words, w, whole) || s.forms.includes(asForm);

/** Where `asked` stands in a row in `tokens`, its last part perhaps not typed to the end. */
function placeOf(asked: string[], tokens: string[]): number {
  const last = asked.length - 1;
  const typed = asked[last] === "0" ? "" : asked[last]!; // "0" of "04", which is held as "4"
  for (let at = 0; at + last < tokens.length; at++) {
    let same = tokens[at + last]!.startsWith(typed);
    for (let i = 0; same && i < last; i++) same = tokens[at + i] === asked[i];
    if (same) return at;
  }
  return -1;
}

/** A title that has the long form of a short name comes before numbers that have its letters in them.
 * After the titles come subjects: one that is what was typed, first to the letter and then in other forms, then one that has it in a row, then one that has all
 * its words, then words of several. Only if nothing has all of it come subjects that stand in it whole. */
const [LONG_NAME, TITLE, EXACT, SAME, IN_A_ROW, SUBJECT, SEVERAL, PART, NONE] = [2.5, 5, 6, 6.2, 6.4, 6.6, 7, 8, 9];

/** How well a number fits: 0 is the whole of it, 1 its end, 2 its beginning, 3 a part, 4 a part
 * that was typed without what stands between. */
function rankOf(asked: Numbered, n: Numbered): number {
  if (asked.tokens.length === 0) return NONE;
  if (asked.plain === n.plain) return 0;
  const at = placeOf(asked.tokens, n.tokens);
  if (at >= 0) {
    const ends = at + asked.tokens.length === n.tokens.length && n.tokens.at(-1) === asked.tokens.at(-1);
    return ends ? 1 : at === 0 ? 2 : 3;
  }
  return asked.tokens.length <= 2 && asked.plain.length >= 5 && n.plain.includes(asked.plain) ? 4 : NONE;
}

/** How well a title fits: with the long form of a short name, by the beginnings of its words, or not. */
function rankOfTitle(asked: Typed, words: readonly string[]): number {
  let rank = TITLE;
  for (const w of asked.words) {
    if (LONG.get(w)?.every((x) => begins(words, x))) rank = LONG_NAME;
    else if (!begins(words, w, asked.whole.has(w))) return NONE;
  }
  return rank;
}

/** How near a subject that has all the words `own` is to them: the same, the same in other forms, in a row among others,
 * or in another order.
 * Small words don't count, and the last one may not have been typed to its end. */
function nearness(own: readonly string[], s: Subject): number {
  const words = s.words.map((w, i) => ({ w, form: s.forms[i]! })).filter(({ w }) => !SMALL.has(w));
  const fits = (at: number) => own.every((w, i) => {
    const x = words[at + i];
    return x !== undefined && (x.form === form(w) || (i === own.length - 1 && x.w.startsWith(w)));
  });
  const at = words.findIndex((_, i) => fits(i));
  if (at < 0) return SUBJECT;
  if (words.length !== own.length || words.at(-1)!.form !== form(own.at(-1)!)) return IN_A_ROW;
  return words.every(({ w }, i) => w === own[i]) ? EXACT : SAME;
}

/** How well the subjects of a rule fit, and which of them do. Words of its title may help. */
function rankOfSubjects(asked: Typed, e: Entry): [number, string[]] {
  const own = asked.words.filter((w) => !SMALL.has(w));
  if (own.length === 0 || e.subjects.length === 0) return [NONE, []];
  const forms = new Map(own.map((w) => [w, form(w)]));
  const has = (s: Subject, w: string) => names(s, w, forms.get(w)!, asked.whole.has(w));
  const all = e.subjects.filter((s) => s.plain.startsWith(asked.words.join("")) || own.every((w) => has(s, w)));
  if (all.length > 0) {
    const near = all.map((s) => ({ s, rank: nearness(own, s) })).sort((a, b) => a.rank - b.rank || a.s.words.length - b.s.words.length);
    return [near[0]!.rank, [near[0]!.s.text]];
  }
  const fit = new Set<string>();
  for (const w of own) {
    const s = e.subjects.find((x) => has(x, w));
    if (s) fit.add(s.text);
    else if (rankOfTitle({ words: [w], whole: asked.whole }, e.words) === NONE) return [NONE, []];
  }
  return fit.size > 0 ? [SEVERAL, [...fit]] : [NONE, []];
}

/** The subjects of a rule that stand whole in what was typed, and how many of the words typed they have. */
function partsOf(asked: Typed, e: Entry): [number, string[]] {
  const forms = new Set(asked.words.filter((w) => !SMALL.has(w)).map(form));
  const own = (s: Subject) => s.forms.filter((_, i) => !SMALL.has(s.words[i]!));
  const fit = e.subjects.filter((s) => own(s).every((f) => forms.has(f)));
  return [new Set(fit.flatMap(own)).size, fit.map((s) => s.text)];
}

interface Found {
  hit: Hit;
  rank: number;
  /** How many of the words typed it has, where that differs. */
  has: number;
  stands: number;
  after: number;
  date: string;
}

export class Finder {
  readonly #entries: Entry[];

  constructor(data: Pick<Data, "docs" | "stubs"> & { files: Pick<Data["files"], "refs"> }) {
    const numbers = (id: string, own: readonly string[]) => {
      const out = new Map<string, Numbered>();
      for (const n of [...own, ...given(data.files.refs, id)].map(numbered)) if (!out.has(n.plain)) out.set(n.plain, n);
      return [...out.values()];
    };
    this.#entries = [
      ...[...data.docs.values()].map((d) => ({
        id: d.id, held: true, date: d.issued, numbers: numbers(d.id, d.refs),
        words: [...new Set(wordsOf(`${d.title} ${shortName(d.title)}`))],
        subjects: (d.search_words ?? []).map(subject), changes: /\bamendment\b/i.test(d.title),
      })),
      ...[...data.stubs.values()].map((s) => ({
        id: s.id, held: false, date: s.date ?? "", numbers: numbers(s.id, s.ref === null ? [] : [s.ref]), words: [],
        subjects: [], changes: false,
      })),
    ];
  }

  /** The best `limit` of what fits, how many there are, how many of them fit by their subject only, and
   * whether they have only a `part` of what was typed. A whole number comes first, then a part of one, then
   * words of a title, then the subject, the nearest first; what is held before what is not, and new before old. Of those found by
   * title or by subject the ones with the lowest `standing` come first, and by subject a rule before those
   * that change one. */
  find(
    query: string, limit = 12, standing: (id: string) => number = () => 0,
  ): { hits: Hit[]; total: number; by_subject: number; part: boolean } {
    const words = typed(wordsOf(query));
    if (words.words.length === 0) return { hits: [], total: 0, by_subject: 0, part: false };
    const day = parseDate(query);
    const asked = numbered(query);
    const found: Found[] = [];
    const add = (e: Entry, hit: Pick<Hit, "by" | "number" | "words">, rank: number, has = 0) => found.push({
      hit: { id: e.id, held: e.held, ...hit }, rank, has, stands: ["title", "subject"].includes(hit.by) ? standing(e.id) : 0,
      after: Number(hit.by === "subject" && e.changes), date: e.date,
    });
    for (const e of this.#entries) {
      let rank = NONE;
      let hit: Pick<Hit, "by" | "number" | "words"> = { by: "date", number: null, words: [] };
      if (day !== null) {
        if (e.date.startsWith(day)) rank = 0;
      } else {
        for (const n of e.numbers) {
          const own = rankOf(asked, n);
          if (own < rank) [rank, hit] = [own, { by: "number", number: n.text, words: [] }];
        }
        const title = rankOfTitle(words, e.words);
        if (title < rank) [rank, hit] = [title, { by: "title", number: null, words: [] }];
        if (rank === NONE) {
          const [by, fit] = rankOfSubjects(words, e);
          [rank, hit] = [by, { by: "subject", number: null, words: fit }];
        }
      }
      if (rank !== NONE) add(e, hit, rank);
    }
    if (found.length === 0 && day === null) {
      for (const e of this.#entries) {
        const [has, fit] = partsOf(words, e);
        if (has > 0) add(e, { by: "subject", number: null, words: fit }, PART, has);
      }
    }
    found.sort(
      (a, b) =>
        a.rank - b.rank ||
        b.has - a.has ||
        a.stands - b.stands ||
        a.after - b.after ||
        Number(b.hit.held) - Number(a.hit.held) ||
        (a.date < b.date ? 1 : a.date > b.date ? -1 : 0) ||
        (a.hit.id < b.hit.id ? -1 : 1),
    );
    return {
      hits: found.slice(0, limit).map((f) => f.hit), total: found.length,
      by_subject: found.filter((f) => f.hit.by === "subject").length, part: found[0]?.rank === PART,
    };
  }
}
