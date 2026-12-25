// One way to write a text, for comparing: a port of `normalize` in inforce/textnorm.py.
// tests/shared/normalize_cases.json holds both to the same results.

/** The Unicode White_Space characters, listed, so that this and the Python code agree on each. */
export const WHITESPACE =
  "\t\n\v\f\r \x85\xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a" +
  "\u2028\u2029\u202f\u205f\u3000";

const PUNCTUATION: [RegExp, string][] = [
  [/[\u2018\u2019\u201a\u201b\u2032\u2035]/g, "'"],
  [/[\u201c\u201d\u201e\u201f\u2033\u2036]/g, '"'],
  [/[\u2010-\u2015\u2212]/g, "-"],
];
// zero-width characters, soft hyphen, marks for the direction of writing, invisible operators
const INVISIBLE =
  /[\u200b-\u200d\u2060\ufeff\u180e\xad\u061c\u200e\u200f\u202a-\u202e\u2061-\u2064\u2066-\u2069]/g;
const SPACES = new RegExp(`[${WHITESPACE}]+`, "g");

export function normalize(text: string): string {
  let out = text.normalize("NFKC");
  for (const [found, plain] of PUNCTUATION) out = out.replace(found, plain);
  return out.replace(INVISIBLE, "").replace(SPACES, " ").replace(/^ | $/g, "");
}
