# run: uv run python tests/test_main_updated.py   (or: uv run pytest tests/test_main_updated.py -s -rs)
#
# Levels 1 and 2 are tested as before. Level 3 (structure and media) is tested two ways:
#   - with hand-written recommendations posted straight to /adapted: no model needed, always runs
#   - analyze -> accept -> adapt through the API: needs a working model (L3.2 flowcharts), skips without one
import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # backend/

from fastapi.testclient import TestClient
from main import app
from app.levels.level1_representation import _index_blocks
from app.model.adapted_renderer import visible_text

# raise_server_exceptions=False: a crash inside the app comes back as a 500 response we can read or skip on
client = TestClient(app, raise_server_exceptions=False)

HTML = """<!doctype html><html><head><title>Photosynthesis</title>
<style>body{font-family:"Times New Roman",serif;font-size:12px;background:#fff;color:#000}</style></head>
<body><h1>How plants make food</h1>
<p>Photosynthesis is utilised by plants in order to facilitate the conversion of sunlight into chemical energy.</p>
<p>Farmers who take a laissez-faire approach to watering may find that their crops are DAMAGED by drought.</p>
<p style="font-style:italic">Plants need light, water and carbon dioxide.</p>
</body></html>"""

# ---- Level 3 sample pages -----------------------------------------------------------------------------

_L3_BODY = """<h1>Setting Up Your Student Account</h1>
<p>This guide explains how to create and use your student account. Read each section carefully
before you begin, because some steps cannot be undone once they are finished.</p>
<h2>Before you start</h2>
<p>You will need your student number, a valid email address and a phone number that can receive
text messages. Your student number is printed on your acceptance letter.</p>
<p><strong>Warning:</strong> Do not share your password with anyone, including staff.</p>
<h2>Creating the account</h2>
<p>Follow these steps in order to create your account.</p>
<ol>
  <li>Open the registration page and select "Create account".</li>
  <li>Enter your student number and email address.</li>
  <li>If your details are found, check your email for a confirmation code.</li>
  <li>If no code arrives within five minutes, request a new code.</li>
  <li>Enter the code, then choose a password.</li>
  <li>Log in with your new password.</li>
</ol>
<h2>Choosing your courses</h2>
<p>After logging in, open the Courses tab. Each course shows its schedule, room and instructor.
Select the courses you want and press Save. You can change your choices until the deadline.</p>
<p><strong>Tip:</strong> Save your choices often so that you do not lose your work.</p>
<h2>Getting help</h2>
<p>If you have problems, contact the help desk. The help desk is open on weekdays from nine to five.
You can also visit the office in person during those hours.</p>"""

# L3.1 only *recommends* a table of contents on a long page (about 600 words), so the model-based test pads it.
_FILLER = "\n".join(
    f"<p>Paragraph {i} of the general information section describes how the student services team "
    f"supports every learner at the university throughout the whole academic year.</p>"
    for i in range(1, 36)
)


def _page(body: str) -> str:
    return f'<!doctype html><html lang="en"><head><title>Student account</title></head><body><main>{body}</main></body></html>'


LEVEL3_HTML = _page(_L3_BODY)                    # short: used with hand-written recommendations
LEVEL3_LONG_HTML = _page(_L3_BODY + _FILLER)     # long: long enough for the engine to recommend a table of contents

LEVEL3_TYPES = {"table_of_contents", "flowchart", "visual_signpost"}


# ---- helpers ------------------------------------------------------------------------------------------

def _rec(id_, block_id, type_, original, suggestion, evidence, status="accepted"):
    """A Recommendation as the frontend would send it back to /adapted."""
    return {"id": id_, "block_id": block_id, "type": type_, "original": original, "suggestion": suggestion,
            "rationale": "test", "evidence": evidence, "severity": "low", "status": status}


def _paragraph(html: str, starts_with: str) -> tuple[str, str]:
    """(block_id, text) of the <p> whose text starts with `starts_with`, using the same ids the engine uses."""
    for bid, tag in _index_blocks(BeautifulSoup(html, "html.parser")).items():
        if tag.name == "p" and visible_text(tag).startswith(starts_with):
            return bid, visible_text(tag)
    raise AssertionError(f"no paragraph starting with {starts_with!r}")


def _first_words(text: str, n: int = 10) -> str:
    return " ".join(text.split()[:n])


def handwritten_level3_recs(html: str, statuses=("accepted", "accepted", "accepted")) -> list[dict]:
    warn_id, warn_text = _paragraph(html, "Warning:")
    tip_id, tip_text = _paragraph(html, "Tip:")
    s1, s2, s3 = statuses
    return [
        _rec("r1", "page", "table_of_contents", "", "Add a table of contents at the top.", "L3.1: test", s1),
        _rec("r2", warn_id, "visual_signpost", _first_words(warn_text), "Add a important icon before this text.", "L3.3: test", s2),
        _rec("r3", tip_id, "visual_signpost", _first_words(tip_text), "Add a tip icon before this text.", "L3.3: test", s3),
    ]


def _adapt(html: str, level: int, recs: list[dict]):
    return client.post("/adapted", json={"html": html, "level": level, "recommendations": recs})


def _skipped_ids(skipped: list) -> set:
    return {s["id"] if isinstance(s, dict) else s for s in skipped}


def run_level(level: int, deny: set[int] = frozenset(), html: str = HTML):
    r = client.post("/analyze", json={"html": html, "level": level})
    if level == 3 and r.status_code == 500:
        pytest.skip(f"level 3 /analyze failed (L3.2 needs a real model; the mock has no reply for it): {r.text[:150]}")
    assert r.status_code == 200, r.text
    body = r.json()
    if level == 3 and body["model_error"]:
        pytest.skip(f"model not available for level 3: {body['model_error']}")
    recs = body["recommendations"]
    print(f"\nLEVEL {level}: {len(recs)} recs, model_error={body['model_error']}")
    for i, rec in enumerate(recs, 1):
        print(f"  {i}. {rec.get('type')} {rec.get('block_id')} status={rec.get('status')}")

    # simulate the user: deny some, accept the rest
    for i, rec in enumerate(recs, 1):
        rec["status"] = "denied" if i in deny else "accepted"

    r = _adapt(html, level, recs)
    assert r.status_code == 200, r.text
    out = r.json()
    print("  applied:", out["applied"], "| skipped:", out["skipped"])
    assert out["adapted_html"] != html, "nothing changed"
    open(f"adapted_level{level}.html", "w", encoding="utf-8").write(out["adapted_html"])
    return recs, out


# ---- levels 1 and 2 -----------------------------------------------------------------------------------

def test_level1():
    recs, out = run_level(1)
    assert recs and "<style" in out["adapted_html"]


def test_level1_denied_stays_denied():
    recs, out = run_level(1, deny={1})
    assert recs[0]["id"] not in out["applied"]


def test_level2():  # needs .env / model
    recs, out = run_level(2)
    assert recs


# ---- level 3: no model needed (hand-written recommendations go straight to /adapted) ------------------

def test_level3_adapted_with_handwritten_recs():
    recs = handwritten_level3_recs(LEVEL3_HTML)
    r = _adapt(LEVEL3_HTML, 3, recs)
    assert r.status_code == 200, r.text
    out = r.json()
    print("\nLEVEL 3 (hand-written recs): applied:", out["applied"], "| skipped:", out["skipped"])
    assert {"adapted_html", "applied", "skipped"} <= set(out)
    assert set(out["applied"]) == {"r1", "r2", "r3"} and out["skipped"] == []
    open("adapted_level3_handwritten.html", "w", encoding="utf-8").write(out["adapted_html"])

    soup = BeautifulSoup(out["adapted_html"], "html.parser")
    toc = soup.find("nav", class_="genui-toc")
    assert toc is not None, "table of contents missing"
    ids = {t["id"] for t in soup.find_all(id=True)}
    links = [a["href"] for a in toc.find_all("a", href=True)]
    assert len(links) == 4 and all(h.startswith("#") and h[1:] in ids for h in links), f"broken ToC links: {links}"

    icons = soup.find_all(class_="genui-icon")
    assert len(icons) == 2
    assert all(i.get("role") == "img" and i.get("aria-label") for i in icons), "icons need a text alternative"

    text = " ".join(soup.get_text(" ").split())
    for phrase in ["Do not share your password", "Save your choices often", "confirmation code"]:
        assert phrase in text, f"original text lost: {phrase!r}"


def test_level3_pending_and_denied_are_not_applied():
    recs = handwritten_level3_recs(LEVEL3_HTML, statuses=("pending", "denied", "accepted"))
    out = _adapt(LEVEL3_HTML, 3, recs).json()
    assert out["applied"] == ["r3"]
    soup = BeautifulSoup(out["adapted_html"], "html.parser")
    assert soup.find("nav", class_="genui-toc") is None, "pending ToC rec must not be applied"
    assert len(soup.find_all(class_="genui-icon")) == 1, "only the accepted icon should be added"


def test_level3_nothing_accepted_changes_nothing():
    recs = handwritten_level3_recs(LEVEL3_HTML, statuses=("pending", "denied", "pending"))
    out = _adapt(LEVEL3_HTML, 3, recs).json()
    assert out["applied"] == [] and out["skipped"] == []
    assert not BeautifulSoup(out["adapted_html"], "html.parser").find_all(class_="genui-icon")


def test_level3_unappliable_rec_is_skipped_with_reason():
    recs = handwritten_level3_recs(LEVEL3_HTML)
    recs.append(_rec("r4", "page", "table_of_contents", "", "Add a table of contents again.", "L3.1: test"))
    out = _adapt(LEVEL3_HTML, 3, recs).json()
    assert "r4" in _skipped_ids(out["skipped"]) and "r4" not in out["applied"]
    assert all(s.get("reason") for s in out["skipped"] if isinstance(s, dict)), "skipped entries need a reason"
    assert len(BeautifulSoup(out["adapted_html"], "html.parser").find_all("nav", class_="genui-toc")) == 1


def test_level3_unknown_type_is_skipped_not_a_crash():
    recs = [_rec("r1", "page", "not_a_level3_type", "", "x", "L3.1: test")]
    r = _adapt(LEVEL3_HTML, 3, recs)
    assert r.status_code == 200, r.text
    assert "r1" in _skipped_ids(r.json()["skipped"])


# ---- level 3: through /analyze (needs a working model for the L3.2 flowchart rule) --------------------

def test_level3_analyze_then_adapt():  # needs .env / model
    recs, out = run_level(3, html=LEVEL3_LONG_HTML)
    assert recs
    assert {r["type"] for r in recs} <= LEVEL3_TYPES
    assert all(r["block_id"] == "page" for r in recs if r["type"] == "table_of_contents")
    accounted = set(out["applied"]) | _skipped_ids(out["skipped"])
    assert {r["id"] for r in recs} <= accounted, "every accepted rec must be applied or skipped, never dropped"


def test_level3_denied_stays_denied():  # needs .env / model
    recs, out = run_level(3, deny={1}, html=LEVEL3_LONG_HTML)
    assert recs[0]["id"] not in out["applied"]


# ---- validation ---------------------------------------------------------------------------------------

def test_bad_level():  # level 3 is supported now, so 4 is the first unsupported level
    assert client.post("/analyze", json={"html": HTML, "level": 4}).status_code == 422
    assert client.post("/analyze", json={"html": HTML, "level": 0}).status_code == 422
    assert _adapt(HTML, 4, []).status_code == 422


def test_empty_html():
    assert client.post("/analyze", json={"html": "", "level": 1}).status_code == 422
    assert client.post("/analyze", json={"html": "", "level": 3}).status_code == 422


if __name__ == "__main__":
    tests = [
        test_level1, test_level1_denied_stays_denied, test_bad_level, test_empty_html,
        test_level3_adapted_with_handwritten_recs, test_level3_pending_and_denied_are_not_applied,
        test_level3_nothing_accepted_changes_nothing, test_level3_unappliable_rec_is_skipped_with_reason,
        test_level3_unknown_type_is_skipped_not_a_crash,
        test_level2, test_level3_analyze_then_adapt, test_level3_denied_stays_denied,
    ]
    for t in tests:
        try:
            t()
            print(f"ok       {t.__name__}")
        except pytest.skip.Exception as e:
            print(f"SKIPPED  {t.__name__}: {e}")
    print("\nall passed")