// The time axis of the chart: decades on the left, and from `split` on a wider part in which a day
// can be hit with a finger. One line from the first day to the last, with two slopes.
import type { Timeline } from "../shared/bundle.ts";
import { addDays, dayNumber, fromDayNumber } from "../shared/dates.ts";
import { biggestDay } from "../shared/timeline.ts";

export interface Span {
  first: string;
  split: string;
  last: string;
}

/** From the first day anything held to some months after today, or after the last of the `days` on
 * which something is known to change. The wider part begins with the year of the biggest change. */
export function spanOf(t: Timeline, days: readonly string[], today: string): Span {
  const last = [t.days.at(-1)!, ...days, today].reduce((a, b) => (a > b ? a : b));
  const turn = biggestDay(t)?.day ?? last;
  return { first: t.days[0]!, split: `${turn.slice(0, 4)}-01-01`, last: addDays(last, 92) };
}

export class TimeScale {
  readonly span: Span;
  readonly width: number;
  /** Where the wider part begins, in pixels. */
  readonly splitAt: number;
  readonly #days: [number, number, number];

  /** `share` is the part of the width that the years before `split` get. */
  constructor(span: Span, width: number, share: number) {
    this.span = span;
    this.width = width;
    this.splitAt = width * share;
    this.#days = [dayNumber(span.first), dayNumber(span.split), dayNumber(span.last)];
  }

  x(day: string): number {
    const [first, split, last] = this.#days;
    const n = Math.min(Math.max(dayNumber(day), first), last);
    return n < split
      ? ((n - first) / (split - first)) * this.splitAt
      : this.splitAt + ((n - split) / (last - split)) * (this.width - this.splitAt);
  }

  /** The day nearest to a place. */
  day(x: number): string {
    const [first, split, last] = this.#days;
    const at = Math.min(Math.max(x, 0), this.width);
    const n = at < this.splitAt
      ? first + (at / this.splitAt) * (split - first)
      : split + ((at - this.splitAt) / (this.width - this.splitAt)) * (last - split);
    return fromDayNumber(Math.round(n));
  }
}
