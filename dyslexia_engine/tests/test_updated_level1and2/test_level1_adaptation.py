"""
test_level1_adaptation.py

Runs a sample HTML page through Level 1 using ONLY the orchestrator
(app.adaptation_engine.analyze / apply), then compares before and after.

Run from the dyslexia_engine folder (the one that contains app/):

    uv run pytest tests/test_updated_level1and2/test_level1_adaptation.py -v -s
    uv run python tests/test_updated_level1and2/test_level1_adaptation.py   # files only

Output goes to a level1_output/ folder next to this file:
    before.html            the sample page as given
    after.html             the page after ALL recommendations are accepted
    after_color_only.html  the page after accepting only the colour recommendation
    recommendations.json   what analyze() returned
"""
import json
from pathlib import Path

import pytest

from app import adaptation_engine as engine
from app.guidelines import level1_representation as l1   # adjust if your path differs

OUT_DIR = Path(__file__).parent / "level1_output"

SECTIONS = ("typography", "spacing", "color", "layout", "emphasis")

# --------------------------------------------------------------------------
# Sample page with the problems we have been fixing
# --------------------------------------------------------------------------
SAMPLE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Grade 4 Language - Creativity and Innovation</title>
<style>
  body { font-family: "Times New Roman", serif; font-size: 12px; background: #ffffff; color: #000000; }
  .title { height: 40px; overflow: hidden; font-size: 14px; }
  .tabs { display: flex; gap: 8px; }
  .tab { background: #ffffff; padding: 6px 12px; position: relative; }
  .tab.active { background: #ffffff !important; box-shadow: 0 1px 3px rgba(0,0,0,.3); }
  .tab.active::before { content: ""; position: absolute; inset: 0; background: #f4f4f4; z-index: -1; }
  .columns { column-count: 2; }
  em { font-style: italic; }
  .u { text-decoration: underline; }
  .card { background: linear-gradient(#ffffff, #eeeeee); padding: 12px; }
</style>
</head>
<body>
  <h1 class="title">How Do We Express Ourselves?</h1>
  <div class="tabs">
    <button class="tab">Minds On</button>
    <button class="tab active">Action</button>
    <button class="tab">Consolidation</button>
  </div>
  <div class="card">
    <h2>Creativity</h2>
    <p>Creativity is the ability to use your imagination to come up with new and original ideas.</p>
    <p>For example, drawing a picture, writing a story, or coming up with a new game are all
       <em>examples</em> of <span class="u">creativity</span>. This sentence is intentionally long so that we can check the line length limit that the engine applies to paragraphs of text.</p>
  </div>
  <div class="columns">
    <p>Column one text.</p>
    <p>Column two text.</p>
  </div>
</body>
</html>
"""


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------
def _to_dict(obj) -> dict:
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    return dict(vars(obj))


def _accept(recs):
    """Copies of the recommendations with status='accepted' (what the UI does on click).
    apply() only applies accepted recommendations, so pending ones change nothing."""
    out = []
    for r in recs:
        if hasattr(r, "model_copy"):
            out.append(r.model_copy(update={"status": "accepted"}))
        else:
            r.status = "accepted"
            out.append(r)
    return out


def _html_of(result) -> str:
    """The adapted HTML from whatever apply() returned."""
    data = _to_dict(result)
    for name in ("html", "adapted_html", "content", "output_html"):
        if isinstance(data.get(name), str):
            return data[name]
    raise AssertionError(f"No HTML field on the apply() result. Fields: {list(data)}")


def _all_text_of(result) -> str:
    """HTML plus any other text field (e.g. a separate css field), for marker checks."""
    data = _to_dict(result)
    return "\n".join(v for v in data.values() if isinstance(v, str))


def _jsonable(obj):
    return _to_dict(obj) if not isinstance(obj, str) else obj


def _write(name: str, text: str) -> Path:
    OUT_DIR.mkdir(exist_ok=True)
    path = OUT_DIR / name
    path.write_text(text, encoding="utf-8")
    return path


def _mentions(rec, guideline_id: str) -> bool:
    return guideline_id in json.dumps(_jsonable(rec), default=str)


def _apply_all(analysis):
    return engine.apply(1, html=SAMPLE_HTML, accepted=_accept(analysis.recommendations))


@pytest.fixture(scope="module")
def analysis():
    return engine.analyze(1, html=SAMPLE_HTML)


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------
def test_analyze_returns_recommendations(analysis):
    assert analysis.level == 1
    assert len(analysis.recommendations) > 0
    _write("before.html", SAMPLE_HTML)
    _write(
        "recommendations.json",
        json.dumps([_jsonable(r) for r in analysis.recommendations], indent=2, default=str),
    )


def test_pending_recommendations_change_nothing(analysis):
    """Documents the behaviour that caused the first failures: pending != applied."""
    assert all(getattr(r, "status", None) == "pending" for r in analysis.recommendations)
    result = engine.apply(1, html=SAMPLE_HTML, accepted=analysis.recommendations)
    text = _all_text_of(result)
    for marker in SECTIONS:
        assert f"/* {marker}" not in text


def test_apply_all_changes_the_page(analysis):
    result = _apply_all(analysis)
    _write("after.html", _html_of(result))
    text = _all_text_of(result)

    for marker in SECTIONS:
        assert f"/* {marker}" in text, f"missing CSS section: {marker}"

    assert l1.BG_COLOR in text
    assert l1.TEXT_COLOR in text
    assert l1.FONT_STACK in text


def test_original_content_is_preserved(analysis):
    after = _html_of(_apply_all(analysis))
    for text in ("How Do We Express Ourselves?", "Minds On", "Action", "Consolidation", "Creativity"):
        assert text in after, f"text lost during adaptation: {text!r}"


def test_color_fix_covers_pseudo_elements_and_gradients(analysis):
    text = _all_text_of(_apply_all(analysis))
    assert "::before" in text and "::after" in text
    assert "background-image: none" in text


def test_overlap_safeguard_present(analysis):
    text = _all_text_of(_apply_all(analysis))
    assert "max-height: none" in text
    assert "overflow: visible" in text


def test_apply_only_accepted_color(analysis):
    color_recs = [r for r in analysis.recommendations if _mentions(r, "L1.2.1")]
    assert color_recs, "no colour recommendation found (check the Recommendation schema)"

    result = engine.apply(1, html=SAMPLE_HTML, accepted=_accept(color_recs))
    _write("after_color_only.html", _html_of(result))
    text = _all_text_of(result)

    assert "/* color" in text
    assert "/* spacing" not in text
    assert "/* typography" not in text


def test_apply_nothing_leaves_css_untouched():
    result = engine.apply(1, html=SAMPLE_HTML, accepted=[])
    text = _all_text_of(result)
    for marker in SECTIONS:
        assert f"/* {marker}" not in text


def test_level1_requires_html():
    with pytest.raises(ValueError):
        engine.analyze(1)


def test_unsupported_level_rejected():
    with pytest.raises(ValueError):
        engine.analyze(99, html=SAMPLE_HTML)


# --------------------------------------------------------------------------
# Script mode: just produce the files
# --------------------------------------------------------------------------
if __name__ == "__main__":
    res = engine.analyze(1, html=SAMPLE_HTML)
    _write("before.html", SAMPLE_HTML)
    _write("recommendations.json",
           json.dumps([_jsonable(r) for r in res.recommendations], indent=2, default=str))
    out = engine.apply(1, html=SAMPLE_HTML, accepted=_accept(res.recommendations))
    _write("after.html", _html_of(out))
    print(f"{len(res.recommendations)} recommendations. Files written to {OUT_DIR.resolve()}")
    print("Result fields:", list(_to_dict(out)))