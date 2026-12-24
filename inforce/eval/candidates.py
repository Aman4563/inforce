"""Gold candidates and their pre-checks (M6).

A *candidate* is a draft gold item before the owner has seen it: a ``GoldItem`` without ``split``
or the owner's ``checker``/``checked_on``/``minutes``, plus a ``cand_id``. Candidates are drafted by
a model and pre-checked automatically — by code and by two models — so the owner reviews fewer, and
better, items. Nothing here is the gold set: candidates live in ``data/cache/gold/candidates.jsonl``
(gitignored) and are promoted to ``eval/gold/items.jsonl`` only after the owner checks them.

Generators (``from_faq``, ``from_paragraphs``) and the two model pre-checks all go through
``inforce.llm.run_batch`` (cached, logged, batched, with the web text wrapped as untrusted data).
The backend runner is injectable so tests pass a fake one; no real model is ever called in tests.

``from_faq`` drafts questions from RBI's own "All you wanted to know about NBFCs" FAQ page. That
page is fetched once, by the owner, with ``inforce fetch faq`` (``fetch_faq`` below): a single
polite GET with Task 4's challenge check, saved to ``data/raw/``. The real page is never committed;
``tests/fixtures/rbi/faq_nbfc.html`` is a clearly synthetic stand-in in the same HTML shape.

The ``code`` pre-check is exactly ``validate``'s per-item rules minus the owner fields (it reuses
``inforce.eval.gold._check_item(code=True)`` — there is no second copy). The two model pre-checks
read each draft and its citations and return a verdict; for an ``unanswerable`` draft they instead
see the top-10 passages a full-strength search returns and say whether those answer it. Which
passages those were is kept in ``prechecks.found``, since the owner judges the draft by them too.
When the generator and a checker share a backend, that checker's verdict is flagged
``same_as_generator``.

Drafting takes a while, and the owner may be reviewing the same file meanwhile: ``add_candidates``
and ``save_prechecks`` change the file as it is when they write, and only their own part of it.
"""

from __future__ import annotations

import dataclasses
import hashlib
import random
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce import llm
from inforce.eval import gold
from inforce.eval.files import Record, read_records, update, write_records
from inforce.eval.gold import Citation, GoldItem, make_id
from inforce.graph.amend_clauses import read_clause
from inforce.graph.changes import clause_effect, is_rule
from inforce.graph.status import Graph, edge_date, qualifies

if TYPE_CHECKING:
    from inforce.models import Chunk
    from inforce.store import Snapshot

# ------------------------------------------------------------------ constants

GEN_TASK, GEN_VERSION = "gold_generate", "v2"  # v2: trap items carry a `change` kind (M6 round 3)
PRE_TASK, PRE_VERSION = "gold_precheck", "v1"
_PROMPTS = Path(__file__).resolve().parents[2] / "prompts"
GEN_PROMPT = _PROMPTS / "gold_generate.md"
PRE_PROMPT = _PROMPTS / "gold_precheck.md"

CANDIDATES_PATH = Path("data/cache/gold/candidates.jsonl")
LLM_CACHE_DIR = Path("data/cache/llm")

# The "All you wanted to know about NBFCs" FAQ (dated Nov 11, 2026), as the research FAQ index
# links it: FAQDisplay.aspx?Id=92. The owner confirms it before the one approved fetch; override
# it with --url. Fetching an extra RBI page is owner-gated, so this URL is never requested in tests.
FAQ_URL = "https://www.rbi.org.in/Scripts/FAQDisplay.aspx?Id=92"
FAQ_DOC_KEY = "rbi:faq:nbfc"  # lock key; its raw file is data/raw/rbi_faq_nbfc.html
FAQ_RAW_NAME = "rbi_faq_nbfc.html"
FAQ_LIMIT = 8  # trimmed to the first eight questions

ENTITIES = ("nbfc", "payments")
_GONE = ("superseded", "withdrawn", "repealed")
_WITHDRAWAL_CLAUSE_CAP = 3  # temporal: at most this many withdrawal sites per identical "after" clause
_SUPPORTS = frozenset({"yes", "no", "partial"})
_CORRECT = frozenset({"yes", "no"})
_ANSWERABLE = frozenset({"yes", "no"})


# ------------------------------------------------------------------ Candidate


@dataclass(frozen=True)
class Candidate:
    """A draft gold item: a ``GoldItem`` minus ``split`` and the owner fields, plus ``cand_id``.

    ``provenance`` carries ``source``, ``source_ref``, ``generator`` and ``prechecks`` (and
    ``recheck``: None here) — everything but the owner's ``checker``/``checked_on``/``minutes``,
    which are added when the item is promoted to the gold set.
    """

    cand_id: str
    id: str
    question: str
    type: str
    as_of: date | None
    entity: str | None
    answer: str | None
    citations: list[Citation] | None = field(default_factory=list)
    trap_source: Citation | None = None
    provenance: dict[str, Any] | None = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cand_id": self.cand_id,
            "id": self.id,
            "question": self.question,
            "type": self.type,
            "as_of": self.as_of.isoformat() if isinstance(self.as_of, date) else self.as_of,
            "entity": self.entity,
            "answer": self.answer,
            "citations": [c.to_dict() for c in (self.citations or [])],
            "trap_source": self.trap_source.to_dict() if self.trap_source is not None else None,
            "provenance": self.provenance,
        }

    @classmethod
    def from_dict(cls, data: Any) -> Candidate:
        if not isinstance(data, dict):
            data = {}
        cites = data.get("citations")
        trap = data.get("trap_source")
        return cls(
            cand_id=data.get("cand_id"),
            id=data.get("id"),
            question=data.get("question"),
            type=data.get("type"),
            as_of=gold._parse_date(data.get("as_of")),
            entity=data.get("entity"),
            answer=data.get("answer"),
            citations=[Citation.from_dict(c) for c in cites] if isinstance(cites, list) else None,
            trap_source=Citation.from_dict(trap) if trap is not None else None,
            provenance=data.get("provenance", {}),
        )

    def to_gold_item(self) -> GoldItem:
        """The candidate as a ``GoldItem`` with no ``split`` yet, for the shared checks."""
        return GoldItem(
            id=self.id, question=self.question, type=self.type, as_of=self.as_of,
            entity=self.entity, answer=self.answer, citations=self.citations,
            trap_source=self.trap_source, split=None, provenance=self.provenance)


def cand_id(prefix: str, question: str, as_of: date | None = None) -> str:
    """A stable id for a candidate. ``as_of`` is part of it so a temporal pair, which shares most
    of its wording, gets two different ids."""
    stamp = as_of.isoformat() if isinstance(as_of, date) else ""
    digest = hashlib.sha1(f"{prefix}|{stamp}|{question}".encode()).hexdigest()[:10]
    return f"c-{prefix}-{digest}"


def read_candidates(path: str | Path = CANDIDATES_PATH) -> list[Candidate]:
    return [Candidate.from_dict(r) for r in read_records(path)]


def write_candidates(cands: list[Candidate], path: str | Path = CANDIDATES_PATH) -> None:
    write_records(path, (c.to_dict() for c in cands))


def add_candidates(new: list[Candidate], path: str | Path = CANDIDATES_PATH) -> int:
    """Append the drafts the file does not hold yet, and say how many that was."""
    added: list[Record] = []

    def append(held: list[Record]) -> list[Record]:
        seen = {r.get("cand_id") for r in held}
        added.extend(c.to_dict() for c in new if c.cand_id not in seen)
        return [*held, *added]

    update(path, append)
    return len(added)


def save_prechecks(checked: list[Candidate], path: str | Path = CANDIDATES_PATH) -> int:
    """Write the verdicts of ``precheck`` into the file, and say how many drafts got theirs. One
    that was edited or removed since the models read it is left as it is: the verdicts are not
    about its text."""
    read = {c.cand_id: c.to_dict() for c in checked}
    text = ("question", "answer", "type", "as_of", "entity", "citations", "trap_source")
    saved = 0

    def note(held: list[Record]) -> list[Record]:
        nonlocal saved
        for r in held:
            c = read.get(r.get("cand_id"))
            if c is not None and all(r.get(k) == c[k] for k in text):
                r["provenance"] = {**(r.get("provenance") or {}),
                                   "prechecks": c["provenance"]["prechecks"]}
                saved += 1
        return held

    update(path, note)
    return saved


# ------------------------------------------------------------------ FAQ page


def faq_items(html: str) -> list[dict[str, str]]:
    """The FAQ's questions and their page answers, in order, trimmed to the first ``FAQ_LIMIT``.
    Questions are the ``p.faq-question`` nodes; the answer is the text up to the next question."""
    from selectolax.lexbor import LexborHTMLParser

    tree = LexborHTMLParser(html)
    out: list[dict[str, str]] = []
    for node in tree.css("p.faq-question"):
        q = _clean(node.text())
        q = _strip_number(q)
        answer = ""
        sib = node.next
        while sib is not None and not _is_question(sib):
            if sib.tag in ("p", "div") and _clean(sib.text()):
                answer = _clean(sib.text())
                break
            sib = sib.next
        if q:
            out.append({"question": q, "answer": answer})
        if len(out) >= FAQ_LIMIT:
            break
    return out


def faq_questions(html: str) -> list[str]:
    """Just the FAQ questions (see ``faq_items``)."""
    return [it["question"] for it in faq_items(html)]


def _is_question(node: Any) -> bool:
    return node.tag == "p" and "faq-question" in (node.attributes.get("class") or "")


def _clean(text: str | None) -> str:
    return " ".join((text or "").split())


def _strip_number(text: str) -> str:
    return re.sub(r"^(?:Q\.?\s*)?\d+\.\s*", "", text).strip()


def fetch_faq(client, lock, *, url: str = FAQ_URL, today: date) -> Path:
    """One polite GET of the FAQ page, with Task 4's challenge check, recorded in corpus.lock and
    saved to the lock's raw folder (``data/raw/rbi_faq_nbfc.html``).

    The fetch runs under the lock like every other RBI page, so it is recorded and the capped
    download budget is respected. If the lock already holds an ``ok`` entry for the FAQ **and** the
    saved file is present, the page is returned without a GET — an existing save is never
    overwritten and the budget is not spent twice. Raises ``inforce.ingest.http.Blocked`` on a
    challenge or a blocking status, and ``ValueError`` if the page is not served as HTML. **Never
    call this against the live site without the owner's approval**; tests drive it with a mocked
    transport.
    """
    from inforce.ingest.http import Blocked, content_sha256, is_challenge
    from inforce.models import LockEntry

    path = lock.raw_path(FAQ_DOC_KEY)
    held = lock.entries.get(FAQ_DOC_KEY)
    if held is not None and held.status == "ok" and path.exists():
        return path  # already saved under the lock: do not re-fetch or overwrite

    result = client.get(url, expect="html")
    if result.status == "blocked":
        raise Blocked(url)
    if result.status != "ok" or result.body is None:
        raise ValueError(f"FAQ page not served as HTML ({result.status}): {url}")
    if is_challenge(result.body, "html"):  # belt and suspenders: get() already classifies this
        raise Blocked(url)
    try:
        csha = content_sha256(result.body)
    except Exception:  # noqa: BLE001 - a content hash is best-effort for this one page
        csha = None
    entry = LockEntry(doc_key=FAQ_DOC_KEY, url=url, fetched_on=today.isoformat(),
                      first_seen=today.isoformat(),
                      raw_sha256=hashlib.sha256(result.body).hexdigest(), content_sha256=csha,
                      etag=result.etag, last_modified=result.last_modified, status="ok")
    lock.upsert(entry, body=result.body)
    lock.save()
    return path


# ------------------------------------------------------------------ prompt rendering


def _render_gen(items: list[dict]) -> str:
    return f"{GEN_PROMPT.read_text(encoding='utf-8').strip()}\n\n{llm.untrusted_block(items)}"


def _render_pre(items: list[dict]) -> str:
    return f"{PRE_PROMPT.read_text(encoding='utf-8').strip()}\n\n{llm.untrusted_block(items)}"


def _generator(backend: str, r: llm.LLMResult) -> dict[str, Any]:
    return {"backend": backend, "model": r.model, "cli_version": r.cli_version, "date": r.date}


def _provenance(source: str, source_ref: str, generator: dict[str, Any] | None) -> dict[str, Any]:
    return {"source": source, "source_ref": source_ref, "generator": generator,
            "prechecks": {}, "recheck": None}


# ------------------------------------------------------------------ snapshot helpers


def _entity_of(snap: Snapshot, doc_id: str) -> str | None:
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None
    for e in ENTITIES:
        if e in (doc.entity_types or []):
            return e
    return None


# A paragraph is a *substantive rule* we may cite only if it is not a heading and is either a
# numbered clause or a table row. On RBI pages the unnumbered text blocks at the top are the
# letterhead (a "RBI/..." ref line), the date, the addressee and salutation, and the title/preamble
# — never the rule — so requiring a number (or a table row) rejects that boilerplate. See the
# coordinator review (Critical 1): the old "first usable paragraph" cited exactly that letterhead.
_LEADING_NUM = re.compile(r'[\s"\u201c\u2018\'\[(]*\(?(\d{1,3}[A-Z]?)\)?[.)]')

# Sentence boundary: a full stop after a letter/closing bracket (never after a digit, so a clause
# number such as "27." is not a boundary), followed by whitespace. Used to take a verbatim span of
# a paragraph that is too long to cite whole (an amended rule can run past MAX_QUOTE_CHARS). The
# abbreviation guard (``_sentence_ends``) stops the span from ending mid-sentence at "viz.", "i.e.",
# "No.", a single initial, etc. (Round-3 #6).
_SENT_END = re.compile(r'(?<=[A-Za-z)\]"\u201d\u2019])\.\s')
_ABBREV = frozenset({
    "viz", "eg", "ie", "etc", "no", "nos", "rs", "vs", "mr", "mrs", "ms", "dr", "sr", "prof",
    "st", "ltd", "pvt", "co", "inc", "vol", "para", "paras", "pp", "fig", "cl", "sec", "reg",
    "art", "ch", "sch"})


def _sentence_ends(text: str) -> list[int]:
    """Indices just past each real sentence-ending full stop in ``text``. A full stop whose word is
    a known abbreviation ("viz.", "No.") or a single initial ("A.") is not a boundary, so a span
    does not end mid-sentence there (Round-3 #6)."""
    ends = []
    for m in _SENT_END.finditer(text):
        dot = m.start()  # the '.'
        k = dot
        while k > 0 and text[k - 1].isalpha():
            k -= 1
        word = text[k:dot]
        if len(word) == 1 or word.lower() in _ABBREV:
            continue  # an abbreviation or an initial, not a sentence end
        ends.append(dot + 1)
    return ends


# A *rule* quote: the verbatim text we would cite must itself carry a rule, not a lead-in, an
# addressee/signature line, or an amendment instruction. An obligation/permission/definition verb
# must be present ("shall", "may", "means", "shall apply", …); "may" is matched case-sensitively so
# a date ("dated May 7, 2015") is not read as a rule. A quote that ends in a forward pointer to an
# enumeration ("…as per the following method.", "…as under:", a bare trailing colon) is a lead-in,
# not a rule (Round-3 #7, para 92). A quote that ``read_clause`` parses as an amendment instruction
# ("In paragraph 3, sub-paragraph (ii)…") is an instruction, not a standalone rule. See the
# coordinator review (Round-3 #1/#4/#7): one predicate for trap sources, withdrawal "before"
# citations, the new wording, and single-fact passages.
_RULE_VERB = re.compile(
    r'\b(?:shall|must|means?|includes?|is\s+required|are\s+required|is\s+to\b|are\s+to\b'
    r'|is\s+permitted|are\s+permitted|is\s+prohibited|are\s+prohibited|applies|apply|applicable'
    r'|should)\b', re.IGNORECASE)
_RULE_MAY = re.compile(r'\bmay\b')  # case-sensitive: the modal "may", not the month "May"
_FWD_POINTER = re.compile(
    r'(?::'
    r'|\bas\s+under'
    r'|\bas\s+follows'
    r'|\bas\s+(?:detailed|given|specified|set\s+out|mentioned)\s+below'
    r'|\bas\s+per\s+the\s+following(?:\s+\w+){0,3}'
    r'|\bthe\s+following(?:\s+\w+)?'
    r'|\bnamely'
    r'|\bhereunder'
    r')\s*[.:]?\s*$', re.IGNORECASE)


# A multi_hop hop is substantive when its quote ends like a completed statement: a full stop,
# exclamation, question mark or semicolon (a semicolon terminates a complete numbered list clause —
# e.g. "…paragraph 25(2) of these Directions;"), optionally followed by one closing bracket or
# quote. This rejects a lead-in ending in a comma or colon and a bare numbered title (no terminal
# punctuation) without needing the full rule-verb predicate. Including the semicolon reproduces the
# reviewer's measured yield (~30 pairs across 18 documents); a comma or colon is still a lead-in.
_SENTENCE_END = re.compile(r'[.!?;][)\]"\'\u201d\u2019]?$')


def _citable_reference(p, quote: str) -> bool:
    """A multi_hop hop (source **and** target are both checked). Unlike a rule citation, a reference
    may be a definition or a list item, so the full rule predicate is too strict; but it must not be
    a bare heading, a lead-in ending in a comma or colon, or a numbered title with no sentence end
    (Round-3 re-review #2 follow-up). A table row is exempt from the sentence-punctuation rule (its
    cells are not a sentence)."""
    if p.kind == "heading":
        return False
    if p.kind == "table_row":
        return True
    return _SENTENCE_END.search(quote.rstrip()) is not None


def _quote_is_rule(quote: str) -> bool:
    """True when ``quote`` reads as a self-contained rule: it carries a rule verb, does not end in a
    forward pointer to an enumeration, and is not an amendment instruction (Round-3 #1/#4/#7)."""
    q = (quote or "").strip()
    if not q:
        return False
    if read_clause(q) is not None:
        return False  # an amendment instruction ("In paragraph 3, …"), not a standalone rule
    if _FWD_POINTER.search(q):
        return False  # a lead-in to an enumeration (para 92, a bare trailing colon)
    return bool(_RULE_VERB.search(q) or _RULE_MAY.search(q))

# Numbered clauses that are still not a *substantive rule*: a short title / commencement, a
# "comes into effect" or "Amendment Directions" preamble, or the repeal-and-saving clause. These
# are the boilerplate the coordinator flagged ("These Directions shall be called…", "With the issue
# of these Directions…"); they are never the rule a citation should point at.
_BOILER = re.compile(
    r"shall be (?:called|known as)"
    r"|short title and commencement"
    r"|shall come into (?:force|effect)"
    r"|\bamendment directions\b"
    r"|these (?:master )?directions (?:encompass|consolidate)"
    r"|with the issue of these (?:directions|guidelines|master directions)",
    re.IGNORECASE)

# An amending clause inside an amending document: "(1) Para 26 shall be substituted…",
# "(3) Paragraph 27A shall be inserted…". The new wording follows such a clause; the clause itself
# is not the new rule, and the next amending clause bounds the search for it.
_AMEND_CLAUSE = re.compile(r'^\s*\(?\d{1,3}\)?[.)]?\s+Para(?:graph)?\s+\d', re.IGNORECASE)


def _is_substantive(p) -> bool:
    return p.kind != "heading" and (p.number is not None or p.kind == "table_row")


def _is_rule_para(p) -> bool:
    """A *numbered rule* paragraph: a numbered clause (not a heading, a change-note, boilerplate, or
    an unnumbered/table row) that may carry a rule. Shared by the trap source and the withdrawal
    "before" citation, which both require a numbered clause — a signature/table row such as
    "Place : | For and on behalf of" (number None) is rejected here (Round-3 #1/#4)."""
    return (p.kind != "heading" and p.number is not None and is_rule(p)
            and not _is_boilerplate(p))


def _is_boilerplate(p) -> bool:
    return bool(_BOILER.search(p.text))


def _is_amending_clause(p) -> bool:
    return bool(_AMEND_CLAUSE.match(p.text))


def _leading_num(text: str) -> str | None:
    m = _LEADING_NUM.match(text)
    return m.group(1) if m else None


def _para_by_id(doc, para_id: str):
    return next((p for p in doc.paragraphs if p.para_id == para_id), None)


def _span(text: str, doc) -> str | None:
    """A verbatim quote of ``text`` that passes the shared quote check (``gold.quote_ok``) against
    ``doc``: the whole paragraph when it already fits, else the longest leading run of whole
    sentences that does — so an amended rule longer than ``MAX_QUOTE_CHARS`` still yields a usable
    quote (Round-2 #2). ``None`` when even the first sentence cannot be used (too long, or not
    unique in the document)."""
    text = (text or "").strip()
    if not text:
        return None
    if gold.quote_ok(text, doc):
        return text
    for end in reversed(_sentence_ends(text)):
        cand = text[:end].strip()
        if cand and gold.quote_ok(cand, doc):
            return cand
    return None


def _rule_span(text: str, doc) -> str | None:
    """A verbatim span of ``text`` (``_span``) that *itself* carries a rule (``_quote_is_rule``), so
    truncating a long rule to a lead-in first sentence is caught (Round-3 #7). ``None`` otherwise."""
    q = _span(text, doc)
    return q if q is not None and _quote_is_rule(q) else None


def _pick_paragraph(snap: Snapshot, doc_id: str, prefer: list[str] | None = None,
                    *, table_only: bool = False):
    """The first substantive rule paragraph of ``doc_id`` (``_is_substantive``) for which ``_span``
    yields a usable quote, as ``(doc, paragraph, quote)``. When ``prefer`` is given only those
    paragraph ids are considered, in that order, so the quote comes from a known anchor (a chunk's
    own paragraphs, or the one paragraph an amendment targets) — there is no document-wide fallback
    to the letterhead. ``(doc, None, None)`` when none qualifies; ``(None, None, None)`` if not
    held."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None, None, None
    if prefer is not None:
        order = [p for pid in prefer for p in (_para_by_id(doc, pid),) if p is not None]
    else:
        order = list(doc.paragraphs)
    for p in order:
        if table_only and p.kind != "table_row":
            continue
        if not table_only and not _is_substantive(p):
            continue
        quote = _span(p.text, doc)
        if quote is not None:
            return doc, p, quote
    return doc, None, None


def _pick_quote(snap: Snapshot, doc_id: str, prefer: list[str] | None = None) -> str | None:
    """A usable quote of the first substantive paragraph of ``doc_id`` (see ``_pick_paragraph``);
    ``None`` when the document holds none."""
    _doc, _p, quote = _pick_paragraph(snap, doc_id, prefer)
    return quote


def _today() -> date:
    """The current date (IST), the default ``as_of`` for a timeless draft. Monkeypatched in tests
    so generation is deterministic; the owner never dates a draft in the future (Round-2)."""
    from inforce.ingest.fetch import today_ist

    return date.fromisoformat(today_ist())


def _stratified(chunks: list[Chunk], seed: int, n: int | None = None) -> list[Chunk]:
    """Chunks sampled stratified by document: a seeded shuffle within each document, then one
    chunk taken from each document in turn (round-robin), up to ``n`` (all when None)."""
    groups: dict[str, list[Chunk]] = defaultdict(list)
    for c in chunks:
        groups[c.doc_id].append(c)
    rng = random.Random(seed)
    doc_ids = sorted(groups)
    for d in doc_ids:
        rng.shuffle(groups[d])
    rng.shuffle(doc_ids)
    out: list[Chunk] = []
    more = True
    while more and (n is None or len(out) < n):
        more = False
        for d in doc_ids:
            if groups[d]:
                out.append(groups[d].pop())
                more = True
                if n is not None and len(out) >= n:
                    break
    return out


# ------------------------------------------------------------------ from_faq


def from_faq(html: str, snap: Snapshot, backend: str, *, retriever=None, graph: Graph | None = None,
             runner: llm.Runner | None = None, config: dict | None = None,
             cache_dir: str | Path = LLM_CACHE_DIR,
             run_date: str | None = None) -> list[Candidate]:
    """Draft one ``single_fact`` candidate per FAQ question. The model proposes the in-force
    answer and a verbatim quote from a held page; the page's own answer is kept in ``source_ref``
    for the owner but is never the gold answer. ``retriever(question) -> list[{doc_id, text}]``
    supplies the in-force passages shown for that question; the default runs the full-strength
    search per question (not a dump of every document's first paragraph — see Critical 3). A
    drafted citation is kept only when its quote passes the shared check and the cited paragraph is
    in force on the drafted ``as_of``; a question the model cannot ground that way is dropped.
    Raises ``ValueError`` if the page yields no questions."""
    pairs = faq_items(html)
    if not pairs:
        raise ValueError("no questions parsed from the FAQ page; check the page or the parser")
    g = graph or Graph(snap)
    find = retriever or _faq_retriever(snap, g, Path(cache_dir))

    items = [{"id": str(i), "type": "faq", "question": p["question"], "page_answer": p["answer"],
              "context": find(p["question"])} for i, p in enumerate(pairs)]
    results = llm.run_batch(GEN_TASK, GEN_VERSION, items, _render_gen, backend,  # type: ignore[arg-type]
                            cache_dir=Path(cache_dir), runner=runner, config=config,
                            run_date=run_date)
    out: list[Candidate] = []
    for p, r in zip(pairs, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        doc_id, quote = o.get("doc_id"), o.get("quote")
        as_of = gold._parse_date(o.get("as_of")) or _today()  # a timeless FAQ answer is "as of today"
        entity = o.get("entity")
        # Keep the citation only when it is a usable in-force quote the model actually drew on.
        if not (isinstance(doc_id, str) and isinstance(quote, str)):
            continue
        try:
            doc = snap.doc(doc_id)
        except KeyError:
            continue
        if not gold.quote_ok(quote, doc) or not _para_in_force(g, snap, doc_id, quote, as_of, entity):
            continue
        prov = _provenance("rbi_faq", f"FAQ question: {p['question']} | page answer: {p['answer']}",
                           _generator(backend, r))
        out.append(Candidate(cand_id=cand_id("faq", q, as_of), id=make_id(q), question=q,
                             type="single_fact", as_of=as_of, entity=entity,
                             answer=o.get("answer"), citations=[Citation(doc_id, quote)],
                             provenance=prov))
    return out


def _faq_retriever(snap: Snapshot, graph: Graph, cache_dir: Path):
    """The default FAQ context: the full-strength search's top in-force passages for a question.
    Built lazily (and once); it uses the real models, so tests inject a stub instead."""
    from inforce.index.build import build_index
    from inforce.pipeline.retrieve import FULL_CONFIG, Query, retrieve

    idx = build_index(snap, "breadcrumb", late_interaction=True,
                      cache_dir=Path(cache_dir).parent / "index")
    by_id = {c.chunk_id: c for c in idx.chunks}
    day = _today()

    def find(question: str) -> list[dict]:
        res = retrieve(Query(question, day, None), FULL_CONFIG, idx, graph, {})
        out = []
        for cid in res.ranked[:10]:
            c = by_id.get(cid)
            if c is not None:
                out.append({"doc_id": c.doc_id, "text": c.text})
        return out

    return find


# ------------------------------------------------------------------ from_paragraphs

_GENERIC = frozenset({"single_fact", "table_lookup", "multi_hop"})


def from_paragraphs(chunks: list[Chunk], type: str, n: int, backend: str, *, snap: Snapshot,
                    graph: Graph, seed: int = 4563, as_of: date | None = None,
                    runner: llm.Runner | None = None, config: dict | None = None,
                    cache_dir: str | Path = LLM_CACHE_DIR,
                    run_date: str | None = None) -> list[Candidate]:
    """Draft up to ``n`` candidates of ``type`` from passages sampled stratified by document.

    - ``trap``: from a rule paragraph that no longer applies (``trap_source`` cites the old
      passage). Drawn by kind so no kind crowds out the others: an AMENDS substitution answers from
      the wording that replaced it; a withdrawal/repeal answers from the clause that withdrew or
      repealed it; a supersession answers from the closest corresponding passage in the successor
      document. Deletions (no replacement) and sources with no citable answer are skipped.
    - ``in_force_temporal``: built on an AMENDS or WITHDRAWN_BY edge, as a pair with ``as_of`` on
      either side of the edge's date, each citing a passage in force on its own date. Amendment
      sites are ordered first; withdrawal sites follow, those with repeated withdrawing clauses
      moved after the first few, none dropped.
    - ``unanswerable``: an in-lens question the held pages do not answer (no citation).
    - ``single_fact`` / ``table_lookup``: a question grounded in one sampled passage, which it
      cites. ``multi_hop``: two distinct paragraphs (same or different document) joined by a
      REFERS_TO cross-reference, both cited.
    """
    kw = {"backend": backend, "snap": snap, "graph": graph, "seed": seed, "runner": runner,
          "config": config, "cache_dir": Path(cache_dir), "run_date": run_date}
    if type == "trap":
        return _trap(chunks, n, **kw)
    if type == "in_force_temporal":
        return _temporal(chunks, n, **kw)
    if type == "unanswerable":
        return _unanswerable(chunks, n, as_of=as_of, **kw)
    if type in _GENERIC:
        return _generic(chunks, type, n, as_of=as_of, **kw)
    raise ValueError(f"from_paragraphs cannot draft {type!r}")


def _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date,
           render=_render_gen):
    return llm.run_batch(GEN_TASK, GEN_VERSION, items, render, backend,
                         cache_dir=cache_dir, runner=runner, config=config, run_date=run_date)


def _render_gen_context(context: list[dict]):
    """A generate render that shows one shared context block (as untrusted data) once, before the
    per-item block. Used by ``unanswerable`` so the covered-topics context is not repeated per
    item. Each item still carries a digest of this context, so ``run_batch``'s cache tracks it."""
    def render(items: list[dict]) -> str:
        head = GEN_PROMPT.read_text(encoding="utf-8").strip()
        shared = llm.untrusted_block([{"shared_context": context}])
        return f"{head}\n\nShared context (topics the held pages cover):\n{shared}\n\n" \
               f"{llm.untrusted_block(items)}"
    return render


def _status(graph, node, on, audience=None):
    if not isinstance(on, date):
        return None
    try:
        return graph.status_on(node, on, audience).status
    except KeyError:
        return None


def _para_in_force(graph, snap, doc_id, quote, on, entity):
    """True if the paragraph holding ``quote`` is in force on ``on`` for ``entity`` (the same
    check the code pre-check makes, so a kept citation passes it)."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return False
    node = gold._quote_para(quote, doc) or doc_id
    return _status(graph, node, on, entity) == "in_force"


def _pick_in_force(snap, graph, doc_id, on, *, table_only=False):
    """A usable in-force ``Citation`` for the first substantive, non-boilerplate paragraph of
    ``doc_id`` on ``on`` (for the document's audience), or ``None``. A utility for a stable
    citation; it is **not** used to answer a trap or withdrawal successor, which must correspond to
    its source rather than fall back to some paragraph of the new document (STRUCTURAL #1)."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None
    ent = _entity_of(snap, doc_id)
    for p in doc.paragraphs:
        if table_only:
            if p.kind != "table_row":
                continue
            quote = _span(p.text, doc)
        else:
            if not _is_rule_para(p):
                continue
            quote = _rule_span(p.text, doc)
        if quote is not None and _para_in_force(graph, snap, doc_id, quote, on, ent):
            return Citation(doc_id, quote)
    return None


def _new_rule_citation(snap, graph, amended_para_id, edge, on):
    """The substituted new wording for an amended paragraph, read from the amending document itself.

    Scan that document from just AFTER its amending clause (the paragraph that holds ``edge``'s
    evidence quote, e.g. "(1) Para 26 shall be substituted by the following, namely:") up to the
    next amending clause, skipping commencement/effective-date boilerplate, and take the first
    paragraph whose leading number matches the amended paragraph's — as a usable span in force on
    ``on`` (Round-2 #2/#3). Searching only after the clause, and matching the amended number, keeps
    it off the commencement clause ("3. The Amendment Directions shall come into effect…") that a
    whole-document number match would otherwise hit. A clause that *deletes* the paragraph
    ("(1) Para 3 shall be deleted.") has no substituted wording, so it yields no citation even when
    the amending document happens to hold its own clause of the same number (Round-3 #5): only a
    ``replaced`` effect is followed. ``None`` when the new wording is not held there, so the site is
    dropped rather than mis-cited."""
    src_doc = snap.doc(graph.doc_of(amended_para_id))
    amended = _para_by_id(src_doc, amended_para_id)
    want = str(amended.number).strip("()") if amended and amended.number else None
    if not want:
        return None
    quote = (edge.evidence.quote or "").strip()
    if clause_effect(quote, want) != "replaced":
        return None  # a deletion/partial amendment has no substituting wording to cite (#5)
    adoc_id = edge.evidence.doc_id
    try:
        adoc = snap.doc(adoc_id)
    except KeyError:
        return None
    clause_i = next((i for i, p in enumerate(adoc.paragraphs) if quote and quote in p.text), None)
    if clause_i is None:
        return None
    ent = _entity_of(snap, adoc_id)
    for p in adoc.paragraphs[clause_i + 1:]:
        if _is_amending_clause(p):
            break  # reached the next clause; the new text (if any) lay between the two
        if _is_boilerplate(p) or _leading_num(p.text) != want:
            continue
        q = _rule_span(p.text, adoc)  # the substituted wording must itself read as a rule (#7)
        if q is not None and _para_in_force(graph, snap, adoc_id, q, on, ent):
            return Citation(adoc_id, q)
    return None


_CORRESPOND_FLOOR = 0.25  # normalised word-overlap a corresponding passage must clear (Round-3 #2)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", (text or "").lower()))


def _overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if (a or b) else 0.0


def _edges_into(graph, snap):
    """WITHDRAWN_BY / REPEALS edges that remove a document, indexed by the resolved document they
    target (built once, not per paragraph). These carry the clause that effects the removal."""
    into: dict[str, list] = defaultdict(list)
    for e in snap.edges:
        if e.type not in ("WITHDRAWN_BY", "REPEALS") or not qualifies(e) or e.audience is not None:
            continue
        d = graph.resolve(e.dst)
        dd = graph.doc_of(d) if d and "/" in d else d
        if dd:
            into[dd].append(e)
    return into


def _corresponding_passage(snap, graph, src_para_id, succ_doc_id, on):
    """The passage of the successor document ``succ_doc_id`` that corresponds most closely to the
    superseded paragraph ``src_para_id`` — the substantive rule paragraph with the highest
    normalised word overlap, in force on ``on`` and above ``_CORRESPOND_FLOOR`` (Round-3 #2,
    supersession). ``None`` when nothing clears the floor. The corpus holds no superseded document
    with a held successor, so this floor is uncalibrated and kept conservative (see the report)."""
    try:
        sdoc = snap.doc(graph.doc_of(src_para_id))
        ddoc = snap.doc(succ_doc_id)
    except KeyError:
        return None
    src = _para_by_id(sdoc, src_para_id)
    if src is None:
        return None
    sw = _words(src.text)
    ent = _entity_of(snap, succ_doc_id)
    best: tuple[float, str | None] = (_CORRESPOND_FLOOR, None)
    for p in ddoc.paragraphs:
        if not _is_rule_para(p):
            continue
        q = _rule_span(p.text, ddoc)
        if q is None:
            continue
        j = _overlap(sw, _words(q))
        if j >= best[0] and _para_in_force(graph, snap, succ_doc_id, q, on, ent):
            best = (j, q)
    return Citation(succ_doc_id, best[1]) if best[1] is not None else None


def _trap_answer(snap, graph, doc_id, pid, into, on):
    """The answer citation (and ``change`` kind) for a trap whose source is paragraph ``pid`` of the
    gone document ``doc_id``: the withdrawing/repealing clause when one is held (``change`` is
    ``withdrawn`` or ``repealed``), else the closest corresponding passage in a held successor
    (``superseded``). ``(None, None)`` when nothing citable."""
    for e in into.get(doc_id, ()):
        cit = _evidence_citation(snap, graph, e, on)
        if cit is not None:
            return cit, ("repealed" if e.type == "REPEALS" else "withdrawn")
    docset = {d.doc_id for d in snap.docs}
    for succ in graph.successors(doc_id, on):
        if succ in docset:
            cit = _corresponding_passage(snap, graph, pid, succ, on)
            if cit is not None:
                return cit, "superseded"
    return None, None


def _trap(chunks, n, *, backend, snap, graph, seed, runner, config, cache_dir, run_date):
    # Traps are drawn by *kind* so one kind never crowds out the others (Round-3 #1): AMENDS
    # paragraph substitutions first (two of which, paras 26 and 27, share one document — so no
    # one-per-document cap here), then gone whole documents taken round-robin across distinct
    # answer clauses so repeals (distinct clauses) are not buried under the one mass-withdrawal
    # clause that removes most documents. Every trap source is a numbered rule paragraph
    # (``_is_rule_para``) quoted as a rule span; its answer corresponds to the change.
    sampled: dict[str, list[str]] = defaultdict(list)
    for c in _stratified(chunks, seed):
        sampled[c.doc_id].extend(c.para_ids)
    into = _edges_into(graph, snap)
    usable = []  # (trap_doc, trap_quote, as_of, answer Citation, change)
    seen = set()  # (doc_id, quote): dedupe trap sources (Minor)
    used_docs = set()

    def take(trap_doc, pid, when, answer, change):
        if answer is None or trap_doc in used_docs and change != "amended":
            return
        p = _para_by_id(snap.doc(trap_doc), pid)
        if p is None or not _is_rule_para(p):
            return
        tq = _rule_span(p.text, snap.doc(trap_doc))
        if tq is None or (trap_doc, tq) in seen:
            return
        seen.add((trap_doc, tq))
        usable.append((trap_doc, tq, when, answer, change))

    # 1) AMENDS substitutions (paragraph-level), from the amended paragraphs themselves.
    for pid in sorted(graph.paragraph_changes):
        if len(usable) >= n:
            break
        try:
            last = graph.status_on(pid, date.max, None)
        except KeyError:
            continue
        if last.status not in _GONE or last.since is None:
            continue
        edge = next((e for e in graph.successor_edges(pid, last.since) if e.type == "AMENDS"), None)
        if edge is None:
            continue
        take(graph.doc_of(pid), pid, last.since, _new_rule_citation(snap, graph, pid, edge, last.since),
             "amended")
    for td, _tq, _when, _cite, _ch in usable:
        used_docs.add(td)

    # 2) gone documents, bucketed by answer clause, then taken round-robin across distinct clauses.
    buckets: dict[str, list] = defaultdict(list)
    for doc_id in sorted(sampled):
        if doc_id in used_docs:
            continue
        try:
            st = graph.status_on(doc_id, date.max, None)
        except KeyError:
            continue
        if st.status not in _GONE or st.since is None:
            continue
        doc = snap.doc(doc_id)
        pid = next((p for p in sampled[doc_id]
                    if (q := _para_by_id(doc, p)) is not None and _is_rule_para(q)
                    and _rule_span(q.text, doc) is not None), None)
        if pid is None:
            continue
        answer, change = _trap_answer(snap, graph, doc_id, pid, into, st.since)
        if answer is None:
            continue
        buckets[answer.quote].append((doc_id, pid, st.since, answer, change))
    queues = [buckets[k] for k in sorted(buckets)]
    while queues and len(usable) < n:
        progressed = False
        for q in queues:
            if len(usable) >= n:
                break
            if q:
                doc_id, pid, when, answer, change = q.pop(0)
                before = len(usable)
                take(doc_id, pid, when, answer, change)
                if len(usable) > before:
                    used_docs.add(doc_id)
                progressed = True
        if not progressed:
            break

    items = [{"id": str(i), "type": "trap", "change": change,
              "source": {"doc_id": td, "text": tq},
              "answer_source": {"doc_id": cite.doc_id, "text": cite.quote}}
             for i, (td, tq, _when, cite, change) in enumerate(usable)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (td, tq, when, cite, change), r in zip(usable, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        prov = _provenance("llm", f"{change} passage of {td} -> answer {cite.doc_id}",
                           _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id("trap", q, when), id=make_id(q), question=q, type="trap", as_of=when,
            entity=_entity_of(snap, cite.doc_id), answer=o.get("answer"),
            citations=[cite], trap_source=Citation(td, tq), provenance=prov))
    return out


def _anchored_in_force(snap, graph, doc_id, pids, on):
    """A usable in-force ``Citation`` for the first substantive, non-boilerplate paragraph of
    ``doc_id`` among the sampled paragraph ids ``pids`` (in order), or ``None``. Anchoring the quote
    on a passage the run actually sampled keeps the withdrawn-document "before" quote off the
    document's letterhead (STRUCTURAL #1: no document-wide fallback)."""
    try:
        doc = snap.doc(doc_id)
    except KeyError:
        return None
    ent = _entity_of(snap, doc_id)
    for pid in pids:
        p = _para_by_id(doc, pid)
        if p is None or not _is_rule_para(p):
            continue  # a numbered rule clause, not a lead-in / address list / signature (Round-3 #4)
        q = _rule_span(p.text, doc)
        if q is not None and _para_in_force(graph, snap, doc_id, q, on, ent):
            return Citation(doc_id, q)
    return None


def _evidence_citation(snap, graph, edge, on):
    """The clause that effects ``edge``: the paragraph of the evidence document that holds the
    edge's evidence quote, as a usable span in force on ``on``. For a withdrawal this is the
    paragraph that corresponds to the change (STRUCTURAL #1) — the clause or row that withdraws the
    source — not the new document's first paragraph. ``None`` when it cannot be placed or held."""
    adoc_id = edge.evidence.doc_id
    try:
        adoc = snap.doc(adoc_id)
    except KeyError:
        return None
    quote = (edge.evidence.quote or "").strip()
    p = next((x for x in adoc.paragraphs if quote and quote in x.text), None)
    if p is None:
        return None
    q = _span(p.text, adoc)
    if q is None or " ".join(quote.split()) not in " ".join(q.split()):
        return None  # the span was cut before the withdrawing/repealing words — do not mis-cite (#3)
    if _para_in_force(graph, snap, adoc_id, q, on, _entity_of(snap, adoc_id)):
        return Citation(adoc_id, q)
    return None


def _temporal_sites(snap, graph, seed, chunks):
    """Clean before/after sites on AMENDS or WITHDRAWN_BY edges. Each is a reference string with a
    ``before`` and an ``after`` ``(doc_id, quote, date)``: the before quote is in force on the day
    before the change, the after quote on the change date, so a dated question has one answer each.
    Every quote corresponds to its side of the change — none falls back to a document's letterhead
    (STRUCTURAL #1).

    AMENDS sites come from ``graph.amendments()``: the before quote is the amended paragraph itself
    (in force before, superseded on/after — H9), taken as a usable span, and the after quote is the
    wording that substituted it in the amending document (``_new_rule_citation``); a site whose new
    wording is not held is dropped. WITHDRAWN_BY sites cite, before, a sampled substantive paragraph
    of the withdrawn document (``_anchored_in_force``) and, after, the clause of the withdrawing
    document that effects the withdrawal (``_evidence_citation``); a list-sourced edge, or one with
    neither side citable, is dropped.

    Amendment sites are ordered **first**; withdrawal sites follow, reordered so the first
    ``_WITHDRAWAL_CLAUSE_CAP`` with each identical "after" clause come before the rest and the
    overflow is **appended, not dropped** (Round-3 re-review #1). On the corpus almost every
    withdrawal shares the one mass-withdrawal clause; ordering amendments first already keeps them
    from being crowded out at a small ``--n``, and keeping the overflow lets the quota (and Task
    18's larger draw) fill."""
    docset = {d.doc_id for d in snap.docs}
    sampled: dict[str, list[str]] = defaultdict(list)
    for c in _stratified(chunks, seed):
        sampled[c.doc_id].extend(c.para_ids)
    amends, withdrawn = [], []
    for para_id, e, when, _ended in graph.amendments():
        if e.audience is not None:
            continue
        before_day, after_day = when - timedelta(days=1), when
        src_doc = graph.doc_of(para_id)
        _doc, bp, bq = _pick_paragraph(snap, src_doc, prefer=[para_id])
        if bp is None or not _para_in_force(graph, snap, src_doc, bq, before_day,
                                            _entity_of(snap, src_doc)):
            continue
        after = _new_rule_citation(snap, graph, para_id, e, after_day)
        if after is None:
            continue
        amends.append((f"{e.type} {e.edge_id} @ {para_id}",
                       (src_doc, bq, before_day), (after.doc_id, after.quote, after_day)))
    for e in snap.edges:
        if e.type != "WITHDRAWN_BY" or not qualifies(e) or e.audience is not None:
            continue
        when = edge_date(e)
        before_day, after_day = when - timedelta(days=1), when
        dst = graph.resolve(e.dst)
        after_doc = e.evidence.doc_id  # the withdrawing page, not successors() (it skips WITHDRAWN_BY)
        if dst not in docset or after_doc not in docset:
            continue  # a list-sourced withdrawal has no held before/after page to cite
        before = _anchored_in_force(snap, graph, dst, sampled.get(dst, ()), before_day)
        after = _evidence_citation(snap, graph, e, after_day)
        if before is None or after is None:
            continue
        withdrawn.append((f"WITHDRAWN_BY {e.edge_id}",
                          (dst, before.quote, before_day), (after.doc_id, after.quote, after_day)))
    rng = random.Random(seed)
    rng.shuffle(amends)
    rng.shuffle(withdrawn)
    # Reorder withdrawals so the first _WITHDRAWAL_CLAUSE_CAP sharing each identical "after" clause
    # lead (variety near the front), then append the overflow — nothing is dropped (re-review #1).
    per_clause: Counter = Counter()
    capped, overflow = [], []
    for site in withdrawn:
        after_quote = site[2][1]
        if per_clause[after_quote] < _WITHDRAWAL_CLAUSE_CAP:
            per_clause[after_quote] += 1
            capped.append(site)
        else:
            overflow.append(site)
    return amends + capped + overflow  # amendments first; no withdrawal site is dropped


def _temporal(chunks, n, *, backend, snap, graph, seed, runner, config, cache_dir, run_date):
    sites = _temporal_sites(snap, graph, seed, chunks)[:n]
    # The model sees BOTH the old and the new rule and the effective date, and writes a distinct
    # question and answer for each side (Critical 2). The two questions keep the pair's ids unique
    # without a mechanical "(as of ...)" suffix on a question the prompt asks to be dateless (Minor).
    items = [{"id": str(i), "type": "in_force_temporal",
              "old_rule": {"doc_id": b[0], "text": b[1]},
              "new_rule": {"doc_id": a[0], "text": a[1]},
              "changed_on": a[2].isoformat()}  # the effective date, on/after which the new rule holds
             for i, (_ref, b, a) in enumerate(sites)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for (ref, before, after), r in zip(sites, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip"):
            continue
        qb, qa = o.get("question_before"), o.get("question_after")
        if not (isinstance(qb, str) and qb.strip() and isinstance(qa, str) and qa.strip()):
            continue
        if qb.strip() == qa.strip():
            continue  # a pair needs two distinct questions, or its two sides collide on one id
        for (doc_id, quote, day), q, ans_key in (
                (before, str(qb), "answer_before"), (after, str(qa), "answer_after")):
            prov = _provenance("llm", f"{ref} ({ans_key.split('_')[1]})", _generator(backend, r))
            out.append(Candidate(
                cand_id=cand_id("temporal", q, day), id=make_id(q), question=q,
                type="in_force_temporal", as_of=day, entity=_entity_of(snap, doc_id),
                answer=o.get(ans_key), citations=[Citation(doc_id, quote)], provenance=prov))
    return out


def _unanswerable(chunks, n, *, as_of, backend, snap, graph, seed, runner, config, cache_dir,
                  run_date):
    sample = _stratified(chunks, seed, max(n, 5))
    # One shared context, trimmed and shown once by the render (Important 9), not repeated per item.
    context = [{"doc_id": c.doc_id, "text": c.text[:300]} for c in sample]
    digest = hashlib.sha1(llm.canonical_json(context).encode()).hexdigest()[:12]
    items = [{"id": str(i), "type": "unanswerable", "entity": "nbfc",
              "near": sample[i % len(sample)].doc_id if sample else None,
              "context_digest": digest}  # keeps the shared context in run_batch's cache key
             for i in range(n)]
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date,
                     render=_render_gen_context(context))
    day = as_of or _today()
    out: list[Candidate] = []
    for r in results:
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        prov = _provenance("llm", "in-lens topic not covered by the held pages",
                           _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id("unanswerable", q, day), id=make_id(q), question=q,
            type="unanswerable", as_of=day, entity=o.get("entity"),
            answer=o.get("answer") or "Not covered by the held RBI pages.",
            citations=[], provenance=prov))
    return out


def _passages(chunks, seed, snap, graph, day, *, table_only=False):
    """Substantive, usable, in-force ``(doc, paragraph, quote)`` triples from the sampled chunks,
    stratified by document, deduped. ``quote`` is a usable span of the paragraph (``_span``).
    ``table_only`` keeps only table rows (for ``table_lookup``); otherwise only numbered clauses
    whose quote itself reads as a rule (``_quote_is_rule``), so a single-fact passage is neither a
    bare table row nor a lead-in such as para 92's "…as per the following method." (Round-3 #7)."""
    seen = set()
    for c in _stratified(chunks, seed):
        try:
            doc = snap.doc(c.doc_id)
        except KeyError:
            continue
        for pid in c.para_ids:
            if (c.doc_id, pid) in seen:
                continue
            p = _para_by_id(doc, pid)
            if p is None or p.kind == "heading":
                continue
            if table_only:
                if p.kind != "table_row":
                    continue
                quote = _span(p.text, doc)
            else:
                if p.number is None or _is_boilerplate(p):
                    continue  # a short-title/commencement clause is not a fact to ask about
                quote = _rule_span(p.text, doc)  # a numbered clause that carries a rule (#7)
            if quote is None:
                continue
            if not _para_in_force(graph, snap, c.doc_id, quote, day, _entity_of(snap, c.doc_id)):
                continue
            seen.add((c.doc_id, pid))
            yield doc, p, quote


def _reference_pairs(snap, graph, day, n):
    """Up to ``n`` ``[Citation, Citation]`` pairs for ``multi_hop``: two **distinct** paragraphs
    joined by a verified REFERS_TO edge — one pointing at the other — each in force on ``day`` and
    quoted as a span. The two paragraphs may be in the same document: nothing requires a
    cross-*document* reference, and the corpus's usable cross-references are all intra-document
    (Round-3 #2, correcting the Round-2 "different documents" rule). A self-reference (``src ==
    dst``) is skipped, and pairs are spread across source documents (round-robin) rather than taken
    in edge-id order, so one document does not fill the quota. A pair is kept only when both sides
    resolve to held, in-force paragraphs."""
    docset = {d.doc_id for d in snap.docs}
    by_src: dict[str, list[list[Citation]]] = defaultdict(list)
    seen: set[tuple[str, str]] = set()
    for e in sorted(snap.edges, key=lambda x: x.edge_id):
        if e.type != "REFERS_TO" or not qualifies(e) or e.audience is not None:
            continue
        src, dst = graph.resolve(e.src), graph.resolve(e.dst)
        if src is None or dst is None or "/" not in src or "/" not in dst or src == dst:
            continue  # a self-reference is not a hop
        sdoc, ddoc = graph.doc_of(src), graph.doc_of(dst)
        if sdoc not in docset or ddoc not in docset:
            continue
        key = (src, dst)
        if key in seen or (dst, src) in seen:  # a mirrored pointer is the same hop
            continue
        sp, dp = _para_by_id(snap.doc(sdoc), src), _para_by_id(snap.doc(ddoc), dst)
        if sp is None or dp is None:
            continue
        sq, dq = _span(sp.text, snap.doc(sdoc)), _span(dp.text, snap.doc(ddoc))
        if sq is None or dq is None:
            continue
        if not (_citable_reference(sp, sq) and _citable_reference(dp, dq)):
            continue  # neither hop may be a bare heading or a colon lead-in (re-review #2)
        if not _para_in_force(graph, snap, sdoc, sq, day, _entity_of(snap, sdoc)):
            continue
        if not _para_in_force(graph, snap, ddoc, dq, day, _entity_of(snap, ddoc)):
            continue
        seen.add(key)
        by_src[sdoc].append([Citation(sdoc, sq), Citation(ddoc, dq)])
    pairs: list[list[Citation]] = []
    queues = [by_src[k] for k in sorted(by_src)]
    while queues and len(pairs) < n:
        progressed = False
        for q in queues:
            if len(pairs) >= n:
                break
            if q:
                pairs.append(q.pop(0))
                progressed = True
        if not progressed:
            break
    return pairs


def _generic(chunks, type, n, *, as_of, backend, snap, graph, seed, runner, config, cache_dir,
             run_date):
    day = as_of or _today()
    picks: list[list[Citation]] = []
    items: list[dict] = []
    if type == "multi_hop":
        for i, cites in enumerate(_reference_pairs(snap, graph, day, n)):
            items.append({"id": str(i), "type": type,
                          "passages": [{"doc_id": c.doc_id, "text": c.quote} for c in cites]})
            picks.append(cites)
    else:
        pool = _passages(chunks, seed, snap, graph, day, table_only=(type == "table_lookup"))
        for i, (doc, _p, quote) in enumerate(pool):
            if i >= n:
                break
            items.append({"id": str(i), "type": type,
                          "source": {"doc_id": doc.doc_id, "text": quote}})
            picks.append([Citation(doc.doc_id, quote)])
    results = _batch(items, backend, snap, graph, seed, runner, config, cache_dir, run_date)
    out: list[Candidate] = []
    for cites, r in zip(picks, results, strict=True):
        o = r.output
        if not isinstance(o, dict) or o.get("skip") or not o.get("question"):
            continue
        q = str(o["question"])
        refs = ", ".join(dict.fromkeys(c.doc_id for c in cites))
        prov = _provenance("llm", f"passage(s) {refs}", _generator(backend, r))
        out.append(Candidate(
            cand_id=cand_id(type, q, day), id=make_id(q), question=q, type=type, as_of=day,
            entity=_entity_of(snap, cites[0].doc_id), answer=o.get("answer"),
            citations=cites, provenance=prov))
    return out


# ------------------------------------------------------------------ pre-checks


def code_precheck(cand: Candidate, snap: Snapshot, graph: Graph) -> list[str]:
    """``validate``'s per-item rules minus the owner's ``checker``/``minutes`` checks and the
    ``split`` check, by reusing the shared ``gold._check_item(code=True)``."""
    docs = {d.doc_id: d for d in snap.docs}
    errors: list[str] = []
    gold._check_item(cand.to_gold_item(), docs, graph, errors, code=True)
    return errors


def _default_retriever(snap: Snapshot, graph: Graph, cache_dir: str | Path):
    """A retriever that runs the full-strength search and returns a draft's top-10 passages,
    closest first, each as ``{doc_id, para_ids, text}``. Built lazily (and once) only when an
    unanswerable candidate needs it; the index uses the real models, so tests inject a stub."""
    from inforce.index.build import build_index
    from inforce.pipeline.retrieve import FULL_CONFIG, Query, retrieve

    idx = build_index(snap, "breadcrumb", late_interaction=True,
                      cache_dir=Path(cache_dir).parent / "index")
    by_id = {c.chunk_id: c for c in idx.chunks}

    def retrieve_top(cand: Candidate) -> list[dict]:
        res = retrieve(Query(cand.question, cand.as_of or _today(), cand.entity),
                       FULL_CONFIG, idx, graph, {})
        top = [by_id[cid] for cid in res.ranked[:10] if cid in by_id]
        return [{"doc_id": c.doc_id, "para_ids": c.para_ids, "text": c.text} for c in top]

    return retrieve_top


def precheck(cands: list[Candidate], snap: Snapshot, graph: Graph,
             backends: tuple[str, str] = ("claude", "ollama"), *, runner: llm.Runner | None = None,
             config: dict | None = None, retriever=None, cache_dir: str | Path = LLM_CACHE_DIR,
             run_date: str | None = None) -> list[Candidate]:
    """Run the code pre-check and two model pre-checks over ``cands`` and return copies whose
    ``provenance.prechecks`` holds ``code``, ``model_a`` and ``model_b``. ``backends`` names the
    two checker backends; a checker that shares the generator's backend is flagged
    ``same_as_generator``. ``retriever`` supplies the top-10 passages for an unanswerable draft
    (see ``_default_retriever``); both models read them, and ``found`` names them."""
    cfg = config or llm.load_config()
    # Confirm both checker backends are configured before any model call, so an unset ollama
    # fails before (not after) running the first backend.
    for b in backends:
        llm._backend_settings(b, cfg)
    ids = Counter(c.id for c in cands if isinstance(c.id, str))
    questions = Counter(c.question for c in cands if isinstance(c.question, str))
    code = []
    for c in cands:
        errs = code_precheck(c, snap, graph)
        # validate's id/question uniqueness, across the candidate set (the owner must not promote
        # two drafts with one id or one question).
        if isinstance(c.id, str) and ids[c.id] > 1:
            errs.append(f"id {c.id} is not unique among candidates ({ids[c.id]})")
        if isinstance(c.question, str) and questions[c.question] > 1:
            errs.append(f"question is not unique among candidates ({questions[c.question]})")
        code.append({"ok": not errs, "reasons": errs})
    if retriever is None and any(c.type == "unanswerable" for c in cands):
        retriever = _default_retriever(snap, graph, cache_dir)
    passages = {i: retriever(c) for i, c in enumerate(cands) if c.type == "unanswerable"}
    verdicts = [
        _run_precheck(cands, passages, b, runner, cfg, Path(cache_dir), run_date) for b in backends
    ]
    out: list[Candidate] = []
    for i, c in enumerate(cands):
        checks = {"code": code[i], "model_a": verdicts[0][i], "model_b": verdicts[1][i]}
        if i in passages:
            checks["found"] = [{"doc_id": p["doc_id"], "para_ids": list(p["para_ids"])}
                               for p in passages[i]]
        out.append(dataclasses.replace(c, provenance={**(c.provenance or {}), "prechecks": checks}))
    return out


def _run_precheck(cands, passages, backend, runner, cfg, cache_dir, run_date):
    model_id = (cfg.get(backend) or {}).get("model")
    reg_items, reg_idx, ua_items, ua_idx = [], [], [], []
    for i, c in enumerate(cands):
        if i in passages:
            ua_items.append({"id": str(i), "question": c.question,
                             "chunks": [p["text"] for p in passages[i]]})
            ua_idx.append(i)
        else:
            reg_items.append({"id": str(i), "question": c.question, "answer": c.answer,
                              "citations": [cit.to_dict() for cit in (c.citations or [])]})
            reg_idx.append(i)

    verdicts: list[dict | None] = [None] * len(cands)

    def base(i: int) -> dict:
        gen = (cands[i].provenance or {}).get("generator") or {}
        return {"model": model_id, "same_as_generator": gen.get("backend") == backend}

    def run(items, idxs, keys, allowed):
        if not items:
            return
        results = llm.run_batch(PRE_TASK, PRE_VERSION, items, _render_pre, backend,
                                cache_dir=cache_dir, runner=runner, config=cfg, run_date=run_date)
        for i, r in zip(idxs, results, strict=True):
            v = base(i)
            if not isinstance(r.output, dict):
                v["error"] = r.error or "no answer"
            else:
                for k in keys:
                    v[k] = r.output.get(k)
                bad = [k for k, ok in allowed.items() if v.get(k) not in ok]
                if bad:
                    v["error"] = f"verdict out of vocabulary: {', '.join(sorted(bad))}"
            verdicts[i] = v

    run(reg_items, reg_idx, ("supports", "answer_correct", "issue"),
        {"supports": _SUPPORTS, "answer_correct": _CORRECT})
    run(ua_items, ua_idx, ("answerable_from_these",), {"answerable_from_these": _ANSWERABLE})
    return verdicts
