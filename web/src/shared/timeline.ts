// How many circulars held on a day, and how many RBI withdrew on one, from the data files.
import type { Timeline } from "./bundle.ts";

/** How many circulars RBI withdrew on a day: those that we can tell apart, and RBI's own count. */
export type Withdrawal = Timeline["withdrawn"][number];

export interface Held {
  in_force: number;
  unknown: number;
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

export function heldOn(t: Timeline, day: string): Held {
  const i = stepsAt(t.days, day);
  return { in_force: t.in_force[i] ?? 0, unknown: t.unknown[i] ?? 0 };
}

/** The day on which RBI withdrew the most, if its lists give one. */
export function biggestDay(t: Timeline): Withdrawal | null {
  return t.withdrawn.reduce<Withdrawal | null>((most, w) => (most === null || w.circulars > most.circulars ? w : most), null);
}
