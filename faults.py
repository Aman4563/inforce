"""Plant one fault at a time in the measurement and say which tests notice it. For a throwaway branch.

usage: python faults.py <part> <parts>
"""

import re
import subprocess
import sys
from pathlib import Path

FAULTS = [
    ("counts a rule whose words still applied elsewhere", "inforce/measure/count.py",
     "zip(gone, words, said, strict=True) if g and w is None]", "zip(gone, words, said, strict=True) if g]"),
    ("counts a claim that says the rule no longer applied", "inforce/measure/count.py",
     "said = [says_so(c.text, item.as_of) for c in got.claims]", "said = [False for c in got.claims]"),
    ("takes an unknown status for one that did not apply", "inforce/measure/count.py",
     'return "unknown" if "status_unknown" in found else "did_not_apply"', 'return "did_not_apply"'),
    ("lets each question stand alone in the exact test", "inforce/measure/compare.py",
     "groups = [it.group or it.id for it in chosen]", "groups = [it.id for it in chosen]"),
    ("calls a difference by the interval alone", "inforce/measure/compare.py",
     'if p < P_BELOW and diff["lo"] > 0:', 'if diff["lo"] > 0:'),
    ("tears the two values of a question apart", "inforce/measure/compare.py",
     "pairs = zip(a, b, strict=True)", "pairs = zip(a, b[::-1], strict=True)"),
    ("lets a silent side win", "inforce/measure/compare.py",
     '"verdict": "refused_everything" if silent else _verdict(diff, p),', '"verdict": _verdict(diff, p),'),
    ("asks for one needed paragraph instead of all", "inforce/measure/search.py",
     "return int(all(any(relevant(c, [s]) for c in found[:k]) for s in spans))",
     "return int(any(any(relevant(c, [s]) for c in found[:k]) for s in spans))"),
    ("shows the plain system the status of a passage", "inforce/measure/plain.py",
     'return {"id": c.chunk_id, "title": doc.title, "issued": doc.issued.isoformat(), "text": c.text}',
     'return {"id": c.chunk_id, "title": doc.title, "issued": doc.issued.isoformat(), "text": c.text,\n'
     '            "status": graph.status_on(c.doc_id, doc.issued).status}'),
    ("takes a public question that the owner did not accept", "inforce/measure/questions.py",
     "for i, r in asked.items() if held.get(i) != r])", "for i, r in asked.items() if False])"),
    ("takes an answer that was changed after it was accepted", "inforce/measure/questions.py",
     "*(e for errors in public.unsound(own, snap, graph).values() for e in errors)])", "])"),
    ("takes any backend", "inforce/measure/model.py", "    if s.backend not in llm.LOCAL:", "    if False:"),
    ("takes records of another state", "inforce/measure/run.py", "if key != self.key:", "if False:"),
    ("takes changes that are in no commit", "inforce/measure/run.py",
     'if git("status", "--porcelain"):', 'if git("status", "--porcelain") is None:'),
    ("lets any words into a result", "inforce/measure/run.py",
     "if value not in _WORDS and not form.fullmatch(value):", "if False:"),
    ("lets the model and the program take what they want", "inforce/measure/model.py",
     "if self.memory + (own := own_bytes()) > BYTES_MAX:", "if (own := own_bytes()) < 0:"),
    ("goes on when the machine is short of memory", "inforce/measure/model.py",
     "if short and self._short:", "if False:"),
    ("asks the questions of both parts", "inforce/measure/run.py",
     "items = [it for it in m.items if it.split == part]", "items = list(m.items)"),
]


def main() -> int:
    part, parts = map(int, sys.argv[1:3])
    missed = 0
    for n, (what, path, old, new) in enumerate(FAULTS):
        if n % parts != part:
            continue
        file = Path(path)
        text = file.read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{what}: {text.count(old)} places in {path}"
        file.write_text(text.replace(old, new), encoding="utf-8")
        try:
            got = subprocess.run(["uv", "run", "pytest", "-q", "-p", "no:cacheprovider", "tests/measure"],
                                 capture_output=True, text=True, check=False, timeout=1200)
        finally:
            file.write_text(text, encoding="utf-8")
        failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", got.stdout, re.MULTILINE)
        names = sorted({re.sub(r"\[.*", "", f.split("/")[-1]) for f in failed})
        missed += not failed
        print(f"## {n + 1}. {what}: {len(failed)} fail", *names[:6], sep="\n   ", flush=True)
    return min(missed, 1)


if __name__ == "__main__":
    raise SystemExit(main())
