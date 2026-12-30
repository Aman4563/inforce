// What a rule is called on the page. A held rule has a title. One that is not held has only its
// number and date (docs/decisions/0005-web-files.md says why).
import type { Data } from "./bundle.ts";
import { longDate } from "./dates.ts";
import { given, others } from "./numbers.ts";

const LISTS: Record<string, string> = {
  "rbi:list:wd_dor": "its Department of Regulation",
  "rbi:list:wd_dos": "its Department of Supervision",
  "rbi:list:wd_rra": "its Regulations Review Authority",
};

/** A title without "Reserve Bank of India (…)" around it and "(Updated as on …)" behind it. */
export function shortName(title: string): string {
  const own = title.replace(/\s*\((?:updated|amended) (?:as on|up ?to) [^()]*\)\s*$/i, "");
  const m =
    /^Reserve Bank of India \((.+)\)[\s-]*(?:Directions, (?=[A-Z]))?((?:[A-Z][a-z]+ )*Directions, \d{4})$/.exec(own);
  if (!m) return own;
  return `${m[1]!.replace(/^Non-Banking Financial Companies\s*[-–]\s*/, "")} ${m[2]}`;
}

export type Known = Pick<Data, "docs" | "stubs"> & { files: Pick<Data["files"], "refs"> };

/** The numbers of a rule: its `own`, from its page or its row in a list, and those `given` to it elsewhere, by
 * which a search finds it too. */
export function numbersOf(data: Known, id: string): { own: readonly string[]; given: readonly string[] } {
  const ref = data.stubs.get(id)?.ref ?? null;
  const own = data.docs.get(id)?.refs ?? (ref === null ? [] : [ref]);
  return { own, given: others(own, given(data.files.refs, id)) };
}

/** RBI's number for a rule, the first if it has more, or null. */
export function numberOf(data: Known, id: string): string | null {
  const { own, given } = numbersOf(data, id);
  return own[0] ?? given[0] ?? null;
}

export function nameOf(data: Known, id: string): string {
  const doc = data.docs.get(id);
  if (doc) return shortName(doc.title);
  const stub = data.stubs.get(id);
  if (!stub) return id;
  const number = numberOf(data, id);
  if (number !== null) return number;
  return stub.date === null
    ? "A circular (number and date not known)"
    : `A circular of ${longDate(stub.date)} (number not known)`;
}

/** What to call whatever ended or changed a rule: its number, its name, which of RBI's lists, or
 * the number of a page that we know of and have not read. */
export function labelOf(data: Known, id: string): string {
  if (id in LISTS) return `RBI's list of circulars withdrawn by ${LISTS[id]}`;
  if (data.docs.has(id) || data.stubs.has(id)) return numberOf(data, id) ?? nameOf(data, id);
  const page = /^rbi:(?:md|nt):(\d+)$/.exec(id);
  return page ? `RBI's page ${page[1]}` : "a document that we don't know";
}
