"""Search words: what somebody may type who looks for a rule by its subject.

The page finds a rule by its number, its date and the words of its title. RBI's headings, which name the
subjects, stay out of the published files (docs/decisions/0005-web-files.md). So ``config/search_words.json``
has words of our own, for each rule held here that is in force or was issued since 2025 (``wanted``):

    {"rbi:md:12957": ["gold loan", "project finance", …], …}

A language model wrote them, from the whole text of a short rule and from the headings and some paragraphs of a
long one, and nobody has confirmed them yet. They say what a rule is about and not what it says, and no status
follows from them.

``check_search_words`` lets through 5 to 15 entries for a rule, each of at most 4 words that stand together
in one paragraph of the rule, or in its title, in some ``form``. That no 8 words in a row are those of a
page, read on from entry to entry, is checked with all else that is published (``bundle_check.check_words``).
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from inforce.index.bundle_check import BundleError, words

if TYPE_CHECKING:
    from inforce.graph.status import Graph
    from inforce.models import Doc

SEARCH_WORDS = Path(__file__).resolve().parents[2] / "config" / "search_words.json"
LEAST, MOST = 5, 15  # entries for a rule
LONGEST = 4  # words in an entry
SINCE = 2025  # rules of this year and later have search words also when they no longer hold
SMALL = frozenset(["a", "against", "an", "and", "at", "by", "for", "from", "in", "of", "on", "or", "the", "to", "with"])
# web/src/shared/find.ts has the same small words, and the same endings. The y of "security" stays, as "securitisation"
# is another word
_ITIES = re.compile(r"ities$")
_ENDING = re.compile(r"^(.{4,}?)(?:i[sz]ations?|ations?|ments?|i[sz]ing|i[sz]e[ds]?|ings?|ies|ers?|ors?|ed|es|al|e|(?<!it)y)$")
_PLURAL = re.compile(r"^(.{2,}[^s])s$")


def form(word: str) -> str:
    """What the forms of a word have in common: "lend" for lending and lenders."""
    while True:
        shorter = _PLURAL.sub(r"\1", _ENDING.sub(r"\1", _ITIES.sub("ity", word)))
        if shorter == word:
            return word
        word = shorter


def read_search_words(path: str | Path = SEARCH_WORDS) -> dict[str, Any]:
    def once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        for name in {k for k, _ in pairs}:
            if sum(k == name for k, _ in pairs) > 1:
                raise BundleError(f"{path}: {name} is there twice")
        return dict(pairs)

    try:
        given = json.loads(Path(path).read_text(encoding="utf-8"), object_pairs_hook=once)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise BundleError(f"{path} cannot be read: {type(exc).__name__}") from None
    if not isinstance(given, dict):
        raise BundleError(f"{path} must be an object, with a list for each rule")
    return given


def _faults(entries: Any, doc: Doc) -> list[str]:
    if not (isinstance(entries, Sequence) and not isinstance(entries, str) and all(isinstance(e, str) for e in entries)):
        return ["its search words must be a list of texts"]
    out = [] if LEAST <= len(entries) <= MOST else [f"{len(entries)} entries, not {LEAST} to {MOST}"]
    places = [{form(w) for w in words(text)} for text in (doc.title, *(p.text for p in doc.paragraphs))]
    seen: set[frozenset[str]] = set()
    for e in entries:
        own = words(e)
        said = frozenset(form(w) for w in own if w not in SMALL)
        if not said:
            out.append(f"{e!r} says nothing")
        elif e != " ".join(e.casefold().split()):
            out.append(f"{e!r} is not in small letters, with single spaces")
        elif len(own) > LONGEST:
            out.append(f"{e!r} has more than {LONGEST} words")
        elif said in seen:
            out.append(f"{e!r} is there twice")
        elif not any(said <= p for p in places):
            out.append(f"no paragraph has {e!r}")
        seen.add(said)
    return out


def check_search_words(given: Mapping[str, Any], docs: Mapping[str, Doc]) -> None:
    """Raise BundleError, with every fault, if an entry breaks a rule or its document is not held."""
    faults = [f"{i}: {f}" for i, entries in given.items()
              for f in (_faults(entries, docs[i]) if i in docs else ["not held here"])]
    if faults:
        raise BundleError(f"{len(faults)} faults in the search words:\n" + "\n".join(faults))


def wanted(graph: Graph, on: date) -> list[str]:
    """The held rules that shall have search words: in force on ``on``, or issued since ``SINCE``."""
    return sorted(i for i, d in graph.docs.items()
                  if d.issued.year >= SINCE or graph.status_on(i, on).status == "in_force")
