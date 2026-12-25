// Finds a rule by its number, by words of its title, or by its date, while someone types.
import type { Data } from "./bundle.ts";
import { parseDate } from "./dates.ts";
import { shortName } from "./names.ts";

export interface Hit {
  id: string;
  held: boolean;
  by: "number" | "date" | "title";
  /** The number that fits, if one does. A rule can have several, and is shown by its first. */
  number: string | null;
}

interface Numbered {
  text: string;
  tokens: string[];
  plain: string;
}

interface Entry {
  id: string;
  held: boolean;
  date: string;
  numbers: Numbered[];
  words: string[];
}

/** The parts of a number: runs of letters and runs of figures. Without the "No." that is there in
 * one place and not in another, without leading zeros, and with "2026-2027" as "2026-27", so that
 * "DNBR (PD) CC.No.008" and "dnbr.pd.cc 8" have the same ones. */
const tokensOf = (ref: string): string[] =>
  (
    ref
      .toUpperCase()
      .replace(/\b((?:19|20)\d\d)-(?:19|20)(\d\d)\b/g, "$1-$2")
      .replace(/NO(?=[^A-Z\d]*\d)/g, " ")
      .match(/[A-Z]+|\d+/g) ?? []
  ).map((t) => t.replace(/^0+(?=\d)/, ""));

function numbered(text: string): Numbered {
  const tokens = tokensOf(text);
  return { text, tokens, plain: tokens.join("") };
}

/** The words of a text, as titles and questions have them: letters or figures. */
const wordsOf = (text: string): string[] => text.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];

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

const NONE = 9;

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

export class Finder {
  readonly #entries: Entry[];

  constructor(data: Pick<Data, "docs" | "stubs"> & { files: Pick<Data["files"], "refs"> }) {
    // the numbers that other documents and lists give a rule, besides its own
    const given = new Map<string, string[]>();
    for (const [ref, ids] of Object.entries(data.files.refs)) {
      for (const id of ids) given.set(id, [...(given.get(id) ?? []), ref]);
    }
    const numbers = (id: string, own: readonly string[]) => {
      const out = new Map<string, Numbered>();
      for (const n of [...own, ...(given.get(id) ?? [])].map(numbered)) if (!out.has(n.plain)) out.set(n.plain, n);
      return [...out.values()];
    };
    this.#entries = [
      ...[...data.docs.values()].map((d) => ({
        id: d.id, held: true, date: d.issued, numbers: numbers(d.id, d.refs),
        words: [...new Set(wordsOf(`${d.title} ${shortName(d.title)}`))],
      })),
      ...[...data.stubs.values()].map((s) => ({
        id: s.id, held: false, date: s.date ?? "", numbers: numbers(s.id, s.ref === null ? [] : [s.ref]), words: [],
      })),
    ];
  }

  /** The best `limit` of what fits, and how many there are. A whole number comes first, then a
   * part of one, then words of a title; what is held before what is not, and new before old. */
  find(query: string, limit = 12): { hits: Hit[]; total: number } {
    const words = wordsOf(query);
    if (words.length === 0) return { hits: [], total: 0 };
    const day = parseDate(query);
    const asked = numbered(query);
    const found: { hit: Hit; rank: number; date: string }[] = [];
    for (const e of this.#entries) {
      let rank = NONE;
      let hit: Pick<Hit, "by" | "number"> = { by: "date", number: null };
      if (day !== null) {
        if (e.date.startsWith(day)) rank = 0;
      } else {
        for (const n of e.numbers) {
          const own = rankOf(asked, n);
          if (own < rank) [rank, hit] = [own, { by: "number", number: n.text }];
        }
        if (rank === NONE && e.words.length > 0 && words.every((w) => e.words.some((x) => x.startsWith(w)))) {
          [rank, hit] = [5, { by: "title", number: null }];
        }
      }
      if (rank !== NONE) found.push({ hit: { id: e.id, held: e.held, ...hit }, rank, date: e.date });
    }
    found.sort(
      (a, b) =>
        a.rank - b.rank ||
        Number(b.hit.held) - Number(a.hit.held) ||
        (a.date < b.date ? 1 : a.date > b.date ? -1 : 0) ||
        (a.hit.id < b.hit.id ? -1 : 1),
    );
    return { hits: found.slice(0, limit).map((f) => f.hit), total: found.length };
  }
}
