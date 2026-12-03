"""One fixture with planted violations; every browserless metric must fire exactly where planted."""
from accessibility_metrics import THRESHOLDS, analyze_text, structure_checks

LONG_SENTENCE = (
    "In order to successfully complete the registration procedure, students are required to "
    "navigate to the enrollment section, locate the appropriate course offering, and subsequently "
    "confirm their selection before the deadline elapses or the window closes."
)

HTML = f"""
<html><body>
<nav><ul>
  <li><a href="/s1">Read the story of the three little pigs</a></li>
  <li><a href="/s2">Read the story of the three little pigs again</a></li>
  <li><a href="/a">Topics</a>
    <ul><li><a href="/b">Deep</a>
      <ul><li><a href="/c">Deeper</a></li></ul>
    </li></ul>
  </li>
</ul></nav>
<nav><a href="/other">Second nav</a></nav>
<section>
  <p>{LONG_SENTENCE} The form was submitted by the students. NASA built it.</p>
  <p>{"Short words fill this long paragraph. " * 12}</p>
</section>
<ul>{"".join(f"<li>Item {i}</li>" for i in range(9))}</ul>
<ul><li>First sentence here. Second sentence too.</li></ul>
<a href="/x">click here</a>
<button><img src="gear.png" alt=""></button>
<img src="photos/sunset.png" alt="sunset">
<p><img src="star.svg"></p>
<button>Submit</button>
<video autoplay src="v.mp4"></video>
<div class="carousel">{"".join(f"<div>slide {i}</div>" for i in range(7))}</div>
</body></html>
"""


def blocks_from(html):  # minimal stand-in for the backend's block extraction
    from bs4 import BeautifulSoup
    from collections import Counter
    soup, counts, out = BeautifulSoup(html, "html.parser"), Counter(), []
    for tag in soup.find_all(True):
        counts[tag.name] += 1
        if tag.name == "p" and tag.get_text(strip=True):
            out.append({"block_id": f"{tag.name}-{counts[tag.name]}", "text": tag.get_text(), "kind": "p"})
    return out


def test_text_metrics():
    found = {f["metric_id"]: f for f in analyze_text(blocks_from(HTML))["findings"]}
    assert found["T3"]["measured"]["word_count"] > 25        # long sentence
    assert found["T4"]["measured"]["conjunctions"] > 2       # chained conjunctions
    assert found["T6"]["measured"]["passive_sentences"] >= 1  # passive voice
    assert found["T1"]["measured"]["flesch_kincaid_grade"] > 6
    assert "S1" in found                                     # long paragraph
    assert "nasa" not in found.get("T7", {}).get("measured", {}).get("rare_words", [])  # proper noun excluded


def test_structure_checks():
    found = {f["metric_id"] for f in structure_checks(HTML, url="https://tvo.org/a/b/c/d")["findings"]}
    assert "J9" in found                                     # two menu labels that differ by one word
    banner = '<h1><img src="b.png" alt="Minds On"></h1><div class="reflection_icon"><img src="x9.png" alt="Think"></div>'
    assert [f["block_id"] for f in structure_checks(banner)["findings"] if f["metric_id"] == "L11"] == ["img-2"]
    titled = "<html><head><title>Grade 4 Mathematics</title></head><body><h1>Welcome back</h1></body></html>"
    assert "J4" in {f["metric_id"] for f in structure_checks(titled)["findings"]}
    assert {"S2", "S3", "S5", "T8", "J5", "J11", "J12", "J14", "N1", "N2", "N6", "N8", "L11", "M1", "M2"} <= found


def test_findings_carry_citations():
    for f in structure_checks(HTML)["findings"] + analyze_text(blocks_from(HTML))["findings"]:
        assert f["metric_id"] in THRESHOLDS
        assert f["threshold"] and f["source"] and f["tier"] in "CDEF"


def test_clean_page_is_quiet():
    clean = """<html><head><title>Our garden | School</title></head><body><h1>Our garden</h1>
      <nav><a href="/" aria-current="page">Home</a><a href="/about">About us</a><a href="/about-you">About you</a></nav>
      <input type="search" name="search">
      <section><h2>Our garden</h2><p>We grow beans. The beans grow fast. Kids water them each day.</p></section>
    </body></html>"""
    assert structure_checks(clean)["findings"] == []
    blocks = [{"block_id": "p-1", "text": "We grow beans. The beans grow fast.", "kind": "p"}]
    assert analyze_text(blocks)["findings"] == []


def test_layout_findings_pure():
    from accessibility_metrics.rendered import layout_findings
    m = {
        "blocks": [
            {"block_id": "p-1", "kind": "p", "font_size_px": 14.0, "line_height": 1.2,
             "line_length_chars": 95, "text_align": "justify"},
            {"block_id": "p-2", "kind": "p", "font_size_px": 18.0, "line_height": 1.6,
             "line_length_chars": 60, "text_align": "left", "paragraph_spacing": 1.6},
            {"block_id": "p-3", "kind": "p", "font_size_px": 18.0, "line_height": 1.6,
             "line_length_chars": 60, "text_align": "left", "paragraph_spacing": 0.7},  # only the gap is wrong
            {"block_id": "h2-1", "kind": "h2", "font_size_px": 14.0, "line_height": 1.1,
             "line_length_chars": 90, "text_align": "left"},  # headings: no prose checks
        ],
        "font_families": ["georgia", "verdana", "courier"],
        "text_colours": 4,
        "scroll_width_320": 480,
        "axe_violations": [
            {"id": "color-contrast", "impact": "serious", "selector": "p-1", "description": "low contrast"},
            {"id": "target-size", "impact": "moderate", "selector": "nav > a", "block_ids": ["a-3", "a-5"], "description": "small target"},
        ],
    }
    found = layout_findings(m)
    by_metric = {}
    for f in found:
        by_metric.setdefault(f["metric_id"], []).append(f)
    assert {f["block_id"] for f in by_metric["L1"]} == {"p-1"}      # p-2 in range, h2 skipped
    assert {f["block_id"] for f in by_metric["L2"]} == {"p-1", "p-3"}
    assert by_metric["L2"][1]["measured"]["paragraph_spacing"] == 0.7
    assert {f["block_id"] for f in by_metric["L3"]} == {"p-1"}
    assert by_metric["L6"][0]["measured"]["scroll_width_320"] == 480
    assert by_metric["L12"][0]["measured"]["font_families"] == ["georgia", "verdana", "courier"]
    assert by_metric["L12"][0]["measured"]["text_colours"] == 4
    assert [f["block_id"] for f in by_metric["L4"]] == ["a-3", "a-5"]  # one per element, not axe's selector
    assert by_metric["AXE"][0]["measured"]["rule_id"] == "color-contrast"
