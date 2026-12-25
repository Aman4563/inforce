// What a rule is called on the page. A held rule has a title. One that is not held has only its
// number and date (docs/decisions/0005-web-files.md says why).
import type { Data } from "./bundle.ts";
import { longDate } from "./dates.ts";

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

type Known = Pick<Data, "docs" | "stubs">;

/** RBI's number for a rule, the first if it has more, or null. */
export function numberOf(data: Known, id: string): string | null {
  return data.docs.get(id)?.refs[0] ?? data.stubs.get(id)?.ref ?? null;
}

export function nameOf(data: Known, id: string): string {
  const doc = data.docs.get(id);
  if (doc) return shortName(doc.title);
  const stub = data.stubs.get(id);
  if (!stub) return id;
  if (stub.ref !== null) return stub.ref;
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
