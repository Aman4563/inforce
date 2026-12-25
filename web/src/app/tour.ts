// The first look moves once by itself, over the day on which the most rules changed, to today. It
// stops at any touch or key, and does not run again in this visit.
import { reducedMotion } from "./dom.ts";

const SEEN = "inforce.moved";
const WAIT = 450;
const MOVE = 2200;

function firstLook(): boolean {
  try {
    if (sessionStorage.getItem(SEEN) !== null) return false;
    sessionStorage.setItem(SEEN, "1");
    return true;
  } catch {
    return false; // without a memory it could run again and again
  }
}

/** `at` shows a place between 0, where it begins, and 1, where it ends. */
export function tour(at: (share: number) => void): void {
  if (reducedMotion() || document.hidden || !firstLook()) return at(1);
  const stops = ["pointerdown", "touchstart", "keydown", "wheel"] as const;
  const began = performance.now();
  let frame = 0;
  const end = () => {
    cancelAnimationFrame(frame);
    clearTimeout(limit);
    for (const type of stops) removeEventListener(type, end, true);
    document.removeEventListener("visibilitychange", end);
    at(1);
  };
  // a tab that draws no frames ends in time too
  const limit = setTimeout(end, WAIT + MOVE + 200);
  for (const type of stops) addEventListener(type, end, { capture: true, passive: true });
  document.addEventListener("visibilitychange", end);
  const step = (now: number) => {
    const t = Math.min(Math.max((now - began - WAIT) / MOVE, 0), 1);
    if (t === 1) return end();
    at(t < 0.5 ? 2 * t * t : 1 - (2 - 2 * t) ** 2 / 2);
    frame = requestAnimationFrame(step);
  };
  at(0);
  frame = requestAnimationFrame(step);
}
