// Why it is open whether a rule still held, where RBI ended or renewed a text and did not say what
// that meant for this copy of it (inforce/graph/texts.py, inforce/graph/editions.py).
import { longDate } from "./dates.ts";
import { type Edge, type Note, onlyAsks } from "./status.ts";
import type { Line, Part } from "./words.ts";

/** The kinds of note that such a link gives: a text ended that several documents hold, and the next
 * yearly edition of this one is out. */
export type Question = Extract<Note["kind"], "several" | "edition">;

/** The sentence for a note of the kind, one for each link in `edges` that ended a text. `by` is the
 * later edition that the note names, and `source` names a document in words. */
export function questionLines(
  kind: Question, edges: readonly Edge[], source: (id: string) => Part, by?: string,
): Line[] {
  if (kind === "edition") {
    const rest = "RBI doesn't say when this one stopped applying.";
    return [by === undefined ? [`A later edition exists. ${rest}`] : ["A later edition exists: ", source(by), `. ${rest}`]];
  }
  const rest = "It doesn't say what that means for this document, so whether this one still held after that is not known.";
  const ending = edges.filter((e) => e.type === "MAY_REPEAL" && onlyAsks(e));
  if (ending.length === 0) return [[`A later document ended a text that is printed here too. ${rest}`]];
  return ending.map((e) => [
    `On ${longDate(e.effective!)} RBI ended a text that is printed here too, as `, source(e.src), ` shows. ${rest}`,
  ]);
}
