import socket
from collections import Counter

import pytest

from genui.crawl import MAX_CRAWL_PAGES, CrawlFetchError, _fetch_html, crawl_unit, measure_crawl


SEED_URL = "https://school.example/unit"
SEED_HTML = """<html><head><title>Unit</title></head><body>
<nav><a href="/first">Open the lesson</a><a href="/second">Open the lesson</a></nav>
<main><a href="/shared">Guide</a></main>
</body></html>"""
PAGES = {
    "https://school.example/first": """<html><head><title>First destination</title></head><body>
<nav><a href="/second">Second</a><a href="/first">First</a></nav>
<a href="/shared">Shared guide</a><a href="/other">Open the lesson</a>
</body></html>""",
    "https://school.example/second": """<html><head><title>Second destination</title></head><body>
<nav><a href="/first">First</a><a href="/second">Second</a></nav>
<a href="/shared">Shared guide</a>
</body></html>""",
    "https://school.example/shared": "<html><title>Shared destination</title></html>",
    "https://school.example/other": "<html><title>Other destination</title></html>",
}


def _snapshot():
    def fetch(url):
        return PAGES[url]

    return crawl_unit(SEED_URL, SEED_HTML, fetcher=fetch)


def test_crawl_prioritizes_unique_direct_same_origin_html_pages_and_obeys_page_cap():
    html = """<a href="/one">One</a><a href="/one#top">Same page</a>
    <a href="https://elsewhere.example/two">External</a><a href="/file.pdf">PDF</a>
    <a href="/three">Three</a>"""
    fetched = []

    snapshot = crawl_unit(
        SEED_URL,
        html,
        max_pages=2,
        fetcher=lambda url: fetched.append(url) or "<title>Fetched</title>",
    )

    assert fetched == ["https://school.example/one"]
    assert snapshot.report()["pages"] == [SEED_URL, "https://school.example/one"]
    assert snapshot.report()["websites"] == ["https://school.example"]

    fetched.clear()
    crawl_unit(
        SEED_URL,
        html,
        fetcher=lambda url: fetched.append(url) or "<title>Fetched</title>",
    )
    assert fetched == ["https://school.example/one", "https://school.example/three"]


def test_failed_fetches_still_consume_the_request_budget():
    html = "".join(f'<a href="/page-{number}">Page {number}</a>' for number in range(10))
    fetched = []

    def fail(url):
        fetched.append(url)
        raise CrawlFetchError("unavailable.")

    snapshot = crawl_unit(SEED_URL, html, max_pages=3, fetcher=fail)

    assert len(fetched) == 2
    assert len(snapshot.warnings) == 2


def test_crawl_page_budget_cannot_be_raised_above_the_policy_cap():
    with pytest.raises(ValueError, match="max_pages"):
        crawl_unit(SEED_URL, SEED_HTML, max_pages=MAX_CRAWL_PAGES + 1)


def test_failed_fetches_are_reported_without_discarding_successful_pages():
    def fetch(url):
        if url.endswith("/first"):
            raise CrawlFetchError("host resolved to a non-public address.")
        return PAGES[url]

    snapshot = crawl_unit(SEED_URL, SEED_HTML, fetcher=fetch)

    assert len(snapshot.pages) == 3
    assert snapshot.report()["warnings"] == [
        {"url": "https://school.example/first", "reason": "host resolved to a non-public address."}
    ]


def test_fetch_rejects_non_public_resolved_addresses_before_connecting(monkeypatch):
    private = (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", ("127.0.0.1", 80))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args, **kwargs: [private])

    with pytest.raises(CrawlFetchError, match="non-public"):
        _fetch_html("http://school.example/private")


def test_fetch_reads_close_delimited_html(monkeypatch):
    from email.message import Message
    from types import SimpleNamespace

    class Connection:
        def __init__(self, *args):
            self.sock = SimpleNamespace(settimeout=lambda _: None)

        def request(self, *args, **kwargs):
            pass

        def getresponse(self):
            self.sock = None  # HTTPConnection detaches the socket for connection-close responses
            headers = Message()
            headers["Content-Type"] = "text/html"
            parts = iter([b"<title>Related</title>", b""])
            return SimpleNamespace(status=200, headers=headers, read1=lambda _: next(parts))

        def close(self):
            pass

    monkeypatch.setattr("genui.crawl._resolved_public_address", lambda *args: None)
    monkeypatch.setattr("genui.crawl._PinnedHTTPConnection", Connection)
    assert _fetch_html("http://school.example/") == "<title>Related</title>"


def test_only_supported_crawl_metrics_are_measured():
    findings = measure_crawl(_snapshot())
    metrics = {finding["metric_id"] for finding in findings}

    assert metrics == {"J6", "J7", "J8", "N4", "N9"}
    assert all(finding.get("crawl", {}).get("websites") == ["https://school.example"] for finding in findings)
    nav = next(f for f in findings if f["metric_id"] == "N4")
    assert nav["block_id"] == "nav-1"
    assert nav["report_only"] is False
    assert Counter(f["metric_id"] for f in findings)["J7"] == 2
    assert any(f["metric_id"] == "J8" and f["block_id"] == "a-3" for f in findings)


def test_j6_uses_the_sampled_destination_heading_and_applies_only_the_observed_label(monkeypatch):
    from genui import analyze_general, apply_general

    seed = '<h1>Unit</h1><a href="/geometry">Budget worksheet</a>'
    peer = '<title>Geometry</title><h1>Geometry practice</h1>'
    snapshot = crawl_unit(SEED_URL, seed, fetcher=lambda _: peer)
    monkeypatch.setenv("MODEL_MOCK", "1")
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: snapshot)
    result = analyze_general(seed, SEED_URL, crawl=True, judgement=False)
    rec = next(rec for rec in result["recommendations"] if rec.type == "J6")
    assert rec.original == "Budget worksheet"
    assert rec.suggestion == "Geometry practice"
    assert rec.evidence_pages == [SEED_URL, "https://school.example/geometry"]
    applied = apply_general(seed, [rec.model_copy(update={"status": "accepted"})])
    assert not any(f["metric_id"] == "J6" for f in measure_crawl(snapshot, seed_html=applied["adapted_html"]))


def test_j13_replaces_only_glossary_terms_seen_in_related_prose(monkeypatch):
    from genui import analyze_general, apply_general

    seed = '<h1>Unit</h1><a href="/practice">Practice</a><p>Open the web site to start.</p>'
    peer = '<h1>Practice</h1><p>The website has examples.</p>'
    snapshot = crawl_unit(SEED_URL, seed, fetcher=lambda _: peer)
    monkeypatch.setenv("MODEL_MOCK", "1")
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: snapshot)
    result = analyze_general(seed, SEED_URL, crawl=True, judgement=False)
    rec = next(rec for rec in result["recommendations"] if rec.type == "J13")
    assert rec.original == "web site" and rec.suggestion == "website"
    applied = apply_general(seed, [rec.model_copy(update={"status": "accepted"})])
    assert "Open the website to start." in applied["adapted_html"]
    assert not any(f["metric_id"] == "J13" for f in measure_crawl(snapshot, seed_html=applied["adapted_html"]))


def test_n5_moves_only_help_in_the_same_landmark_after_approval(monkeypatch):
    from bs4 import BeautifulSoup
    from genui import analyze_general, apply_general

    seed = '<h1>Unit</h1><nav><a href="/help">Help</a><a href="/math">Math</a><a href="/reading">Reading</a></nav>'
    peer = '<nav><a href="/next">Next</a><a href="/guide">Guide</a><a href="/help">Help</a></nav>'
    snapshot = crawl_unit(SEED_URL, seed, fetcher=lambda _: peer, max_pages=2)
    monkeypatch.setenv("MODEL_MOCK", "1")
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: snapshot)
    result = analyze_general(seed, SEED_URL, crawl=True, judgement=False)
    rec = next(rec for rec in result["recommendations"] if rec.type == "N5")
    assert rec.change["item_ids"] == ["a-2", "a-3", "a-1"]
    applied = apply_general(seed, [rec.model_copy(update={"status": "accepted"})])
    assert [a.get_text() for a in BeautifulSoup(applied["adapted_html"], "html.parser").nav.find_all("a")] == [
        "Math", "Reading", "Help",
    ]
    assert not any(f["metric_id"] == "N5" for f in measure_crawl(snapshot, seed_html=applied["adapted_html"]))


def test_n5_different_landmark_is_report_only():
    seed = '<nav><a href="/help">Help</a><a href="/math">Math</a></nav>'
    peer = '<footer><a href="/help">Help</a></footer>'
    snapshot = crawl_unit(SEED_URL, seed, fetcher=lambda _: peer, max_pages=2)
    row = next(f for f in measure_crawl(snapshot) if f["metric_id"] == "N5")
    assert row["report_only"] is True


def test_n9_reports_bounded_observed_paths_and_top_level_counts():
    seed = '<nav><a href="/lesson">Lesson</a></nav>'
    related = {
        "https://school.example/lesson": '<nav><div><a href="/quiz">Quiz</a></div></nav>',
        "https://school.example/quiz": '<main>Quiz questions</main>',
    }
    snapshot = crawl_unit(SEED_URL, seed, fetcher=related.__getitem__)
    depth = next(f for f in measure_crawl(snapshot) if f["metric_id"] == "N9")
    assert depth["report_only"] is True
    assert depth["measured"]["routes"][-1] == {
        "page": "https://school.example/quiz", "click_depth": 2, "top_level_items": None,
        "path": [SEED_URL, "https://school.example/lesson", "https://school.example/quiz"],
    }
    assert depth["measured"]["routes"][0]["top_level_items"] == 1
    assert depth["measured"]["routes"][1]["top_level_items"] is None


def test_prioritizes_original_content_links_in_a_saved_capture():
    html = """<nav><a href="#" data-orig-href="https://school.example/menu">Menu</a></nav>
    <main><a href="#panel" data-orig-href="https://school.example/unit">Tab</a>
    <a href="#" data-orig-href="https://school.example/lesson">Lesson</a></main>"""
    fetched = []
    crawl_unit(SEED_URL, html, max_pages=2, fetcher=lambda url: fetched.append(url) or "<body>Lesson</body>")
    assert fetched == ["https://school.example/lesson"]


def test_n4_report_only_for_navigation_with_nested_groups():
    html = """<nav><ul><li><a href="/first">First</a><ul><li><a href="/second">Second</a></li></ul></li>
    </ul></nav>"""
    snapshot = crawl_unit(SEED_URL, html, fetcher=lambda _: '<nav><a href="/second">Second</a><a href="/first">First</a></nav>')
    finding = next(f for f in measure_crawl(snapshot) if f["metric_id"] == "N4")
    assert finding["report_only"] is True


def test_model_navigation_reorder_applies_on_the_seed_with_crawl_evidence(monkeypatch):
    from bs4 import BeautifulSoup
    from genui import analyze_general, apply_general

    seed = """<h1>Unit</h1><nav data-cid="n"><ul>
    <li data-cid="first"><a href="#" data-orig-href="https://school.example/first">First</a></li>
    <li data-cid="second"><a href="#" data-orig-href="https://school.example/second">Second</a></li>
    </ul></nav>"""
    peer = '<nav><a href="/second">Second</a><a href="/first">First</a></nav>'
    snapshot = crawl_unit(SEED_URL, seed, fetcher=lambda _: peer)
    monkeypatch.setenv("MODEL_MOCK", "1")
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: snapshot)

    result = analyze_general(seed, SEED_URL, crawl=True, judgement=False)
    rec = next(rec for rec in result["recommendations"] if rec.type == "N4")
    assert rec.change == {
        "action": "reorder_navigation", "block_id": "nav-1", "item_ids": ["li-2", "li-1"],
        "expected_items": [
            ["First", "https://school.example/first"],
            ["Second", "https://school.example/second"],
        ],
    }
    assert rec.evidence_type == "crawl"
    assert rec.evidence_websites == ["https://school.example"]
    assert SEED_URL in rec.evidence_pages
    assert rec.preview_html.index("Second") < rec.preview_html.index("First")

    applied = apply_general(seed, [rec.model_copy(update={"status": "accepted"})])
    nav = BeautifulSoup(applied["adapted_html"], "html.parser").nav
    assert [(item["data-cid"], item.a["href"]) for item in nav.find_all("li")] == [("second", "#"), ("first", "#")]
    assert not any(f["metric_id"] == "N4" for f in measure_crawl(snapshot, seed_html=applied["adapted_html"]))

    accepted = rec.model_copy(update={"status": "accepted"})
    changed_sources = [
        seed.replace(">First<", ">New label<"),
        seed.replace('data-orig-href="https://school.example/first"', 'data-orig-href="/other"'),
        applied["adapted_html"],
    ]
    for changed in changed_sources:
        outcome = apply_general(changed, [accepted])
        assert outcome["skipped"] == [rec.id]
        assert "no longer match" in outcome["skipped_reasons"][rec.id]


def test_general_http_uses_distinct_render_and_crawl_urls(monkeypatch):
    from fastapi.testclient import TestClient
    from main import app

    rendered, crawled = [], []
    monkeypatch.setenv("MODEL_MOCK", "1")
    monkeypatch.setenv("ALLOWED_HOSTS", "school.example")
    monkeypatch.setattr("accessibility_metrics.rendered.rendered_checks",
                        lambda url: rendered.append(url) or {"findings": []})
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: crawled.append((url, html)) or _snapshot())
    local_url = "http://localhost:3000/snapshots/test/index.html"
    client = TestClient(app)
    body = {"html": SEED_HTML, "url": local_url, "render": True}
    assert client.post("/analyze_general", json=body).json()["crawl"]["enabled"] is False
    assert not crawled
    response = client.post("/analyze_general", json={**body, "crawl_url": SEED_URL})
    assert response.status_code == 200
    assert response.json()["crawl"]["enabled"] is True
    assert response.json()["crawl"]["navigation"]["entry_page"] == SEED_URL
    assert rendered == [local_url, local_url]
    assert crawled == [(SEED_URL, SEED_HTML)]


def test_crawl_only_http_returns_cross_page_results_without_running_layout_or_page_planner(monkeypatch):
    from fastapi.testclient import TestClient
    from main import app

    monkeypatch.setenv("MODEL_MOCK", "1")
    monkeypatch.setenv("ALLOWED_HOSTS", "school.example")
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: _snapshot())

    def unexpected(*args, **kwargs):
        pytest.fail("crawl-only requests must not render or generate normal layout suggestions")

    monkeypatch.setattr("accessibility_metrics.rendered.rendered_checks", unexpected)
    monkeypatch.setattr("genui.service.computed_recommendations", unexpected)
    monkeypatch.setattr("genui.service.advice_recommendations", unexpected)
    monkeypatch.setattr("genui.service.vision_advice", unexpected)
    response = TestClient(app).post("/analyze_general", json={
        "html": SEED_HTML, "crawl_url": SEED_URL, "crawl_only": True,
    })
    assert response.status_code == 200
    result = response.json()
    assert result["crawl"]["enabled"]
    assert result["recommendations"]
    assert all(rec["evidence_type"] == "crawl" and rec["evidence_pages"] for rec in result["recommendations"])


def test_http_crawl_only_trusts_embeds_from_saved_lesson_frames(monkeypatch, tmp_path):
    import json

    from fastapi.testclient import TestClient
    from main import app

    monkeypatch.setenv("ALLOWED_HOSTS", "tvolearn.com")
    monkeypatch.setenv("EMBED_HOSTS", "lessons.example")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MODEL_MOCK", "1")
    captured_url = "https://lessons.example/course/unit"
    snapshot_path = "/snapshots/example-a0b1c2/frames/f0.html"
    capture = tmp_path / "example-a0b1c2"
    (capture / "frames").mkdir(parents=True)
    (capture / "meta.json").write_text(json.dumps({
        "id": capture.name, "sourceUrl": "https://tvolearn.com/unit", "lessonFrame": "frames/f0.html",
    }), encoding="utf-8")
    (capture / "frames" / "f0.html").write_text(
        f'<html data-captured-from="{captured_url}"><body>Lesson</body></html>', encoding="utf-8",
    )
    crawled = []
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: crawled.append(url) or _snapshot())

    client = TestClient(app)
    body = {"html": SEED_HTML, "crawl_only": True}
    for url, path in [
        ("https://unrelated.example/unit", snapshot_path),
        ("https://tvolearn.com.evil.example/unit", snapshot_path),
        ("http://tvolearn.com/unit", None),
        (captured_url, None),
        (captured_url, "/snapshots/missing/frames/f0.html"),
        ("https://lessons.example/course/other", snapshot_path),
    ]:
        response = client.post("/analyze_general", json={**body, "crawl_url": url, "crawl_snapshot_path": path})
        assert response.status_code == 422
    assert not crawled

    response = client.post("/analyze_general", json={
        **body, "crawl_url": captured_url, "crawl_snapshot_path": snapshot_path,
    })
    assert response.status_code == 200
    assert crawled == [captured_url]


def test_crawl_recommendations_use_guardrails_and_remeasure_against_crawl_snapshot(monkeypatch):
    from genui import analyze_general, apply_general
    from genui.standin import standin_caller

    monkeypatch.setenv("MODEL_MOCK", "1")
    snapshot = _snapshot()
    monkeypatch.setattr("genui.service.crawl_unit", lambda url, html: snapshot)
    prompts = []

    def capture_prompt(messages, **kwargs):
        prompts.append(messages)
        return standin_caller(messages, **kwargs)

    monkeypatch.setattr("genui.planner.standin_caller", capture_prompt)

    result = analyze_general(SEED_HTML, SEED_URL, crawl=True, judgement=False)
    recommendations = [rec for rec in result["recommendations"] if rec.evidence_type == "crawl"]

    assert result["crawl"]["enabled"] is True
    assert result["crawl"]["websites"] == ["https://school.example"]
    assert {rec.type for rec in recommendations} == {"J7", "J8"}
    assert any(rec.advice and rec.evidence_type == "page" for rec in result["recommendations"])
    assert all(rec.evidence_type == "crawl" for rec in recommendations)
    assert all(rec.evidence_websites == ["https://school.example"] for rec in recommendations)
    assert all(rec.evidence_pages and "https://" not in rec.evidence for rec in recommendations)
    assert all(rec.change["action"] == "set_link_text" for rec in recommendations)
    assert '"crawl":' in prompts[0][1]["content"]
    assert "First destination" in prompts[0][1]["content"]

    accepted = [rec.model_copy(update={"status": "accepted"}) for rec in recommendations]
    adapted = apply_general(SEED_HTML, accepted)
    assert len(adapted["applied"]) == len(recommendations)
    assert adapted["skipped"] == []
    assert "First destination" in adapted["adapted_html"] or "Second destination" in adapted["adapted_html"]
    assert "Shared guide" in adapted["adapted_html"]


def test_crawl_is_opt_in_and_requires_an_absolute_seed_url():
    from genui import analyze_general

    with pytest.raises(ValueError, match="crawl=True requires"):
        analyze_general(SEED_HTML, crawl=True)
