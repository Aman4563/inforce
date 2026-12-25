// Why it is open whether a rule still held, where RBI ended or renewed a text and did not say what
// that meant for this copy of it (inforce/graph/texts.py).
import { longDate } from "./dates.ts";
import { type Edge, type Note, onlyAsks } from "./status.ts";
import type { Line, Part } from "./words.ts";

/** The notes that such a link gives. */
export type Question = "several";
export const isQuestion = (kind: Note["kind"]): kind is Question => kind === "several";

/** One sentence for each of the links in `edges` that ask it, or one without a name if none does.
 * `source` names the document that a link comes from. */
export function questionLines(_kind: Question, edges: readonly Edge[], source: (id: string) => Part): Line[] {
  const rest = "It doesn't name this document, so whether this one still held after that is not known.";
  const asking = edges.filter(onlyAsks);
  if (asking.length === 0) return [[`A later document ended a text that is printed here too. ${rest}`]];
  return asking.map((e) => [source(e.src), ` ended a text on ${longDate(e.effective!)} that is printed here too. ${rest}`]);
}
