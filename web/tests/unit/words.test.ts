// The sentences of the page. None may lose a date or a doubt, or show a name that only the code uses.
import assert from "node:assert/strict";
import { before, test } from "node:test";
import { type Data, graphOf, readData } from "../../src/shared/bundle.ts";
import { type Amending, Changes, type Day } from "../../src/shared/changes.ts";
import { addDays, longDate, shortDate } from "../../src/shared/dates.ts";
import { Families, type Relative } from "../../src/shared/family.ts";
import { type Seen, see } from "../../src/shared/look.ts";
import { labelOf } from "../../src/shared/names.ts";
import { type Edge, type Note, noteText, onlyAsks } from "../../src/shared/status.ts";
import {
  amendingText, apartLine, coversText, dayLines, doubts, foundText, inDays, laterLine, lifeText, type Line, listsLine,
  noteLine, nothingLine, openFrom, paragraphsText, pastLine, plain, readLine, relativeText, stepLine, subjectScope,
  untitledText, why, withdrawal, withdrewLine,
} from "../../src/shared/words.ts";
import { folderReader, made } from "./shared.ts";

const sets: { name: string; data: Data; days: string[] }[] = [];
before(async () => {
  for (const name of ["small", "doubt", "corpus"] as const) {
    const given = made(name);
    if (!given) continue;
    const data = await readData(folderReader(given.bundle), given.python.index_hash);
    sets.push({ name, data, days: [...new Set(given.python.groups[0]!.days)].sort() });
  }
});
const small = () => sets[0]!.data;
const text = (lines: Line[]) => lines.map(plain).join(" ");

/** A day on which nothing changes. */
const NOTHING: Day = {
  day: "2026-01-02", begin: [], end: [], unsettled: [], wider: [], changed: [], updated: [], endOthers: [], past: [],
  pastOthers: [], undated: 0, withdrawn: 0, rbi_count: null,
};

test("above what a search finds stands how many, how many by subject, and which rules can be found so", () => {
  const data = small();
  const scope = subjectScope(data);
  assert.equal(scope, "By subject a search finds only rules that were in force on 22 December 2026 or issued since 2025: 3 of those held here.");
  assert.equal(foundText(7, 0, scope), "7 rules found.");
  assert.equal(foundText(1, 0, scope), "1 rule found.");
  assert.equal(foundText(7, 5, scope), `7 rules found, 5 of them by their subject. ${scope}`);
  assert.equal(foundText(7, 1, scope), `7 rules found, 1 of them by its subject. ${scope}`);
  assert.equal(foundText(5, 5, scope), `5 rules found by their subject. ${scope}`);
  assert.equal(foundText(1, 1, scope, "RBI issued it later."), `1 rule found by its subject. RBI issued it later. ${scope}`);
  assert.equal(foundText(2, 0, scope, "RBI issued them later."), "2 rules found. RBI issued them later.");
  assert.equal(foundText(4, 4, scope, null, true), `Nothing here has all of that. 4 rules have a part of it as their subject. ${scope}`);
  assert.equal(foundText(1, 1, scope, null, true), `Nothing here has all of that. 1 rule has a part of it as its subject. ${scope}`);
  const unread = { ...data, timeline: { ...data.timeline, as_of: null } };
  assert.match(subjectScope(unread), /only rules that were in force when we read RBI's lists or issued since 2025: 3 of/);
  // the year is that of the oldest one that no longer applied, and not written into the page
  const [ended] = [...data.docs.values()].filter((d) => d.search_words && data.graph.statusOn(d.id, data.timeline.as_of!).status !== "in_force");
  const older = { ...data, docs: new Map([...data.docs, [ended!.id, { ...ended!, issued: "2019-03-04" }]]) };
  assert.match(subjectScope(older), /or issued since 2019: 3 of/);
  const all = { ...data, docs: new Map([...data.docs].map(([id, { search_words: words, ...d }]) => [id, id === ended!.id || !words ? d : { ...d, search_words: words }])) };
  assert.match(subjectScope(all), /only rules that were in force on 22 December 2026: 2 of/);
});

test("where nothing is found, the newest lists of Directions are offered", () => {
  const data = small();
  assert.deepEqual(listsLine(data), [
    "Look through ", "", { find: "28 November 2025", most: 3, text: "the 3 Directions of 28 November 2025" }, " held here."]);
  const july = new Map([...data.docs].map(([id, row], i) => [id, i < 2 ? { ...row, kind: "md" as const, issued: "2026-07-31" } : row]));
  const sign = { list: "rbi:list:wd_dos", day: "2026-07-31", only: {} };
  const both = { ...data, docs: july, files: { ...data.files, graph: { ...data.files.graph, signpost: sign } } };
  assert.match(plain(listsLine(both)), /^Look through the 2 Directions of 31 July 2026 or the \d of 28 November 2025 held here\.$/);
  assert.deepEqual(listsLine({ ...data, docs: new Map() }), []);
});

/** What must not be in a sentence for a visitor. */
function readable(line: Line, where: string) {
  const s = plain(line);
  assert.doesNotMatch(s, /undefined|null|NaN|\[object|rbi:(md|nt|wd|ref|list):|\d{4}-\d{2}-\d{2}\b|_|  /, `${where}: ${s}`);
  assert.match(s, /^[A-Z0-9“].*[.]$/s, `${where}: ${s}`);
}

test("paragraphs, as one would say them", () => {
  assert.equal(paragraphsText(["26"]), "paragraph 26");
  assert.equal(paragraphsText(["26", "27"]), "paragraphs 26 and 27");
  assert.equal(paragraphsText(["5", "6", "7", "98", "99", "101"]), "paragraphs 5 to 7, 98, 99 and 101");
  assert.equal(paragraphsText(["9A", "10"]), "paragraphs 9A and 10");
  assert.equal(paragraphsText([null]), "a passage without a number");
  assert.equal(paragraphsText(["4", null, null]), "paragraph 4 and 2 passages without a number");
});

test("a day on which rules are amended, by how much is known of it", () => {
  const day = (by: Partial<Amending>[]): Day => ({
    ...NOTHING, day: "2026-01-01",
    changed: by.map((a, i) => ({ doc: String(i), by: [{ by: "x", named: [], adds: false, unplaced: null, over: false, ...a }] })),
  });
  const named = [{ para: "a", number: "1", effect: "replaced" as const }];
  const said = (by: Partial<Amending>[]) => text(dayLines(day(by)));
  assert.equal(said([{ named }]), "Of the rules held here, 1 changes in 1 paragraph.");
  assert.equal(said([{ adds: true }, { adds: true }]), "Of the rules held here, 2 get new text.");
  assert.equal(said([{}]), "Of the rules held here, 1 changes, we can't say where.");
  assert.equal(said([{ ends: "paragraph 60" }]), "Of the rules held here, 1 loses a part.");
  assert.equal(said([{ over: true }]), "Of the rules held here, 1 becomes uncertain.");
  assert.equal(
    said([{ named, adds: true }, {}, {}, { adds: true }]),
    "Of the rules held here, 1 changes in 1 paragraph, 1 gets new text and 2 change, we can't say where.",
  );
  // one that is uncertain for two reasons counts once
  assert.equal(text(dayLines({ ...day([{ over: true }, { over: true }]), unsettled: ["0"] })), "Of the rules held here, 2 become uncertain.");
});

test("how far off a day is", () => {
  assert.equal(inDays("2026-12-25", "2026-12-26"), "in 1 day");
  assert.equal(inDays("2026-12-25", "2027-01-01"), "in 7 days");
  assert.equal(inDays("2025-01-01", "2028-04-01"), "in 1,186 days");
});

test("what an amendment does", () => {
  const { data } = sets[0]!;
  const day = new Changes(data).on("2027-04-01");
  const by = day.changed.find((c) => c.doc === "rbi:md:12951")!.by[0]!;
  assert.match(amendingText(by), /^replaces paragraphs 26 and 27/);
  assert.equal(amendingText({ by: "x", named: [], adds: true, unplaced: null, over: false }), "adds new text");
  for (const [ends, said] of [["para 5 and 6", "paragraphs 5 and 6"], ["Para 7", "paragraph 7"], ["para 7 and Annex II", "paragraph 7 and Annex II"],
    ["paras 5, 6 and 9", "paragraphs 5, 6 and 9"], ["paragraph 60 and Annex XVII", "paragraph 60 and Annex XVII"]] as const) {
    assert.equal(amendingText({ by: "x", named: [], adds: false, unplaced: null, over: false, ends }), `ends ${said}`);
  }
  assert.equal(amendingText({ by: "x", named: [], adds: false, unplaced: null, over: false }), "amends it, we can't say where");
  assert.equal(
    amendingText({ by: "x", named: [], adds: false, unplaced: null, over: false, ends: "paragraph 60 and Annex XVII" }),
    "ends paragraph 60 and Annex XVII",
  );
  assert.equal(
    amendingText({ by: "x", named: [], adds: false, unplaced: null, over: true }),
    "itself ends, and what applies since to what it changed is not known",
  );
  const named = [["3", "deleted"], ["4", "amended"], ["5", "amended"]] as const;
  assert.equal(
    amendingText({ by: "x", adds: true, unplaced: null, over: false, named: named.map(([number, effect]) => ({ para: number, number, effect })) }),
    "changes paragraphs 4 and 5, deletes paragraph 3 and adds new text",
  );
});

test("each note of the status has words, with every date and number that it has", () => {
  const data = small();
  const [day, other] = ["2026-07-15", "2025-11-28"];
  const notes: Note[] = [
    { kind: "audience", type: "RESCINDS_FOR", audience: "NBFCs" },
    { kind: "undated", type: "WITHDRAWN_BY", observed: day },
    { kind: "two_dates" },
    { kind: "ended", day },
    { kind: "exception" },
    { kind: "cited" },
    { kind: "no_start", shown: day },
    { kind: "no_start", shown: null },
    { kind: "deemed", until: day },
    { kind: "later", day },
    { kind: "late_end", day },
    { kind: "in_part", by: "rbi:nt:13755", from: day },
    { kind: "wording", updated: day, on: other },
  ];
  for (const note of notes) {
    const line = noteLine(data, note);
    readable(line, note.kind);
    for (const iso of noteText(note).match(/\d{4}-\d{2}-\d{2}/g) ?? []) {
      assert.ok(plain(line).includes(longDate(iso)), `${note.kind}: ${iso}`);
    }
    if (note.kind === "in_part") assert.ok(plain(line).includes(labelOf(data, note.by)));
    if (note.kind === "audience") assert.ok(plain(line).includes(note.audience));
  }
});

/** Is it open whether the rule still applied, as RBI withdrew it only with thousands of others? */
const late = (seen: Seen): boolean => seen.status.notes.some((n) => n.kind === "late_end");

/** Everything that the page says of a rule. */
const said = (data: Data, seen: Seen, on: string) => [...why(data, seen), ...doubts(data, seen, on)];

test("every status is explained, by its date and by what set it", () => {
  for (const { name, data, days } of sets) {
    const some = days.filter((_, i) => i % (name === "corpus" ? 9 : 1) === 0);
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      for (const on of data.docs.has(id) ? some : some.filter((_, i) => i % 11 === 0)) {
        const seen = see(data.graph, id, on);
        const lines = said(data, seen, on);
        const all = text(lines);
        assert.ok(why(data, seen).length > 0, `${id} on ${on}`);
        for (const line of lines) readable(line, `${id} on ${on}`);
        if (seen.look === "off") {
          const edge = data.graph.edges.get(seen.status.by[0]!)!;
          assert.ok(all.includes(longDate(seen.status.since!)), `${id} on ${on}: ${all}`);
          assert.ok(all.includes(labelOf(data, data.graph.docs.has(edge.src) ? edge.src : edge.src.replace(/\/\d+$/, ""))), all);
        }
        if (seen.status.status === "unknown") {
          // whatever leaves it open is named, if something does
          for (const by of seen.status.by) {
            const src = data.graph.edges.get(by)!.src;
            assert.ok(all.includes(labelOf(data, data.graph.resolve(src) === null ? src : data.graph.docOf(src))), `${id} on ${on}: ${all}`);
          }
        }
        const stub = data.docs.has(data.graph.twinOf(id) ?? "") ? undefined : data.stubs.get(id);
        if (["on", "part", "doubt"].includes(seen.look) && stub) assert.match(all, /haven't read its/, `${id}: ${all}`);
        // whatever the day, one that is known by its number says when it was issued, and what that leaves open
        const issued = data.graph.issuedOn(id);
        const two = stub?.dates_differ === true && on >= issued!;
        if (stub && issued !== null && !two && !stub.begins && !stub.later) {
          assert.ok(all.toLowerCase().includes(`issued on ${longDate(issued)}. We haven't read its page, so it may ${on < issued ? "begin" : "have begun"} later.`.toLowerCase()), `${id} on ${on}: ${all}`);
        } else {
          assert.doesNotMatch(all, /ssued on .* haven't read its page, so/, `${id} on ${on}: ${all}`);
        }
        if (seen.look === "doubt" || seen.look === "part") {
          assert.ok(doubts(data, seen, on).length > 0, `${id} on ${on} looks ${seen.look} and nothing says why`);
        }
        if (seen.look === "on") assert.equal(doubts(data, seen, on).length, 0, `${id} on ${on}: ${all}`);
        const end = data.graph.endOf(id);
        if (seen.look !== "off" && end !== null && end > on) {
          const e = data.graph.edges.get(data.graph.statusOn(id, end).by[0]!)!;
          // only what is known by its day; one that RBI merely listed by a day is not announced
          // one that may have ended before does so "at the latest"; one of which only the beginning is not known does not
          const eve = see(data.graph, id, addDays(end, -1));
          const early = late(eve) || (eve.status.status === "unknown" && eve.status.notes.some((n) => ["undated", "two_dates", "exception", "several", "edition", "cited"].includes(n.kind)));
          const known = early ? " at the latest" : "";
          const ahead = new RegExp(`ends on (${longDate(end)}${known}|the same day)[,:]`);
          // one of which it is open whether it still applied says so in a sentence of its own, with the day
          if (late(seen)) assert.match(all, new RegExp(`^(It began on|Issued on|We don't know when it began\\.) .* ?RBI withdrew it only on ${longDate(end)}, by `), `${id} on ${on}: ${all}`);
          if (e.effective !== null) assert.equal(ahead.test(all), !late(seen), `${id} on ${on}: ${all}`);
        }
        if (seen.status.notes.some((n) => n.kind === "wording")) assert.match(all, /may differ/);
      }
    }
  }
});

test("a rule changed in part says which paragraphs, from when and by what", () => {
  const on = "2027-04-01";
  const line = text(doubts(small(), see(small().graph, "rbi:md:12951", on), on));
  for (const part of ["1 April 2027", "RBI/2026-27/306", "paragraphs 26 and 27"]) assert.ok(line.includes(part), line);
});

test("a rule that RBI withdrew without naming another says so", () => {
  const on = "2025-11-28";
  const line = text(why(small(), see(small().graph, "rbi:nt:12848", on)));
  assert.match(line, /Withdrawn from 28 November 2025 by RBI\/2025-26\/100\./);
});

test("after the day on which RBI's site was read, a rule says that it may have changed since", () => {
  const { data } = sets[0]!;
  const read = data.timeline.as_of!;
  const line = (id: string, on: string) => { const l = readLine(data, see(data.graph, id, on), on); return l && plain(l); };
  assert.equal(line("rbi:md:12951", read), null);
  assert.equal(line("rbi:md:12951", addDays(read, 1)),
    "This is what RBI's site said on 22 December 2026. What it has published since is not in here.");
  assert.equal(line("rbi:nt:12848", addDays(read, 1)), null, "one that has ended stays so");
  for (const { data } of sets) {
    const known = data.timeline.as_of;
    const on = "2027-04-02";
    for (const id of data.docs.keys()) {
      const seen = see(data.graph, id, on);
      const l = readLine(data, seen, on);
      assert.equal(l !== null, known !== null && seen.look !== "off", id);
      if (l) readable(l, id);
    }
  }
});

test("a rule that is known to end says when, before it does", () => {
  const on = "2025-11-27";
  const line = text(why(small(), see(small().graph, "rbi:nt:12848", on)));
  assert.equal(line, "In force since 8 May 2025. It ends on 28 November 2025, withdrawn by RBI/2025-26/100.");
});

test("a rule that RBI only withdrew with thousands of others says from when it may not have applied any more", () => {
  const [held, known] = ["rbi:nt:12848", "rbi:nt:12407"];
  const data = changed((files) => {
    const row = files.docs.find((d) => d.id === held)!;
    delete row.later; // which is another reason for a doubt
    row.question_from = "2025-07-01";
  });
  const line = (id: string, on: string) => text(said(data, see(data.graph, id, on), on));
  assert.equal(line(held, "2025-05-07"),
    "Begins on 8 May 2025. It ends on 28 November 2025 at the latest, withdrawn by RBI/2025-26/100.");
  assert.equal(line(held, "2025-06-30"),
    "In force since 8 May 2025. It ends on 28 November 2025 at the latest, withdrawn by RBI/2025-26/100. " +
      "From 1 July 2025 on it is not sure that it still applied.");
  for (const on of ["2025-07-01", "2025-11-27"]) {
    assert.equal(line(held, on),
      "It began on 8 May 2025. RBI withdrew it only on 28 November 2025, by RBI/2025-26/100 with thousands of others, " +
        "and says that some of them had become obsolete before. So it may not have applied any more on this date.");
  }
  assert.equal(line(held, "2025-11-28"), "Withdrawn from 28 November 2025 at the latest, by RBI/2025-26/100.");
  assert.equal(line(known, "2025-12-31"),
    "Issued on 1 November 2022. We haven't read its page, so it may have begun later. " +
      "RBI withdrew it only on 1 January 2026, by RBI/2025-26/100 with thousands of others, and says that some of them " +
      "had become obsolete before. So it may not have applied any more on this date.");
  assert.equal(lifeText(data.graph, held), "8 May 2025 – by 28 Nov 2025");
  assert.equal(text(dayLines(new Changes(data).on("2025-07-01"))), "Of the rules held here, 1 becomes uncertain.");
});

test("a rule known by its number only says that it may have begun after its issue, and for how long that is open", () => {
  const id = "rbi:nt:12407"; // of 1 November 2022, and withdrawn on 1 January 2026
  const line = (on: string, change: (row: Data["files"]["stubs"][number]) => void = () => {}) => {
    const data = changed((files) => {
      files.graph.wait = { held: 8, later: 2, days: 129, years: 1 };
      const row = files.stubs.find((s) => s.id === id)!;
      delete row.question_from; // which is another reason for a doubt
      change(row);
    });
    return text(said(data, see(data.graph, id, on), on));
  };
  const issued = "Issued on 1 November 2022. We haven't read its page, so it may have begun later.";
  const end = " It ends on 1 January 2026, withdrawn by RBI/2025-26/100.";
  assert.equal(line("2022-10-31"), issued.replace("have begun", "begin") + end);
  for (const on of ["2022-11-01", "2023-10-31"]) {
    assert.equal(line(on), `${issued}${end} It may not have begun yet: rules that we have read began up to 129 days after their issue. ` +
      "From 1 November 2023 on we take it as begun.");
  }
  assert.equal(line("2023-11-01"), issued + end);
  assert.equal(line("2026-01-01"), `Withdrawn from 1 January 2026 by RBI/2025-26/100. ${issued.replace("I", "It was i")}`);
  // one that ended within that time is never taken as begun
  assert.equal(line("2025-12-31", (row) => (row.date = "2025-06-02")),
    `${issued.replace("1 November 2022", "2 June 2025")}${end} It may not have begun yet: rules that we have read began up to 129 days after their issue.`);
  // RBI's own text says more of some
  const by = "rbi:md:12957";
  const later = (row: Data["files"]["stubs"][number]) => (row.later = [{ group: "firms that chose no earlier day", from: "2023-01-01", by }]);
  assert.equal(line("2022-11-01", later), `Issued on 1 November 2022. We haven't read its own page.${end} ` +
    "Not for everyone yet: firms that chose no earlier day from 1 January 2023, as RBI/DOR/2025-26/347 says.");
  const whole = (row: Data["files"]["stubs"][number]) => (row.begins = { from: "2022-12-15", by });
  assert.equal(line("2022-12-14", whole),
    `Begins on 15 December 2022, as RBI/DOR/2025-26/347 says. Issued on 1 November 2022. We haven't read its own page.${end}`);
  assert.equal(line("2022-12-15", whole),
    `In force since 15 December 2022, as RBI/DOR/2025-26/347 says. Issued on 1 November 2022. We haven't read its own page.${end}`);
  assert.equal(line("2026-01-01", whole), "Withdrawn from 1 January 2026 by RBI/2025-26/100. " +
    "It began on 15 December 2022, as RBI/DOR/2025-26/347 says. It was issued on 1 November 2022. We haven't read its own page.");
  // the day of an update is not that of its issue
  assert.equal(line("2022-11-01", (row) => (row.updated = true)),
    `We don't know when it began. RBI showed it by 1 November 2022. We haven't read its own page.${end}`);
});

test("a rule that did not begin with its issue says so", () => {
  const id = "rbi:md:12957"; // of 28 November 2025
  const line = (on: string, begins: { from?: string; with?: string }) => {
    const data = changed((files) => {
      files.docs.find((d) => d.id === id)!.begins = begins;
      files.graph.wait = { held: 8, later: 2, days: 129, years: 1 };
    });
    return text(said(data, see(data.graph, id, on), on)).replace(/ RBI last updated .*? differ\./, "");
  };
  assert.equal(line("2025-11-10", { from: "2025-11-03" }), "In force since 3 November 2025. It was issued only on 28 November 2025.");
  assert.equal(line("2025-11-02", { from: "2025-11-03" }), "Begins on 3 November 2025. It is issued only on 28 November 2025.");
  const notice = { with: "a notice in the Token Gazette" };
  assert.equal(line("2025-11-28", notice),
    "Issued on 28 November 2025. It begins with a notice in the Token Gazette that is not in here, so it may have begun later. " +
      "It may not have begun yet: rules that we have read began up to 129 days after their issue. From 28 November 2026 on we take it as begun.");
  assert.equal(line("2026-12-25", notice),
    "Issued on 28 November 2025. It begins with a notice in the Token Gazette that is not in here, so it may have begun later.");
});

test("that a rule may not have begun yet comes before the doubt about its late end", () => {
  const [id, on] = ["rbi:nt:12407", "2023-07-01"]; // of 1 November 2022, in question from this day on
  const data = small();
  const lines = doubts(data, see(data.graph, id, on), on).map(plain);
  assert.equal(lines.length, 2);
  assert.match(lines[0]!, /^It may not have begun yet: /);
  assert.match(lines[1]!, /^RBI withdrew it only on 1 January 2026, by /);
});

test("the doubt about a late end comes before the others, and does not hide them", () => {
  const [id, on] = ["rbi:nt:12848", "2025-09-30"];
  const data = changed(({ docs, graph }) => {
    docs.find((d) => d.id === id)!.question_from = "2025-07-01";
    docs.find((d) => d.id === id)!.later = [{ group: "small operators", from: "2025-10-01" }];
    const other = graph.edges.find((e) => e.type === "SUPERSEDES")!;
    graph.edges.push({ ...other, id: "f".repeat(16), type: "MAY_REPEAL", src: "rbi:nt:13778", dst: id, effective: "2025-10-15" });
  });
  const seen = see(data.graph, id, on);
  const lines = doubts(data, seen, on).map(plain);
  assert.equal(lines.length, 2);
  assert.match(lines[0]!, /^RBI withdrew it only on 28 November 2025, by /);
  assert.equal(lines[1], "Not for everyone yet: small operators from 1 October 2025.");
  assert.equal(text(why(data, seen)),
    "It began on 8 May 2025. From 15 October 2025 it may no longer hold: RBI/2026-27/325 repeals it with an exception, or from a later day.");
});

/** The small data with something changed in them. */
function changed(how: (files: Data["files"]) => void): Data {
  const files = structuredClone(small().files);
  how(files);
  const byId = <T extends { id: string }>(rows: T[]) => new Map(rows.map((r) => [r.id, r]));
  return { ...small(), files, graph: graphOf(files), docs: byId(files.docs), stubs: byId(files.stubs) };
}

test("a circular dated on the very day of its withdrawal says that one of the days may be wrong", () => {
  const day = "2025-11-28";
  let id = "";
  const data = changed((files) => {
    const stubs = new Map(files.stubs.map((s) => [s.id, s]));
    id = files.graph.edges.find((e) => e.type === "WITHDRAWN_BY" && e.effective === day && stubs.has(e.dst))!.dst;
    Object.assign(stubs.get(id)!, { date: day, updated: false });
  });
  const line = (on: string) => text(why(data, see(data.graph, id, on)));
  assert.equal(line(addDays(day, -1)),
    "Issued on 28 November 2025. We haven't read its page, so it may begin later. " +
      "It ends on the same day, withdrawn by RBI/2025-26/100, so one of the two dates may be wrong.");
  assert.equal(line(day),
    "Withdrawn from 28 November 2025 by RBI/2025-26/100. It is dated that day itself, so one of the two dates may be wrong. " +
      "It was issued on 28 November 2025. We haven't read its page, so it may have begun later.");
});

test("a rule that ended on a day that RBI does not give says so once", () => {
  for (const { data } of sets) {
    const on = "2027-07-01";
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      const seen = see(data.graph, id, on);
      if (seen.look !== "off" || data.graph.edges.get(seen.status.by[0]!)!.effective !== null) continue;
      const line = text(why(data, seen));
      assert.equal(line.split(longDate(seen.status.since!)).length, 2, line);
      assert.match(line, /gives no day/);
    }
  }
});

/** What is said of an end that a clause gives by its subject only. */
const READ = " It ends the older rules on its subject and doesn't name this one. A language model read that this is one of them, and nobody has confirmed that yet.";

test("an end that RBI's text gives by its subject is called a reading", () => {
  const id = "rbi:md:12765";
  const said = (matched_by: string | null) => {
    const data = changed((files) => {
      const end = files.graph.edges.find((e) => e.dst === id && e.type === "REPEALS")!;
      end.evidence.matched_by = matched_by;
    });
    return text(why(data, see(data.graph, id, "2026-12-25")));
  };
  const own = said(null);
  assert.equal(said("title"), own);
  assert.equal(said("subject").replace(READ, ""), own);
  assert.match(said("subject"), /^Repealed from 4 December 2026 .*by \S+\. It ends the older rules on its subject /);
});

/** A repeal for NBFCs of a rule that one of RBI's lists names without a day. */
const forSome = (id: string, matched_by: string | null, audience = "nbfc") => changed(({ graph }) => {
  const e = graph.edges.find((e) => e.type === "REPEALS")!;
  graph.edges.push({ ...e, id: "f".repeat(16), src: "rbi:nt:13778", dst: id, audience, effective: "2026-12-04", evidence: { ...e.evidence, matched_by } });
});

test("an end for some firms is said with its day, before it and after, and comes first where the rest is not known", () => {
  const id = "rbi:nt:12711"; // of 26 July 2024, on a list without a day
  const said = (data: Data, on: string) => text(why(data, see(data.graph, id, on)));
  const data = forSome(id, null);
  const undated = "RBI's list of circulars withdrawn by its Department of Supervision names it and gives no day. ";
  const open = `${undated}That was so by 22 December 2026, and may have been earlier.`;
  const issued = "Issued on 26 July 2024. We haven't read its page, so it may have begun later.";
  const was = issued.replace("I", "It was i");
  assert.equal(said(data, "2025-06-30"), `${issued} ${undated}So from 1 July 2025 on we don't know if it still applied. ` +
    "For NBFCs it ends only on 4 December 2026, repealed by RBI/2026-27/325.");
  assert.equal(said(data, "2026-12-03"), `For NBFCs it ends only on 4 December 2026, repealed by RBI/2026-27/325. ${open} ${was}`);
  assert.equal(said(data, "2026-12-04"), `For NBFCs it ended on 4 December 2026, repealed by RBI/2026-27/325. ${open} ${was}`);
  assert.equal(said(data, "2026-12-25"), said(data, "2026-12-04"), "also when the others know that it has ended");
  // the clause may name only the subject, and then a language model read it
  for (const on of ["2025-06-30", "2026-12-03", "2026-12-04"]) {
    const read = said(forSome(id, "subject"), on);
    assert.ok(read.includes(READ), read);
    assert.equal(read.replace(READ, ""), said(data, on));
  }
  assert.match(said(forSome(id, null, "payment firms"), "2026-12-04"), /^For payment firms it ended on /);
});

test("a rule of which the clause names only the subject says so before its end too", () => {
  const id = "rbi:md:12765";
  const data = changed((files) => {
    files.graph.edges.find((e) => e.dst === id && e.type === "REPEALS")!.evidence.matched_by = "subject";
  });
  assert.match(text(why(data, see(data.graph, id, "2026-12-03"))),
    /It ends on 4 December 2026 at the latest, repealed by \S+\. It ends the older rules on its subject and doesn't name this one\. A language model read /);
});

test("while a rule is not yet in force, its card says that a firm may choose to begin earlier", () => {
  const [id, along] = ["rbi:nt:13755", "rbi:md:12957"]; // of 27 November 2026, from 1 April 2027 on
  const said = (on: string, early?: { along?: string }) => {
    const data = changed(({ docs }) => { if (early) docs.find((d) => d.id === id)!.early = early; });
    return text(why(data, see(data.graph, id, on)));
  };
  const issued = longDate(small().docs.get(id)!.issued);
  for (const on of ["2026-11-01", "2027-03-31"]) {
    assert.equal(said(on, {}), `Begins on 1 April 2027. From its issue on ${issued} a firm can choose to begin earlier, with all of it at once.`);
    assert.equal(said(on, { along }), "Begins on 1 April 2027. If a firm begins earlier with RBI/DOR/2025-26/347, this begins for it on the same day.");
  }
  assert.equal(said("2027-04-01", {}), said("2027-04-01"));
});

test("a card says from when a list without a day leaves it open if the rule applied", () => {
  const id = "rbi:nt:12848"; // of 8 May 2025
  const from = (src?: string) => changed((files) => {
    for (const e of files.graph.edges) {
      if (e.dst === id) Object.assign(e, { effective: null, observed: "2026-12-22" }, src && { src, type: "SUPERSEDES" });
    }
    delete files.docs.find((d) => d.id === id)!.later;
  });
  const said = (data: Data, on: string) => text(why(data, see(data.graph, id, on)));
  const list = from("rbi:list:wd_dos");
  assert.equal(said(list, "2025-06-30"), "In force since 8 May 2025. RBI's list of circulars withdrawn by its Department of Supervision " +
    "names it and gives no day. So from 1 July 2025 on we don't know if it still applied.");
  assert.match(said(list, "2025-07-01"), /^RBI's list .* names it and gives no day\. That was so by 22 December 2026, and may have been earlier\.$/);
  assert.match(said(from("rbi:md:12957"), "2025-06-30"), / RBI\/DOR\/\S+ has replaced it and gives no day\. So from 1 July 2025 on /);
  assert.doesNotMatch(said(small(), "2025-06-30"), /gives no day/);
});

test("the day on which RBI's site was read is not called the end of a rule", () => {
  const id = "rbi:nt:12848";
  const read = "2026-12-22";
  const data = changed((files) => {
    for (const e of files.graph.edges) if (e.dst === id) Object.assign(e, { effective: null, observed: read });
  });
  const said = (d: Data) => text(dayLines(new Changes(d).on(read)));
  // seven circulars, of which the page has five by number and the chart counts two more
  assert.equal(said(small()), "RBI's site, read on this day, names 7 circulars as ended, but not when.");
  assert.equal(said(data), "RBI's site, read on this day, names 7 circulars as ended, but not when. 1 is held here.");
  const day = { ...NOTHING, past: ["a", "b"], undated: 1266 };
  assert.equal(text(dayLines(day)), "RBI's site, read on this day, names 1,266 circulars as ended, but not when. 2 are held here.");
  assert.equal(text(dayLines({ ...NOTHING, pastOthers: ["a"], undated: 1 })), "RBI's site, read on this day, names 1 circular as ended, but not when.");
  assert.equal(lifeText(data.graph, id), "8 May 2025 – by 22 Dec 2026");
  assert.equal(lifeText(small().graph, id), "8 May 2025 – 28 Nov 2025");
});

test("the days of a rule in short say if it may have ended earlier", () => {
  for (const { data: { graph, docs, stubs } } of sets) {
    for (const id of [...docs.keys(), ...stubs.keys()]) {
      const said = lifeText(graph, id);
      const end = graph.endOf(id);
      assert.doesNotMatch(said, /undefined|null|\d{4}-\d{2}/, id);
      if (end === null) {
        assert.match(said, /^(from \d{1,2} \w{3} \d{4})?$/, id);
        continue;
      }
      assert.ok(said.endsWith(shortDate(end)), `${id}: ${said}`);
      const by = graph.statusOn(id, end).by.map((e) => graph.edges.get(e)!);
      const eve = see(graph, id, addDays(end, -1));
      if (by.every((e) => e.effective === null) || late(eve)) assert.match(said, /\bby /, id);
      else if (eve.status.status !== "unknown") assert.doesNotMatch(said, /\bby /, id);
    }
  }
});

test("an amendment of which some paragraphs are known and others are not is one sentence", () => {
  const on = "2027-04-01";
  const data = changed((files) => files.graph.document_amendments.push({
    ...files.graph.document_amendments[0]!, doc_id: "rbi:md:12951", by: "rbi:nt:13755", effective: on, why: "paragraphs", names: null, ended: null,
  }));
  assert.equal(text(doubts(data, see(data.graph, "rbi:md:12951", on), on)),
    "From 1 April 2027, RBI/2026-27/306 replaces paragraphs 26 and 27, and changes others that we could not identify.");
});

test("of a rule known by number, a part that another one ends is not called changed", () => {
  const [id, on, edge] = ["rbi:md:12765", "2026-06-01", "e".repeat(16)];
  const line = (own: { ends?: string }) => {
    const data = changed((files) => {
      const amends = files.graph.edges.find((e) => e.type === "AMENDS")!;
      files.graph.edges.push({ ...amends, id: edge, dst: id, effective: on, only_adds: false, ...own });
      files.graph.document_amendments.push({
        doc_id: id, by: amends.src, effective: on, edge_id: edge, why: "paragraphs", names: "paragraphs 5 and 6", ended: null,
      });
    });
    return text(doubts(data, see(data.graph, id, on), on));
  };
  assert.equal(line({ ends: "para 5 and 6" }), "RBI/2026-27/306 ends paragraphs 5 and 6 from 1 June 2026. We don't hold that text.");
  assert.equal(line({}), "RBI/2026-27/306 changes paragraphs 5 and 6 from 1 June 2026. We don't hold that text.");
});

test("a link that nobody has confirmed is called that", () => {
  const files = structuredClone(small().files);
  files.graph.edges.push({
    ...files.graph.edges.find((e) => e.type === "SUPERSEDES")!,
    id: "f".repeat(16), src: "rbi:nt:13778", dst: "rbi:md:12957", effective: "2026-12-10",
    provenance: "inferred", review: "none",
  });
  const data = { ...small(), files, graph: graphOf(files) };
  const seen = see(data.graph, "rbi:md:12957", "2026-12-10");
  assert.match(text(doubts(data, seen, "2026-12-10")), /may have .*Nobody has confirmed/);
});

test("the line for a day says what changes, and says so if nothing does", () => {
  const { data } = sets[0]!;
  const changes = new Changes(data);
  const big = plain(dayLines(changes.on("2025-11-28"))[0]!);
  assert.ok(big.includes(String(data.timeline.withdrawn[0]!.circulars)), big);
  assert.match(text(dayLines(changes.on("2027-03-30"))), /^Nothing/);
  for (const set of sets) {
    const all = new Changes(set.data);
    for (const day of all.after("1900-01-01", 1e6)) {
      const lines = dayLines(day);
      assert.ok(lines.length > 0 && !/^Nothing/.test(text(lines)), day.day);
      for (const line of lines) readable(line, day.day);
      assert.ok(plain(lines[0]!).length < 260, plain(lines[0]!));
    }
    readable(dayLines(all.on(addDays("2031-01-01", 3)))[0]!, "quiet");
  }
});

// ---- what the page knows of a doubt, it says before and after

test("a rule that may have ended before its last day says so on every date", () => {
  let early = 0;
  for (const { data } of sets) {
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      const end = data.graph.endOf(id);
      if (end === null) continue;
      const seen = see(data.graph, id, end);
      if (data.graph.edges.get(seen.status.by[0]!)!.effective === null) continue; // "may have been earlier" is in its own words
      const eve = see(data.graph, id, addDays(end, -1));
      const before = late(eve) ? "at the latest" : text(why(data, eve));
      const { start } = data.graph.startOf(id);
      if (start === end) continue; // it says that one of the two days may be wrong
      for (const on of [...(start === null ? [] : [addDays(start, -1), start]), end, "2027-07-01"]) {
        if (late(see(data.graph, id, on))) continue; // in question from its first day on
        const after = text(why(data, see(data.graph, id, on)));
        assert.equal(/at the latest/.test(after), /at the latest/.test(before), `${id} on ${on}: ${before} | ${after}`);
      }
      if (/at the latest/.test(before)) early++;
    }
  }
  assert.ok(early >= 4, String(early));
});

test("the words of an end that may have been earlier", () => {
  const cited = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21";
  const line = (data: Data, id: string, on: string) => text(why(data, see(data.graph, id, on)));
  const issued = "It was issued on 4 September 2020. We haven't read its page, so it may have begun later.";
  assert.equal(line(small(), cited, "2025-04-01"), `Replaced from 1 April 2025 at the latest, by RBI/FIDD/2024-25/128. ${issued}`);
  assert.equal(line(small(), "rbi:nt:12848", "2025-11-28"), "Withdrawn from 28 November 2025 by RBI/2025-26/100.");
  // on one of RBI's lists with a day, of a circular that other documents only name
  const data = changed(({ graph }) => {
    const listed = graph.edges.find((e) => e.src === "rbi:list:wd_dos")!;
    graph.edges = [...graph.edges.filter((e) => e.dst !== cited && e !== listed), { ...listed, effective: "2026-01-31", dst: cited }];
  });
  assert.equal(line(data, cited, "2026-01-31"),
    `Withdrawn from 31 January 2026 at the latest: it is on RBI's list of circulars withdrawn by its Department of Supervision. ${issued}`);
});

test("a document issued after the day of an end is said to print the text that ended the other", () => {
  const cited = "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21";
  const print = (effective: string) => changed(({ graph }) => {
    for (const e of graph.edges) if (e.dst === cited) Object.assign(e, { effective });
  });
  const said = (data: Data, on: string) => text(why(data, see(data.graph, cited, on)))
    .replace(" It was issued on 4 September 2020. We haven't read its page, so it may have begun later.", "");
  const [data, issued] = [print("2025-03-01"), "24 March 2025"];
  assert.equal(said(data, "2026-12-25"),
    `Replaced from 1 March 2025 at the latest, by a text that is printed in RBI/FIDD/2024-25/128, issued on ${issued}.`);
  assert.match(said(data, "2025-02-28"),
    /It ends on 1 March 2025 at the latest, replaced by a text that is printed in RBI\/FIDD\/2024-25\/128, issued on 24 March 2025\.$/);
  // from the day of its issue on it is the document itself
  assert.equal(said(print("2025-03-24"), "2026-12-25"), "Replaced from 24 March 2025 at the latest, by RBI/FIDD/2024-25/128.");
});

test("what another rule did, for the lists of the card", () => {
  const own: Relative = { id: "x", type: "SUPERSEDES", day: "2026-12-04", observed: "2026-12-22", printed: null, audience: null };
  assert.equal(relativeText(own, "after"), "replaced it from 4 December 2026");
  assert.equal(relativeText(own, "before"), "replaced from 4 December 2026");
  assert.equal(relativeText({ ...own, type: "REPEALS" }, "after"), "repealed it from 4 December 2026");
  assert.equal(relativeText({ ...own, day: null }, "after"), "replaced it by 22 December 2026, RBI gives no day");
  const some = { ...own, type: "REPEALS" as const, audience: "nbfc" };
  assert.equal(relativeText(some, "after"), "repealed it for NBFCs from 4 December 2026");
  assert.equal(relativeText(some, "before"), "repealed for NBFCs from 4 December 2026");
  const print = { ...own, printed: "2027-07-01" };
  assert.equal(relativeText(print, "after"), "prints the text that replaced it from 4 December 2026");
  assert.equal(relativeText(print, "before"), "replaced from 4 December 2026, by the text printed here");
});

test("where nothing is known to have replaced a rule, that says what else is known, and where to look", () => {
  const { graph } = small();
  const line = (id: string, on: string, edition: string | null = null) => plain(nothingLine(small(), see(graph, id, on), edition));
  assert.equal(line("rbi:nt:12836", "2025-11-28"),
    "We don't know which rule took its place. That doesn't mean there is none: look for its subject among the 3 Directions of 28 November 2025 held here.");
  assert.equal(line("rbi:md:12957", "2026-12-25"), "Nothing, as far as we know.");
  for (const on of ["2025-11-27", "2025-11-28"]) {
    assert.equal(line("rbi:nt:12836", on, "rbi:md:12957"), "RBI doesn't say. A later edition of it exists: RBI/DOR/2025-26/347.");
  }
  const doubt = sets[1]!.data;
  assert.equal(plain(nothingLine(doubt, see(doubt.graph, "rbi:ref:RBI/2010-11/904", "2025-11-28"), null)),
    "Nothing that anyone has confirmed. What may have is named above.");
});

/** The document behind a link that says of this very rule that it repeals, replaces or takes it in. */
const ENDING = new Set(["REPEALS", "RESCINDS_FOR", "WITHDRAWN_BY", "SUPERSEDES", "CONSOLIDATES", "MAY_REPEAL"]);

/** The documents that end or take in a part of a rule. */
const inPart = (data: Data, id: string): string[] => [
  ...[...data.graph.edges.values()].filter((e) => e.ends !== undefined && data.graph.resolve(e.dst) === id).map((e) => e.src),
  ...(data.files.graph.taken_in_part[id] ?? [])];

test("nothing replaced a rule, as far as we know, only if no document here repeals or replaces it, even in part", () => {
  let nothing = 0, named = 0, partly = 0;
  for (const { name, data, days } of sets) {
    const { graph } = data;
    const families = new Families(data);
    const into = new Map<string, Edge[]>();
    for (const e of graph.edges.values()) {
      const dst = graph.resolve(e.dst);
      if (dst !== null && ENDING.has(e.type) && !onlyAsks(e)) into.set(dst, [...(into.get(dst) ?? []), e]);
    }
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      const family = families.of(id);
      if (family.after.length > 0) continue; // the card has a list of them then
      const own = [id, graph.twinOf(id) ?? ""].flatMap((i) => into.get(i) ?? []);
      for (const on of [days[0]!, "2025-11-27", days.at(-1)!]) {
        const line = nothingLine(data, see(graph, id, on), family.edition);
        const text = plain(line);
        if (text === "Nothing, as far as we know.") {
          nothing++;
          assert.deepEqual([...own.map((e) => e.src), ...inPart(data, id)], [], `${name} ${id} ${on}`);
        } else if (text.includes("repeals it")) {
          named++;
          if (text.includes("in whole or in part")) partly++;
          else assert.ok(text.endsWith("with an exception or from a later day."), text);
          assert.ok(own.some((e) => e.type === "MAY_REPEAL" && plain(line).startsWith(labelOf(data, graph.docOf(e.src)))), `${name} ${id}: ${text}`);
        }
      }
    }
  }
  assert.ok(nothing > 0);
  // ten of the nineteen stand on a list of circulars "or part thereof", which has neither an exception nor a later day
  if (sets.some((s) => s.name === "corpus")) assert.deepEqual([named, partly], [19 * 3, 10 * 3]);
});

test("a rule that a document repeals with an exception has that document under what replaced it", () => {
  const data = changed((files) => {
    const e = files.graph.edges.find((x) => x.type === "WITHDRAWN_BY")!;
    files.graph.edges.push({ ...e, id: "f".repeat(16), type: "MAY_REPEAL", src: "rbi:nt:13778", dst: "rbi:md:12957", effective: "2026-12-10" });
  });
  // before the day of the repeal the card names it too
  for (const on of ["2026-12-01", "2026-12-25"]) {
    const line = nothingLine(data, see(data.graph, "rbi:md:12957", on), null);
    assert.equal(plain(line), `${labelOf(data, "rbi:nt:13778")} repeals it, with an exception or from a later day.`);
    assert.ok(line.some((p) => typeof p !== "string" && "id" in p && p.id === "rbi:nt:13778"));
  }
});

test("a rule on a list of circulars or part thereof is said to end at most in part, without an exception or a later day", () => {
  const data = changed((files) => {
    const e = files.graph.edges.find((x) => x.type === "WITHDRAWN_BY")!;
    files.graph.edges.push({ ...e, id: "f".repeat(16), type: "MAY_REPEAL", src: "rbi:nt:13778", dst: "rbi:md:12957", effective: "2026-12-10", in_part: true });
  });
  const by = labelOf(data, "rbi:nt:13778");
  const said = (on: string) => {
    const seen = see(data.graph, "rbi:md:12957", on);
    return [plain(nothingLine(data, seen, null)), ...why(data, seen).map(plain)];
  };
  assert.equal(said("2026-12-01")[0], `${by} repeals it from 10 December 2026, in whole or in part: RBI's list doesn't say which.`);
  assert.ok(said("2026-12-01").some((l) => l.endsWith(`From 10 December 2026 it may hold only in part, if at all: ${by} repeals it, in whole or in part.`)));
  assert.ok(said("2026-12-25").includes(
    `${by} repeals it from 10 December 2026, in whole or in part: RBI's list doesn't say which. Whether a part of it still holds is for a reader of the two texts to judge.`));
  for (const on of ["2026-12-01", "2026-12-25"]) assert.doesNotMatch(said(on).join(" "), /exception|later day/);
});

test("a document that ends or takes in a part of a rule is named under what replaced it", () => {
  const id = "rbi:md:12957";
  const began = (data: Data, by: string) => longDate(data.docs.get(by)!.effective ?? data.docs.get(by)!.issued);
  const of = (ends: boolean, taken: string[]) => {
    const data = changed((files) => {
      const e = files.graph.edges.find((x) => x.type === "AMENDS")!;
      if (ends) files.graph.edges.push({ ...e, id: "f".repeat(16), src: "rbi:nt:13778", dst: id, effective: "2027-01-10", ends: "para 5 and 6" });
      files.graph.taken_in_part = taken.length === 0 ? {} : { [id]: taken };
    });
    const line = nothingLine(data, see(data.graph, id, "2026-12-25"), null);
    return { text: plain(line), linked: line.flatMap((p) => (typeof p !== "string" && "id" in p ? [p.id] : [])), data };
  };
  assert.equal(of(false, []).text, "Nothing, as far as we know.");
  const { text, linked, data } = of(true, ["rbi:md:12951"]);
  assert.equal(text, "Nothing that replaces all of it, as far as we know. " +
    `${labelOf(data, "rbi:nt:13778")} repeals paragraphs 5 and 6 of it from 10 January 2027. ${labelOf(data, "rbi:md:12951")} takes in a part of it from ${began(data, "rbi:md:12951")}.`);
  assert.deepEqual(linked, ["rbi:nt:13778", "rbi:md:12951"]);
  const later = changed((files) => {
    files.docs.find((d) => d.id === "rbi:md:12951")!.effective = "2026-04-01"; // it begins later than it was issued
    files.graph.taken_in_part = { [id]: ["rbi:md:12951"] };
  });
  assert.match(plain(nothingLine(later, see(later.graph, id, "2026-12-25"), null)), / takes in a part of it from 1 April 2026\.$/);
  assert.equal(of(false, ["rbi:md:12951"]).text, `Nothing that replaces all of it, as far as we know. ${labelOf(data, "rbi:md:12951")} takes in a part of it from ${began(data, "rbi:md:12951")}.`);
});

test("a rule that RBI's list has under another number is shown with that number", () => {
  const of = (refs: Record<string, Record<string, string[]>>, on: string, id = "rbi:nt:12836") => {
    const data = changed((files) => { files.graph.listed_as = refs; });
    return why(data, see(data.graph, id, on)).map(plain);
  };
  const notice = [...small().graph.edges.values()].find((e) => e.type === "WITHDRAWN_BY" && e.dst === "rbi:nt:12836")!.src;
  const plainly = of({}, "2026-12-25");
  const [first] = plainly;
  assert.ok(plainly.every((l) => !l.includes("number")));
  assert.deepEqual(of({ [notice]: { "rbi:nt:12836": ["No. A.1"] } }, "2026-12-25"),
    [first, "It stands there under another number: No. A.1.", ...plainly.slice(1)]);
  assert.equal(of({ [notice]: { "rbi:nt:12836": ["No. A.1", "No. A.2", "No. A.3"] } }, "2026-12-25")[1],
    "It stands there under other numbers: No. A.1, No. A.2 and No. A.3.");
  assert.deepEqual(of({ [notice]: { "rbi:nt:12836": ["No. A.1"] } }, "2025-01-15"), of({}, "2025-01-15")); // before its end
  assert.deepEqual(of({ "rbi:list:wd_dos": { "rbi:nt:12836": ["No. A.1"] } }, "2026-12-25"), plainly); // it was not that list
});

test("of a rule of which RBI's notice names only a part, the card says which, from that day on", () => {
  const data = changed((files) => {
    const e = files.graph.edges.find((x) => x.type === "WITHDRAWN_BY" && x.dst === "rbi:nt:12836")!;
    files.graph.listed_as = { "rbi:nt:13170": { "rbi:nt:12836": ["No. A.1"] }, "rbi:list:wd_dos": { "rbi:nt:12836": ["No. A.2"] } };
    Object.assign(e, { src: "rbi:list:wd_dos", effective: null, observed: "2026-12-22" });
    if (!files.docs.some((d) => d.id === "rbi:nt:13170")) files.docs.push({ ...files.docs[0]!, id: "rbi:nt:13170", refs: ["RBI/2025-26/353"], issued: "2025-11-28" });
  });
  const said = (on: string) => why(data, see(data.graph, "rbi:nt:12836", on)).map(plain).join(" ");
  const part = "withdraws from 28 November 2025 the text that this page has as No. A.1. It doesn't name the rest of the page.";
  assert.ok(said("2026-12-25").includes("It stands there under another number: No. A.2.") && said("2026-12-25").includes(part));
  assert.ok(!said("2025-11-27").includes("the text that this page has"));
  // how much of the page that is, nobody has counted
  data.files.graph.listed_as["rbi:nt:13170"]!["rbi:nt:12836"] = ["No. A.1", "No. A.3"];
  assert.ok(said("2026-12-25").includes("the texts that this page has as No. A.1 and No. A.3. It doesn't name the rest of the page."));
});

test("the card of a page that is only a cover note says that its text was not read", () => {
  const data = changed((files) => { files.docs.find((d) => d.id === "rbi:md:12957")!.cover = true; });
  const said = (d: Data, id: string) => why(d, see(d.graph, id, "2026-12-25")).map(plain);
  assert.deepEqual(said(data, "rbi:md:12957"), [...said(small(), "rbi:md:12957"),
    "RBI's page is only a cover note. The text that it announces or encloses is in a separate file, which is not in here: a program has read the page alone."]);
  // a letter that says what changes is the rule, or the most of it
  const letter = changed((files) => { files.docs.find((d) => d.id === "rbi:md:12957")!.encloses = true; });
  assert.deepEqual(said(letter, "rbi:md:12957"), [...said(small(), "rbi:md:12957"),
    "RBI's page says what changes. The notifications that it encloses are not in here."]);
});

test("the Directions to look among are those held of the day on which RBI withdrew the most, and can be listed", () => {
  const of = (data: Data) => nothingLine(data, see(data.graph, "rbi:nt:12836", "2025-11-28"), null);
  const link = of(small()).find((p) => typeof p !== "string");
  assert.deepEqual(link, { find: "28 November 2025", most: 3, text: "the 3 Directions of 28 November 2025" });
  const docs = (change: (row: Data["files"]["docs"][number]) => void) => changed((files) => files.docs.forEach(change));
  // whom they are for is only said if it is so of all of them
  assert.match(plain(of(docs((row) => (row.entity_types = ["nbfc"])))), /none: for NBFCs, look for its subject among the 3 Directions/);
  // and without them there is no place to name
  const none = docs((row) => { if (row.issued === "2025-11-28" && row.kind === "md" && row.id !== "rbi:md:12957") row.issued = "2025-11-27"; });
  assert.deepEqual(of(none), ["We don't know which rule took its place. That doesn't mean there is none."]);
});

test("a rule that only the list of the Department of Supervision ends is looked for among that department's Directions too", () => {
  const [id, first, later] = ["rbi:nt:12711", "2025-11-28", "2026-07-31"];
  const of = (only: Record<string, string>, { about = id, held = 2, change = () => {} }: { about?: string; held?: number; change?: (files: Data["files"]) => void } = {}) => {
    const data = changed((files) => {
      files.graph.signpost = { list: "rbi:list:wd_dos", day: later, only };
      for (const i of ["rbi:nt:12848", "rbi:nt:13778"].slice(0, held)) Object.assign(files.docs.find((d) => d.id === i)!, { kind: "md", issued: later });
      for (const d of files.docs) if (d.kind === "md") d.entity_types = ["nbfc"];
      change(files);
    });
    return nothingLine(data, see(data.graph, about, "2026-12-25"), null);
  };
  const lists = (line: Line) => line.filter((p) => typeof p !== "string");
  const known = "We don't know which rule took its place. That doesn't mean there is none: for NBFCs, look for its subject among ";
  const [new_, old] = [{ find: "31 July 2026", most: 2 }, { find: "28 November 2025", most: 3 }];
  // nothing says to which of the two it belongs
  assert.equal(plain(of({})), `${known}the 2 Directions of 31 July 2026 or the 3 of 28 November 2025 held here. ` +
    "The first are by the Department of Supervision, on whose list it is.");
  assert.deepEqual(lists(of({})), [{ ...new_, text: "the 2 Directions of 31 July 2026" }, { ...old, text: "the 3 of 28 November 2025" }]);
  // RBI's text does
  assert.equal(plain(of({ [id]: later })), `${known}the 2 Directions of 31 July 2026 held here.`);
  assert.equal(plain(of({ [id]: first })), `${known}the 3 Directions of 28 November 2025 held here.`);
  // one that the notice ended, or that is on another list, is looked for where it was before
  for (const about of ["rbi:nt:12836", "rbi:nt:13295"]) {
    assert.equal(plain(of({}, { about })), `${known}the 3 Directions of 28 November 2025 held here.`, about);
  }
  const noticed = (files: Data["files"]) => {
    const e = files.graph.edges.find((e) => e.src === "rbi:nt:13170" && e.dst === "rbi:nt:12836")!;
    files.graph.edges.push({ ...e, id: "f".repeat(16), dst: id });
  };
  assert.equal(plain(of({}, { change: noticed })), `${known}the 3 Directions of 28 November 2025 held here.`);
  // without them there is no second place to name
  assert.equal(plain(of({}, { held: 1 })), `${known}the 3 Directions of 28 November 2025 held here.`);
});

test("above a list of rules that came after the date it says when they were issued, and what that means", () => {
  const data = small();
  const line = (ids: string[], on: string) => laterLine(data, ids, on);
  const three = ["rbi:md:12938", "rbi:md:12951", "rbi:md:12957"]; // of 28 November 2025
  assert.equal(line(three, "2023-09-15"),
    "RBI issued these only on 28 November 2025, so none of them applied on 15 September 2023. They show what came later on a subject, not what held then.");
  assert.equal(line(three.slice(1, 2), "2025-11-27"),
    "RBI issued it only on 28 November 2025, so it did not apply on 27 November 2025. It shows what came later on a subject, not what held then.");
  assert.equal(line([...three, "rbi:nt:12848"], "2023-09-15"),
    "RBI issued these only from 8 May 2025 on, so none of them applied on 15 September 2023. They show what came later on a subject, not what held then.");
  assert.equal(line(three, "2025-11-28"), null, "they are there");
  assert.equal(line([...three, "rbi:nt:12848"], "2025-05-08"), null, "one of them is");
  assert.equal(line(["rbi:nt:13755"], "2026-12-25"), null, "it is issued, and begins later");
  assert.equal(line([], "2023-09-15"), null);
  // one that applied before it was issued
  const early = changed(({ docs }) => { docs.find((d) => d.id === three[0])!.begins = { from: "2025-11-01" }; });
  assert.equal(laterLine(early, three, "2025-11-05"), null);
});

test("what to do next is said where a rule may have lapsed, but not where the card names the next edition", () => {
  const next = (data: Data, id: string, on: string) => stepLine(data, see(data.graph, id, on));
  const step = "Look for newer Directions on the subject from before this date. If none is here, ask RBI.";
  const old = changed((files) => (files.docs.find((d) => d.id === "rbi:nt:12848")!.question_from = "2025-07-01"));
  assert.equal(next(old, "rbi:nt:12848", "2025-06-30"), null);
  assert.equal(next(old, "rbi:nt:12848", "2025-07-01"), step);
  assert.equal(next(old, "rbi:nt:12848", "2025-11-28"), null, "it has ended");
  // one that a list names without a day, one that is known by its number only, and one that is in force
  assert.equal(next(small(), "rbi:nt:12711", "2026-12-21"), step);
  assert.equal(next(small(), "rbi:ref:FIDD.CO.PLAN.BC.5/04.09.01/2020-21", "2025-03-31"), step);
  assert.equal(next(small(), "rbi:md:12957", "2026-12-25"), null);
  const doubt = sets[1]!.data;
  const [edition, by] = [doubt.graph.resolve("rbi:ref:RBI/2010-11/902")!, "2012-01-01"];
  for (const on of [by, "2010-07-04"]) { // the second in the first year after its issue
    assert.equal(see(doubt.graph, edition, on).look, "edition");
    assert.equal(next(doubt, edition, on), null);
  }
  // as long as one that we have not read may not have begun, its own text says more than any newer one
  const own = "Look up its own text at RBI: it should say from when it applies.";
  assert.equal(next(doubt, edition, "2010-07-03"), own);
  for (const on of ["2022-11-01", "2023-07-01", "2023-10-31"]) assert.equal(next(small(), "rbi:nt:12407", on), own, on);
  assert.equal(next(small(), "rbi:nt:12407", "2023-11-01"), step);
  assert.equal(next(small(), "rbi:nt:12407", "2022-10-31"), null, "it is not issued yet");
  assert.equal(next(doubt, "rbi:md:12944", "2025-12-01"), null, "its page is held, and says with what it begins");
  // where a later document repeals it with an exception, that one is to be read, and is named
  const excepted = changed(({ graph }) => {
    const e = graph.edges.find((e) => e.type === "SUPERSEDES")!;
    graph.edges.push({ ...e, id: "f".repeat(16), type: "MAY_REPEAL", src: "rbi:nt:13778", dst: "rbi:md:12957", effective: "2026-12-10" });
  });
  assert.equal(see(excepted.graph, "rbi:md:12957", "2026-12-10").look, "unknown");
  assert.equal(next(excepted, "rbi:md:12957", "2026-12-10"), null);
});

test("RBI's last update without an amendment that we know of is said on every date", () => {
  const data = small();
  const changes = new Changes(data);
  const line = (id: string, on: string) => text(why(data, see(data.graph, id, on), changes.updated(id)));
  const [id, day] = ["rbi:md:12957", "2026-07-15"];
  assert.equal(changes.updated(id).at(-1), day);
  assert.equal(line(id, "2025-11-28"),
    "In force since 28 November 2025. RBI last updated this text on 15 July 2026. What changed isn't known here, so what it said on 28 November 2025 may differ.");
  for (const on of [day, "2026-12-25", "2027-07-01"]) {
    assert.equal(line(id, on), "In force since 28 November 2025. RBI last updated this text on 15 July 2026. What changed isn't known here.");
  }
  // before it begins there is nothing to differ from
  assert.equal(line(id, "2025-11-27"),
    "Begins on 28 November 2025. RBI last updated this text on 15 July 2026. What changed isn't known here.");
  // one that RBI has never updated, and one of which the amendment of that day is known
  assert.equal(line("rbi:nt:12848", "2025-11-27"),
    "In force since 8 May 2025. It ends on 28 November 2025, withdrawn by RBI/2025-26/100.");
  const doubt = sets[1]!.data;
  assert.deepEqual(new Changes(doubt).updated("rbi:md:12942"), []);
  assert.match(text(why(doubt, see(doubt.graph, "rbi:md:12942", "2025-12-01"))),
    /RBI last updated its text on 1 July 2026\. What it said on 1 December 2025 may differ\.$/);
});

test("of several updates that no amendment explains the last one is said, and as RBI's last only if it is", () => {
  const id = "rbi:md:12957"; // the head of its page has 15 July 2026
  const line = (last: string, on: string) => {
    const data = changed((files) => {
      files.docs.find((d) => d.id === id)!.updates = ["2026-03-02", "2026-09-01"];
      files.graph.last_endnote[id] = last;
    });
    return text(why(data, see(data.graph, id, on), new Changes(data).updated(id))).replace("In force since 28 November 2025. ", "");
  };
  assert.equal(line("2026-09-01", "2026-08-01"),
    "RBI last updated this text on 1 September 2026. What changed isn't known here, so what it said on 1 August 2026 may differ.");
  assert.equal(line("2026-09-01", "2026-12-25"), "RBI last updated this text on 1 September 2026. What changed isn't known here.");
  // an amendment explains a later one
  assert.equal(line("2026-10-01", "2026-08-01"),
    "RBI updated this text on 1 September 2026. What changed isn't known here, so what it said on 1 August 2026 may differ. " +
      "RBI last updated its text on 1 October 2026. What it said on 1 August 2026 may differ.");
  assert.equal(line("2026-10-01", "2026-09-15"),
    "RBI updated this text on 1 September 2026. What changed isn't known here. " +
      "RBI last updated its text on 1 October 2026. What it said on 15 September 2026 may differ.");
  assert.equal(line("2026-10-01", "2026-12-25"), "RBI updated this text on 1 September 2026. What changed isn't known here.");
});

test("a day on which RBI updated a rule, and nothing here says how, is not one without changes", () => {
  const changes = new Changes(small());
  assert.equal(text(dayLines(changes.on("2026-07-15"))), "RBI updates the text of 1 rule held here: what changed isn't known.");
  assert.equal(text(dayLines({ ...NOTHING, updated: ["a", "b", "c"] })), "RBI updates the text of 3 rules held here: what changed isn't known.");
  assert.equal(text(dayLines({ ...NOTHING, begin: ["x"], updated: ["a"] })),
    "Of the rules held here, 1 begins. RBI also updates the text of 1: what changed isn't known.");
});

test("where RBI counts otherwise than we do, both numbers are said", () => {
  // two of a date and title may be one here, so without RBI's own count there may be more
  assert.equal(text(dayLines({ ...NOTHING, withdrawn: 7 })), "RBI withdraws at least 7 circulars.");
  assert.deepEqual(withdrawal({ circulars: 7 }), { n: 7, least: true });
  assert.equal(text(dayLines({ ...NOTHING, withdrawn: 7, rbi_count: 7 })), "RBI withdraws 7 circulars.");
  assert.deepEqual(withdrawal({ circulars: 1207, rbi_count: 1300 }), { n: 1300, least: false });
  assert.equal(text(dayLines({ ...NOTHING, withdrawn: 1207, rbi_count: 1300 })),
    "RBI withdraws 1,300 circulars by its own count, and 1,207 by ours.");
  const [first, second] = [{ day: "2025-11-28", circulars: 1207 }, { day: "2026-01-01", circulars: 1 }];
  assert.equal(plain(withdrewLine([first, second])),
    "It withdrew at least 1,207 circulars from 28 November 2025 and at least 1 from 1 January 2026. " +
      "It does not say which rule took the place of which.");
  // the notice counts all that it withdraws, also what goes on a later day
  assert.equal(plain(withdrewLine([{ ...first, rbi_count: 1300 }, second])),
    "It withdrew 1,300 circulars by RBI's own count, which are 1,208 here, as those on one page count once: 1,207 from 28 November 2025 and 1 from " +
      "1 January 2026. " +
      "It does not say which rule took the place of which.");
  assert.equal(plain(withdrewLine([{ ...first, rbi_count: 1208 }, second])),
    "It withdrew 1,208 circulars by RBI's own count: 1,207 from 28 November 2025 and 1 from 1 January 2026. " +
      "It does not say which rule took the place of which.");
  assert.equal(apartLine([first, second]), "Circulars on one page count once.");
  assert.equal(apartLine([{ ...first, rbi_count: 1207 }, second]), "Circulars on one page count once.");
  assert.equal(apartLine([{ ...first, rbi_count: 1300 }, second]),
    "Circulars on one page count once. RBI's notice of 28 November 2025 counts 1,300, and here 1,207 end on that day.");
});

test("beside the key one sentence says why past dates stay open", () => {
  const { timeline } = small();
  const [first, ...rest] = timeline.withdrawn;
  const why = "On past dates much stays open, as RBI often doesn't say when a rule stopped applying";
  assert.equal(pastLine(timeline),
    `${why}: on 28 November 2025 it withdrew 9,445 circulars at once, some of them obsolete by then.`);
  assert.equal(pastLine({ ...timeline, withdrawn: [{ day: first!.day, circulars: 1207 }, ...rest] }),
    `${why}: on 28 November 2025 it withdrew at least 1,207 circulars at once, some of them obsolete by then.`);
  assert.equal(pastLine({ ...timeline, withdrawn: [] }), `${why}.`);
});

test("from which day on it is open whether a rule still holds, and that it stays so, for the drawing", () => {
  const { graph } = small();
  // one that RBI only withdrew years later, one that a list names without a day, one that is known by its number only
  assert.equal(openFrom(graph, "rbi:nt:12407"), "2023-07-01");
  const undated = graph.undatedEnd("rbi:nt:12711")!.from;
  assert.equal(openFrom(graph, "rbi:nt:12711"), undated);
  assert.equal(see(graph, "rbi:nt:12711", undated).look, "unknown");
  assert.equal(openFrom(graph, "rbi:nt:12848"), null, "it held to its last day");
  assert.equal(openFrom(graph, "rbi:md:12957"), null, "it holds");
  const doubt = sets[1]!.data.graph;
  assert.equal(openFrom(doubt, doubt.resolve("rbi:ref:RBI/2010-11/902")!), "2010-07-04");
  for (const { data } of sets) {
    for (const id of [...data.docs.keys(), ...data.stubs.keys()]) {
      const { graph } = data;
      const [from, end, { start }] = [openFrom(graph, id), graph.endOf(id), graph.startOf(id)];
      const open = (on: string) => { const s = see(graph, id, on); return late(s) || s.status.status === "unknown"; };
      if (from === null) continue;
      assert.ok(open(from), `${id} on ${from}`);
      if (end !== null) assert.ok(from < end && open(addDays(end, -1)), `${id} before ${end}`);
      if (start !== null && from > start) assert.ok(!open(addDays(from, -1)), `${id} before ${from}`);
      for (let y = Number(from.slice(0, 4)) + 1; `${y}-01-01` < (end ?? "2028"); y++) assert.ok(open(`${y}-01-01`), `${id} in ${y}`);
    }
  }
});

test("a rule that does not bind everyone yet says whom, and from when", () => {
  const id = "rbi:md:12957";
  const data = changed((files) => {
    files.docs.find((d) => d.id === id)!.later = [
      { group: "small operators", from: "2028-04-01" }, { part: "paragraph 6", from: "2027-01-01" },
    ];
  });
  const line = (on: string) => text(doubts(data, see(data.graph, id, on), on));
  assert.equal(line("2026-12-31"), "Not all of it yet: paragraph 6 from 1 January 2027. Not for everyone yet: small operators from 1 April 2028.");
  assert.equal(line("2027-01-01"), "Not for everyone yet: small operators from 1 April 2028.");
  assert.equal(line("2028-04-01"), "");
  assert.equal(text(dayLines(new Changes(data).on("2028-04-01"))), "Of the rules held here, 1 applies more widely.");
});

test("an amendment that has itself ended is said to have", () => {
  // of one whose paragraphs are known, and of one whose are not
  const known = changed((files) => files.graph.paragraph_changes.forEach((c) => (c.by_ended = "2027-05-01")));
  const line = (data: Data, id: string, on: string) => text(doubts(data, see(data.graph, id, on), on));
  assert.equal(line(known, "rbi:md:12951", "2027-04-30"), "From 1 April 2027, RBI/2026-27/306 replaces paragraphs 26 and 27.");
  assert.equal(line(known, "rbi:md:12951", "2027-05-01"),
    "From 1 April 2027, RBI/2026-27/306 replaces paragraphs 26 and 27. RBI/2026-27/306 itself ended on 1 May 2027. What applies to them since is not known.");
  const doubt = sets[1]!.data;
  assert.equal(line(doubt, "rbi:md:12961", "2026-12-31"), "RBI/2026-27/17 changes Annex I from 27 April 2026. We don't hold that annex.");
  assert.match(line(doubt, "rbi:md:12961", "2027-03-01"),
    /^RBI\/2026-27\/17 changes Annex I from 27 April 2026\. We don't hold that annex\. RBI\/2026-27\/17 itself ended on 1 March 2027\. What applies since is not known\./);
});

test("a rule in force says from when it is not sure that it still applied, up to that day and only if there is one", () => {
  let said = 0;
  for (const { data, name } of sets) {
    const { graph } = data;
    for (const row of [...data.docs.values(), ...data.stubs.values()]) {
      const { id, question_from: day } = row;
      const { start } = graph.startOf(id);
      for (const on of day === undefined ? [start, "2025-11-27"] : [addDays(day, -1), day]) {
        if (on === null) continue;
        const seen = see(graph, id, on);
        const lit = ["on", "part", "doubt"].includes(seen.look) && !late(seen);
        const words = /From (\d{1,2} \w+ \d{4}) on it is not sure that it still applied\./.exec(text(why(data, seen)));
        assert.equal(words?.[1], lit && day !== undefined ? longDate(day) : undefined, `${name} ${id} on ${on}`);
        if (words) said++;
      }
    }
  }
  assert.ok(said > 0);
});

test("how many pages held here are not the rule itself", () => {
  const some = (covers: number, letters = 0) => new Map([...small().docs].map(([id, { cover: _, encloses: __, ...d }], i) =>
    [id, i < covers ? { ...d, cover: true as const } : i < covers + letters ? { ...d, encloses: true as const } : d]));
  assert.equal(coversText({ docs: some(0) }), "");
  assert.equal(coversText({ docs: some(1) }), "1 page of these is only a cover note: the text that it announces or encloses is in a separate file, which is not in here. ");
  const two = "2 pages of these are only a cover note: the text that they announce or enclose is in a separate file, which is not in here. ";
  assert.equal(coversText({ docs: some(2) }), two);
  assert.equal(coversText({ docs: some(2, 2) }), `${two}2 more say what changes, but the notifications that they enclose are not in here. `);
  assert.equal(coversText({ docs: some(2, 1) }), `${two}1 more says what changes, but the notifications that it encloses are not in here. `);
  assert.equal(coversText({ docs: some(0, 1) }), "1 page of these says what changes, but the notifications that it encloses are not in here. ");
});

test("that rules without a title are found by number or date", () => {
  assert.equal(untitledText(0), "");
  assert.equal(untitledText(1), "1 rule has no title here. It can be found by number or date. ");
  assert.equal(untitledText(3612), "3,612 rules have no title here. They can be found by number or date. ");
});
