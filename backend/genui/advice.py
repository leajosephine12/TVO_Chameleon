"""Advice cards: findings that code measured but no change to this page can fix (a missing breadcrumb, a second menu).

Only what cannot be fixed here is advice: it needs navigation that does not exist, a new layout, or fewer slides.
Anything the model can fix with a typed change has a row in policy.py instead and never shows up here.

Nothing on the page changes for these. The card tells the reviewer what was found and what the page's author
should do, so the measurement is not lost. Every word comes from this table and the finding; no model is involved.
"""
from accessibility_metrics.thresholds import THRESHOLDS
from bs4 import BeautifulSoup

from app.levels.level1_representation import _index_blocks #will be fixed

from .context import is_actionable
from .schemas import A11yRecommendation

MAX_PER_METRIC = 3  # ponytail: a flat cap; group repeats into one card if reviewers find three alike noisy

# metric -> (card title, category, what the page's author should do)
ADVICE: dict[str, tuple[str, str, str]] = {
    "N1": ("Menu does not show where you are", "cognitive", "Mark the current page in the menu, visibly and with aria-current."),
    "N2": ("No breadcrumb", "cognitive", "Add a breadcrumb trail to pages this deep in the site."),
    "N3": ("Too few ways to find pages", "wcag", "Offer at least two of: a menu, a search box, a site map, a table of contents."),
    "N6": ("More than one main menu", "cognitive", "Keep one main navigation menu."),
    "N7": ("No Home or Back link", "cognitive", "Add a visible Home or Back link to the page."),
    "N8": ("Menu is nested too deep", "cognitive", f"Keep menus to at most {THRESHOLDS['N8']['max_depth']} levels."),
    "L6": ("Page scrolls sideways on a small screen", "wcag", "Make the layout fit a 320 pixel wide screen without sideways scrolling."),
    "M2": ("Carousel is long or moves by itself", "wcag", f"Use at most {THRESHOLDS['M2']['max_frames']} slides and do not advance them automatically."),
}


def advice_recommendations(html: str, findings: list[dict]) -> list[A11yRecommendation]:
    """One read-only card per finding that has advice and no typed fix, at most MAX_PER_METRIC per metric."""
    index = _index_blocks(BeautifulSoup(html, "html.parser"))
    recs, seen = [], {}
    for f in findings:
        metric = f["metric_id"]
        if metric not in ADVICE or is_actionable(f, index) or seen.get(metric, 0) >= MAX_PER_METRIC:
            continue
        seen[metric] = seen.get(metric, 0) + 1
        title, category, what_to_do = ADVICE[metric]
        recs.append(A11yRecommendation(
            id=f"a{len(recs) + 1}", block_id=f["block_id"], type=metric, original=f["detail"], suggestion=what_to_do,
            rationale=f["detail"], evidence=f"{metric}: {f['detail']} Limit: {f['threshold']}. Source: {f['source']}.",
            severity="low", status="pending", title=title, category=category, advice=True,
        ))
    return recs
