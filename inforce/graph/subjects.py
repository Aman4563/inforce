"""Rules that RBI ended in a sentence on their subject alone, where a person has read that it means them.

Some Directions end "the existing directions ... relating to <subject>" and name none of them
(inforce.graph.clauses.repeal_clauses). Which those are is not for a pattern to say, and what a model
proposes changes no status until a person confirms it (inforce.graph.infer). ``READ`` has a line for each
rule for which both texts were read: the rule, the document that ends it, and a clue to find the clause
by, from its subject.

The link is as good as its clause. It is made only while the document has a repeal clause with the clue in
its subject (``ends``), it quotes that clause, and its day is that of the document. The verifier asks for
all of it again. ``inforce graph build`` reports the lines without their clause (``lost``).
"""

from __future__ import annotations

from dataclasses import dataclass

from inforce.graph.clauses import RepealClause, doc_clauses
from inforce.models import Doc

BY_SUBJECT = "subject"  # Evidence.matched_by: the quote names a subject, and a person read the rest


@dataclass(frozen=True)
class End:
    """``said_in`` has a repeal clause on a subject with the words ``clue``, and it means ``rule``."""

    rule: str
    said_in: str
    clue: str


READ = (
    # both are about how these firms deal with fraud, and bind the same firms
    End("rbi:nt:12704", "rbi:md:13590", "Fraud Risk Management"),
)


def clause_of(line: End, docs: dict[str, Doc]) -> RepealClause | None:
    """The clause of ``line`` in the document that has it, if that is held."""
    doc = docs.get(line.said_in)
    return next((c for c in doc_clauses(doc) if line.clue in c.subject), None) if doc is not None else None


def ends(docs: dict[str, Doc]) -> list[tuple[End, RepealClause]]:
    """Each line whose rule and document are held, with its clause."""
    return [(x, clause) for x in _held(docs) if (clause := clause_of(x, docs)) is not None]


def lost(docs: dict[str, Doc]) -> list[End]:
    """Each line whose rule and document are held, and whose clause is gone."""
    return [x for x in _held(docs) if clause_of(x, docs) is None]


def _held(docs: dict[str, Doc]) -> list[End]:
    return [x for x in READ if x.rule in docs and x.said_in in docs]
