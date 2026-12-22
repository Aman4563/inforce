// Test only: the search tokenizer in JavaScript, so that the Python one can be checked against it.
//
//   node tests/node/tokenize.mjs < texts.json
//
// Reads a JSON list of texts and prints the list of their tokens. The rules are in
// inforce/index/tokenize.py, and those of the normalisation in inforce/textnorm.py.
import { readFileSync } from "node:fs";

const stopwords = new Set(
  readFileSync(new URL("../../inforce/index/stopwords.txt", import.meta.url), "utf8")
    .split(/\s+/)
    .filter(Boolean),
);
const DROP =
  /[\u200b\u200c\u200d\u2060\ufeff\u180e\u00ad\u061c\u200e\u200f\u202a-\u202e\u2061-\u2064\u2066-\u2069]/g;
const SPACES =
  /[\t\n\v\f\r \u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+/g;
const AMOUNT =
  /(?<![0-9a-z])(?<![0-9][.,/])(?:[0-9]{1,2}(?:,[0-9]{2})*,[0-9]{3}|[0-9]{1,3}(?:,[0-9]{3})+)(?![0-9a-z])(?![,/][0-9])/g;

// Quotes and dashes all split words, so their folding needs no step of its own here.
const normalize = (s) => s.normalize("NFKC").replace(DROP, "").replace(SPACES, " ");

const tokenize = (text) =>
  (
    normalize(text)
      .toLowerCase()
      .replace(AMOUNT, (m) => m.replaceAll(",", ""))
      .match(/[a-z0-9]+/g) ?? []
  ).filter((t) => (t.length >= 2 || /^[0-9]$/.test(t)) && !stopwords.has(t));

console.log(JSON.stringify(JSON.parse(readFileSync(0, "utf8")).map(tokenize)));
