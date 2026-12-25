// RBI's reference numbers: finding them in a text, and one spelling for each. A port of
// inforce/refs.py, whose comments say what each rule is for; tests/shared/refs_cases.json holds
// both to the same results.
//
// Python's \d and \w know every script, JavaScript's only ASCII, so they are written out here.
import { WHITESPACE } from "./text.ts";

const W = `[${WHITESPACE}]`;
const D = "\\p{Nd}";

const RBI_REF = new RegExp(`(?<![\\p{L}\\p{N}_/])RBI/(?:[A-Z]+/)?${D}{4}-${D}{2,4}/${D}+(?!${D})`, "gu");
/** "/<file code>/<year>", with the stray spaces and dots that RBI leaves around a slash. */
const DEPT_TAIL = new RegExp(
  `\\.?${W}?/${W}?${D}{2}[.\\-]${D}{2}[.\\-]${D}{2,3}(?:[.\\-]${D}{2,3})?(?:\\([A-Z]\\)|-[A-Z])?` +
    `${W}?/${W}?(?:19|20)${D}{2}-${W}?${D}{2,4}(?!${D})`,
  "gu",
);
const LEADING_NO = /[Nn][Oo]\.(?=[A-Za-z])/y;
const SERIAL_NO = /[Nn][Oo][.:]/y;
const BARE_SERIAL = /[Nn][Oo][.:]? ?\p{Nd}/uy;
const NO_SPACE = /[Nn][Oo][.:] $/;
const SPACES = new RegExp(`${W}+`, "gu");
const LONG_YEAR = new RegExp(
  `(?<![${D}.])((?:19|20)${D}{2})-(?:19|20)(${D}{2})(?![${D}.])`,
  "gu",
);

/** One spelling per number: no spaces, capitals, no full stop at the end, dots in the file code of
 * a department's number, and "2026-27" for "2026-2027". */
export function canonicalRef(text: string): string {
  let ref = text.replace(SPACES, "").toUpperCase().replace(/\.+$/, "");
  if (!ref.startsWith("RBI/")) {
    const parts = ref.split("/");
    if (parts.length >= 3) {
      parts[parts.length - 2] = parts[parts.length - 2]!.replaceAll("-", ".");
      ref = parts.join("/");
    }
  }
  return ref.replace(LONG_YEAR, "$1-$2");
}

const isToken = (c: string | undefined) => c !== undefined && /^[A-Za-z0-9()\-:&]$/.test(c);
const isSeparator = (c: string | undefined) => c === "." || c === "/";
/** A department's code in capitals: "DBOD", "CC", "DNBS(PD)CC". */
const isCode = (token: string) => /[A-Z]/.test(token) && !/[a-z]/.test(token);

function matchAt(re: RegExp, text: string, at: number): boolean {
  re.lastIndex = at;
  return re.test(text);
}

function tokenStart(text: string, end: number): number {
  let i = end;
  while (i > 0 && isToken(text[i - 1])) i--;
  return i;
}

/** Does the token at `start` follow a separator inside a number? */
const isChained = (text: string, start: number) => start > 0 && isSeparator(text[start - 1]);

/** Does the token at `start`, which opens a bracket, close it? */
function isClosed(text: string, start: number): boolean {
  let end = start;
  while (isToken(text[end])) end++;
  return text.slice(start, end).includes(")");
}

/** Where the department's number begins whose serial ends at `end`, or null if its code is not
 * there: a number is never given cut short. */
function prefixStart(text: string, end: number): number | null {
  let start = tokenStart(text, end);
  if (start === end) return null;
  while (start > 0) {
    const c = text[start - 1]!;
    if (isSeparator(c)) {
      let k = start - 1;
      if (k > 0 && isSeparator(text[k - 1])) k--;
      const t = tokenStart(text, k);
      if (t === k) break;
      if (c === "/" && !isChained(text, t) && !isCode(text.slice(t, k))) break;
      start = t;
      continue;
    }
    if (c !== " " || start < 2) break;
    const before = text[start - 2]!;
    if (/\p{Nd}/u.test(text[start]!) && NO_SPACE.test(text.slice(Math.max(0, start - 4), start))) {
      start -= 4;
      continue;
    }
    if (matchAt(SERIAL_NO, text, start)) {
      const k = before === "." ? start - 2 : start - 1;
      const t = tokenStart(text, k);
      if (t < k && isCode(text.slice(t, k))) {
        start = t;
        continue;
      }
    }
    if (text[start] === "(" && isClosed(text, start) && isToken(before)) {
      const t = tokenStart(text, start - 1);
      if (/[A-Za-z]/.test(text[t]!)) {
        start = t;
        continue;
      }
    }
    if (before === ".") {
      const t = tokenStart(text, start - 2);
      if (t < start - 2 && isChained(text, t)) {
        start = t;
        continue;
      }
      break;
    }
    if (!isToken(before)) break;
    const t = tokenStart(text, start - 1);
    const token = text.slice(t, start - 1);
    if (/^[A-Za-z]/.test(token) && isChained(text, t)) {
      start = t;
      continue;
    }
    if (token.startsWith("(") && token.endsWith(")")) {
      start = t;
      if (t >= 2 && text[t - 1] === " " && isToken(text[t - 2])) start = tokenStart(text, t - 1);
      continue;
    }
    break;
  }
  while (text[start] === "(" && !isClosed(text, start)) start++;
  if (matchAt(LEADING_NO, text, start)) start += 3;
  return matchAt(BARE_SERIAL, text, start) ? null : start;
}

/** Every number of RBI or one of its departments in `text`, as it is written there, in order. */
export function findRefs(text: string): string[] {
  const spans: [number, number][] = [...text.matchAll(RBI_REF)].map((m) => [m.index, m.index + m[0].length]);
  const taken = [...spans];
  for (const m of text.matchAll(DEPT_TAIL)) {
    const start = prefixStart(text, m.index);
    const end = m.index + m[0].length;
    if (start === null || !/^\p{L}/u.test(text.slice(start, start + 2))) continue;
    if (!taken.some(([a, b]) => a < end && start < b)) spans.push([start, end]);
  }
  return spans.sort((x, y) => x[0] - y[0] || x[1] - y[1]).map(([a, b]) => text.slice(a, b));
}
