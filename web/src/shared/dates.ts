// Days as "2027-04-01", and as numbers to draw and count with. No local time anywhere: a day is
// the same for every visitor.
const DAY = 86_400_000;
const MONTHS = [
  "January", "February", "March", "April", "May", "June", "July", "August", "September",
  "October", "November", "December",
];

const iso = (year: number, month: number, day: number): string =>
  `${String(year).padStart(4, "0")}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;

/** The three numbers of a day, or null if there is no such day. */
function realDay(year: number, month: number, day: number): string | null {
  const t = new Date(Date.UTC(year, month - 1, day));
  return t.getUTCMonth() === month - 1 && t.getUTCDate() === day ? iso(year, month, day) : null;
}

const parts = (day: string): [number, number, number] =>
  day.split("-").map(Number) as [number, number, number];

/** Days since 1 January 1970. */
export function dayNumber(day: string): number {
  const [y, m, d] = parts(day);
  return Date.UTC(y, m - 1, d) / DAY;
}

export function fromDayNumber(n: number): string {
  const t = new Date(n * DAY);
  return iso(t.getUTCFullYear(), t.getUTCMonth() + 1, t.getUTCDate());
}

export const addDays = (day: string, n: number): string => fromDayNumber(dayNumber(day) + n);
export const daysBetween = (from: string, to: string): number => dayNumber(to) - dayNumber(from);

/** The same day of a later year, and 1 March for a 29 February that the year does not have. */
export function yearsAfter(day: string, years: number): string {
  const [y, m, d] = parts(day);
  return fromDayNumber(Date.UTC(y + years, m - 1, d) / DAY);
}

/** The first 1 July after a day. */
export function nextJuly(day: string): string {
  const july = iso(parts(day)[0], 7, 1);
  return day < july ? july : yearsAfter(july, 1);
}

/** The day it is in India, where RBI's rules begin and end. */
export function todayInIndia(now: Date): string {
  const given = new Intl.DateTimeFormat("en", {
    timeZone: "Asia/Kolkata", year: "numeric", month: "numeric", day: "numeric",
  }).formatToParts(now);
  const n = (type: string) => Number(given.find((p) => p.type === type)!.value);
  return iso(n("year"), n("month"), n("day"));
}

/** "28 November 2025" */
export function longDate(day: string): string {
  const [y, m, d] = parts(day);
  return `${d} ${MONTHS[m - 1]} ${y}`;
}

/** "28 Nov 2025" */
export function shortDate(day: string): string {
  const [y, m, d] = parts(day);
  return `${d} ${MONTHS[m - 1]!.slice(0, 3)} ${y}`;
}

/** The first days of the months after `from`, up to `to`; `from` counts if it is one. */
export function monthsIn(from: string, to: string): string[] {
  const out: string[] = [];
  let [y, m] = parts(from);
  for (;;) {
    const day = iso(y, m, 1);
    if (day > to) return out;
    if (day >= from) out.push(day);
    [y, m] = m === 12 ? [y + 1, 1] : [y, m + 1];
  }
}

/** A day ("2025-11-28") or a month ("2025-11") that a text names, and nothing else, or null. The
 * day comes before the month in figures, as RBI writes them. */
export function parseDate(text: string): string | null {
  const t = text.trim().replace(/\s+/g, " ");
  let m = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(t);
  if (m) return realDay(Number(m[1]), Number(m[2]), Number(m[3]));
  m = /^(\d{1,2})([./-])(\d{1,2})\2(\d{4})$/.exec(t);
  if (m) return realDay(Number(m[4]), Number(m[3]), Number(m[1]));
  const month = (name: string) =>
    name.length < 3 ? 0 : MONTHS.findIndex((x) => x.toLowerCase().startsWith(name.toLowerCase())) + 1;
  m = /^(\d{1,2})(?:st|nd|rd|th)? ([a-z]+)\.?,? (\d{4})$/i.exec(t);
  if (m && month(m[2]!)) return realDay(Number(m[3]), month(m[2]!), Number(m[1]));
  m = /^([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?,? (\d{4})$/i.exec(t);
  if (m && month(m[1]!)) return realDay(Number(m[3]), month(m[1]!), Number(m[2]));
  m = /^([a-z]+)\.?,? (\d{4})$/i.exec(t);
  if (m && month(m[1]!)) return iso(Number(m[2]), month(m[1]!), 1).slice(0, 7);
  return null;
}
