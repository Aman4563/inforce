// The numbers of RBI's documents: how to tell that two are the same, and which of them a rule has.
export interface Numbered {
  text: string;
  tokens: string[];
  plain: string;
}

/** The parts of a number: runs of letters and runs of figures. Without the "No." and the "Master
 * Direction" that are there in one place and not in another, without leading zeros, and with
 * "2026-2027" as "2026-27", so that "DNBR (PD) CC.No.008" and "dnbr.pd.cc 8" have the same ones. */
const tokensOf = (ref: string): string[] =>
  (
    ref
      .toUpperCase()
      .replace(/\b((?:19|20)\d\d)-(?:19|20)(\d\d)\b/g, "$1-$2")
      .replace(/\b(?:MASTER DIRECTIONS?|NOTIFICATION(?: NO\b)?)/g, " ")
      .replace(/NO(?=[^A-Z\d]*\d)/g, " ")
      .match(/[A-Z]+|\d+/g) ?? []
  ).map((t) => t.replace(/^0+(?=\d)/, ""));

export function numbered(text: string): Numbered {
  const tokens = tokensOf(text);
  return { text, tokens, plain: tokens.join("") };
}

type Refs = Readonly<Record<string, readonly string[]>>;
const known = new WeakMap<Refs, Map<string, string[]>>();

/** The numbers that other documents and RBI's lists give a rule, its own among them. */
export function given(refs: Refs, id: string): readonly string[] {
  let all = known.get(refs);
  if (all === undefined) {
    all = new Map();
    for (const [ref, ids] of Object.entries(refs)) for (const i of ids) all.set(i, [...(all.get(i) ?? []), ref]);
    known.set(refs, all);
  }
  return all.get(id) ?? [];
}

/** Those of `numbers` that are neither another spelling of one in `own` nor the end of one, nor have one as their end. */
export function others(own: readonly string[], numbers: readonly string[]): string[] {
  const has = own.map((n) => numbered(n).plain);
  const out: string[] = [];
  for (const n of numbers) {
    const { plain } = numbered(n);
    if (has.some((x) => x.endsWith(plain) || plain.endsWith(x))) continue;
    has.push(plain);
    out.push(n);
  }
  return out;
}
