// The first look moves once by itself, over the day on which the most rules changed, to today. It
// stops at any touch or key, and does not run again in this visit.
import { reducedMotion } from "./dom.ts";

const SEEN = "inforce.moved";

function firstLook(): boolean {
  try {
    if (sessionStorage.getItem(SEEN) !== null) return false;
    sessionStorage.setItem(SEEN, "1");
    return true;
  } catch {
    return false; // without a memory it could run again and again
  }
}

/** A place on the way, and when to be there, in milliseconds from the start. */
export type Stop = [when: number, place: number];

/** Where on the way it is at a time. It starts and ends each part softly. */
export function placeAt(way: readonly Stop[], time: number): number {
  const next = way.findIndex(([when]) => when > time);
  if (next === -1) return way.at(-1)![1];
  if (next === 0) return way[0]![1];
  const [[from, a], [to, b]] = [way[next - 1]!, way[next]!];
  const t = (time - from) / (to - from);
  return a + (b - a) * (t < 0.5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2);
}

/** Moves along the way, and says so at each step. `end` is called once, at the end or when a
 * visitor takes over, or at once if nothing is to move. */
export function tour(way: readonly Stop[], show: (place: number) => void, end: () => void): void {
  if (reducedMotion() || document.hidden || !firstLook()) return end();
  const stops = ["pointerdown", "touchstart", "keydown", "wheel"] as const;
  const length = way.at(-1)![0];
  const began = performance.now();
  let frame = 0;
  const stop = () => {
    cancelAnimationFrame(frame);
    clearTimeout(limit);
    for (const type of stops) removeEventListener(type, stop, true);
    document.removeEventListener("visibilitychange", stop);
    end();
  };
  // a tab that draws no frames ends in time too
  const limit = setTimeout(stop, length + 200);
  for (const type of stops) addEventListener(type, stop, { capture: true, passive: true });
  document.addEventListener("visibilitychange", stop);
  const step = (now: number) => {
    const time = Math.max(now - began, 0);
    if (time >= length) return stop();
    show(placeAt(way, time));
    frame = requestAnimationFrame(step);
  };
  show(way[0]![1]);
  frame = requestAnimationFrame(step);
}
