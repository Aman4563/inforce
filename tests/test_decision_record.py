"""The generated block of the browser-spike decision record (gate G1; inforce.decision_record).

S2 is the reranker gate; R30 its depth-30 option."""

import json
from pathlib import Path

from test_browser_config import make_results, setv

from inforce import decision_record as dr
from inforce.browser_config import decide, load


def test_update_rewrites_only_the_generated_block(tmp_path):
    p = tmp_path / "0001.md"
    p.write_text("# Title\n\nHand-written intro.\n", encoding="utf-8")
    dr.update(p, make_results())
    first = p.read_text(encoding="utf-8")
    assert first.startswith("# Title\n\nHand-written intro.\n")
    assert dr.GENERATED_START in first and dr.GENERATED_END in first
    p.write_text(first + "\nHand-written outro.\n", encoding="utf-8")
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, p50=3333)
    dr.update(p, r)
    second = p.read_text(encoding="utf-8")
    assert second.endswith("\nHand-written outro.\n")
    assert "Hand-written intro." in second
    assert "3,333 / 3,000" in second and second.count(dr.GENERATED_START) == 1
    assert dr.generated_block(second) == dr.render(r)


def test_render_marks_flagged_rows_and_states_the_cap():
    r = make_results()
    setv(r, "S2", "R30", "pairs_ms", "wasm", isolated=True, load1=5.3, load_flag=True)
    text = dr.render(r)
    assert "[n=30; 5.3 ⚑]" in text
    assert "cap 100 MB = 100,000,000 bytes" in text
    assert "**Provisional:**" in text


# --- The committed G1 artefacts agree with the committed measurements ---------------------------

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "docs/decisions/0001-browser-spike.json"
RECORD = ROOT / "docs/decisions/0001-browser-spike.md"
CONFIG = ROOT / "config/browser.json"


def test_committed_config_is_decide_of_committed_results():
    results = json.loads(RESULTS.read_text(encoding="utf-8"))
    cfg = decide(results)
    assert json.loads(CONFIG.read_text(encoding="utf-8")) == cfg.to_dict()
    assert load(CONFIG) == cfg


def test_committed_record_block_is_render_of_committed_results():
    results = json.loads(RESULTS.read_text(encoding="utf-8"))
    text = RECORD.read_text(encoding="utf-8")
    assert dr.generated_block(text) == dr.render(results, decide(results))
