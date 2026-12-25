// The time axis of the chart: decades on the left, and from `split` on a wider part in which a day
// can be hit with a finger. One line from the first day to the last, with two slopes.
import { dayNumber, fromDayNumber } from "../shared/dates.ts";

export interface Span {
  first: string;
  split: string;
  last: string;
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

/** The place in `days`, which are in order, of the last one that is not after `day`, or -1. */
export function stepsAt(days: readonly string[], day: string): number {
  let [low, high] = [0, days.length];
  while (low < high) {
    const mid = (low + high) >> 1;
    if (days[mid]! <= day) low = mid + 1;
    else high = mid;
  }
  return low - 1;
}
