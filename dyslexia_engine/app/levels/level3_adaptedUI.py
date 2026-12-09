"""
dyslexia_engine/app/levels/level3_adaptedUI.py

Level 3: structure and media support. Adds new elements around the content; it never rewrites a sentence.

  analyze_level3(html, enabled_rules=None, max_recommendations=None) -> AnalyzeResult
  apply_level3(html, accepted)                                       -> Level3ApplyResult

Rules (guidelines/level3_adaptedUI.py is the single source of truth):
  L3.1 Table of contents   deterministic  code only: links built from the headings already on the page
  L3.2 Flowcharts          generate       the model only writes short step labels; code draws the SVG
  L3.3 Visual signposts    deterministic  code only: an icon with a text alternative before notes, tips, ...

Block ids are the same "<tag>-<n>" ids as Level 1 (_index_blocks). Page-wide changes use block_id "page".
Recommendation types: "table_of_contents", "flowchart", "visual_signpost".
"""
import re
from functools import partial

from bs4 import BeautifulSoup, NavigableString, Tag
from pydantic import BaseModel

from ..guidelines.level3_adaptedUI import GENERATE, LEVEL3_GUIDELINES
from ..model.client import call_model
from ..model.config import ModelConfig
from ..model.guards import (
    MAX_ITEMS,
    MAX_LABEL_CHARS,
    check_known_blocks,
    check_original_is_quoted,
    check_rationale_numbers,
    check_status_pending,
    numbers_in,
)
from ..model.adapted_renderer import visible_text
from ..model.per_level_prompts.level3_adaptedUI import build_level3_instructions
from ..model.prompts import build_messages
from ..model.runner import DEFAULT_MAX_RECOMMENDATIONS, cap_by_severity, renumber, run_recommendation_task
from ..model.schemas import Level3ApplyResult, RecommendationList, SkippedRec
from ..schemas import AnalyzeResult, Recommendation
from .level1_representation import _index_blocks
from .level2_plain_text import _find_original

TASK = "level3_flowchart_recs"

TOC_RULE, FLOWCHART_RULE, SIGNPOST_RULE = "L3.1", "L3.2", "L3.3"
TYPE_TOC, TYPE_FLOWCHART, TYPE_SIGNPOST = "table_of_contents", "flowchart", "visual_signpost"

MAX_FLOWCHART_CANDIDATES = 8   # bounds the size of the model call
MIN_PROCESS_WORDS = 12
MAX_PROCESS_WORDS = 150
MIN_MOCK_STEPS = 2             # the mock skips a block with fewer usable steps than this

# Icon kinds come from the guideline's params["examples"]; this file only knows how to draw them.
_ICON_GLYPHS = {"important": "⚠️", "tip": "💡", "note": "ℹ️", "example": "✏️", "download": "⬇️"}
_ICON_LABELS = {"important": "Important", "tip": "Tip", "note": "Note", "example": "Example", "download": "Download"}
_KIND_WORDS = {
    "important": "important", "warning": "important", "caution": "important", "alert": "important",
    "danger": "important", "tip": "tip", "hint": "tip", "note": "note", "info": "note",
    "information": "note", "example": "example",
}
_LABEL_PREFIX = re.compile(r"^\s*(important|warning|caution|tip|hint|note|example)\s*[:\-–—]", re.I)
_SIGNPOST_TAGS = ["p", "div", "aside", "li", "blockquote", "section", "a"]
_TOC_HINT = re.compile(r"(^|[\s_-])toc($|[\s_-])|table[-_ ]of[-_ ]contents|genui-toc", re.I)

# Mock only: split a block into step labels without a model.
_STEP_SPLIT = re.compile(r"(?<=[.!?])\s+|\s*;\s*|,\s*(?:and\s+)?(?:then\s+)?|\s+and then\s+", re.I)
_STEP_CUE_PREFIX = re.compile(
    r"^\s*(?:step\s*\d+\s*[:.\-–—]?\s*|first(?:ly)?\s*,?\s*|second(?:ly)?\s*,?\s*|then\s*,?\s*|next\s*,?\s*"
    r"|after that\s*,?\s*|finally\s*,?\s*|lastly\s*,?\s*|and\s+)",
    re.I,
)


# ---- shared helpers ----------------------------------------------------------

def _by_id() -> dict:
    return {g.id: g for g in LEVEL3_GUIDELINES}


def _evidence(g) -> str:
    return f"{g.id}: {g.source}"


def _param(g, key, default):
    return g.params.get(key, default) if g is not None else default


def _resolve_enabled(enabled_rules: set[str] | None) -> set[str]:
    all_ids = {g.id for g in LEVEL3_GUIDELINES}
    if enabled_rules is None:
        return all_ids
    unknown = set(enabled_rules) - all_ids
    if unknown:
        raise ValueError(f"Unknown Level 3 rule ids: {sorted(unknown)}. Valid: {sorted(all_ids)}")
    return set(enabled_rules)


def _validate_html(html: str) -> None:
    if not isinstance(html, str) or not html.strip():
        raise ValueError("html is empty: there is nothing to analyse.")


def _rec(rid: str, block_id: str, type_: str, original: str, suggestion: str, rationale: str, g, severity: str) -> Recommendation:
    return Recommendation(
        id=rid, block_id=block_id, type=type_, original=original, suggestion=suggestion,
        rationale=rationale, evidence=_evidence(g), severity=severity, status="pending",
    )


def _first_words(text: str, n: int = 10) -> str:
    return " ".join(text.split()[:n])


# ---- L3.1 table of contents (deterministic) ------------------------------------

def _in_nav(tag: Tag) -> bool:
    return any(p.name == "nav" for p in tag.parents)


def _toc_headings(soup: BeautifulSoup, levels: list[str]) -> list[Tag]:
    return [h for h in soup.find_all(levels) if not _in_nav(h) and visible_text(h)]


def _has_toc(soup: BeautifulSoup) -> bool:
    for tag in soup.find_all(True):
        hint = f"{' '.join(tag.get('class') or [])} {tag.get('id') or ''}"
        if _TOC_HINT.search(hint):
            return True
        if tag.name == "nav" and re.search(r"contents", tag.get("aria-label") or "", re.I):
            return True
    return False


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"


def _ensure_heading_ids(soup: BeautifulSoup, headings: list[Tag]) -> None:
    """Give each heading without an id a unique one. Existing ids are kept, so existing #links still work."""
    used = {t["id"] for t in soup.find_all(id=True)}
    for h in headings:
        if h.get("id"):
            continue
        base = _slug(visible_text(h))
        candidate, n = base, 2
        while candidate in used:
            candidate, n = f"{base}-{n}", n + 1
        h["id"] = candidate
        used.add(candidate)


def _build_toc(soup: BeautifulSoup, headings: list[Tag]) -> Tag:
    nav = soup.new_tag("nav", attrs={"class": "genui-toc", "aria-label": "Table of contents"})
    title = soup.new_tag("p", attrs={"class": "genui-toc-title"})
    title.string = "On this page"
    top = soup.new_tag("ul")
    nav.append(title)
    nav.append(top)
    top_rank = min(int(h.name[1]) for h in headings)
    parent_li, sub = None, None
    for h in headings:
        li = soup.new_tag("li")
        a = soup.new_tag("a", href=f"#{h['id']}")
        a.string = visible_text(h)
        li.append(a)
        if int(h.name[1]) == top_rank or parent_li is None:
            top.append(li)
            if int(h.name[1]) == top_rank:
                parent_li, sub = li, None
        else:
            if sub is None:
                sub = soup.new_tag("ul")
                parent_li.append(sub)
            sub.append(li)
    return nav


def _insert_toc(soup: BeautifulSoup, nav: Tag, headings: list[Tag]) -> None:
    """Top of the content: after the page's h1 inside <main>, else first in <main>, else just above the first heading."""
    main = soup.find("main")
    if main is not None:
        h1 = main.find("h1")
        if h1 is not None:
            h1.insert_after(nav)
        else:
            main.insert(0, nav)
    else:
        headings[0].insert_before(nav)


def _plan_toc(soup: BeautifulSoup, g) -> dict | None:
    levels = list(_param(g, "heading_levels", ["h2", "h3"]))
    words = len(visible_text(soup.body or soup).split())
    headings = _toc_headings(soup, levels)
    if words < _param(g, "min_words", 600) or len(headings) < _param(g, "min_headings", 3) or _has_toc(soup):
        return None
    return {"words": words, "headings": [visible_text(h) for h in headings]}


def _apply_toc(soup: BeautifulSoup, g) -> None:
    if g is None:
        raise ValueError(f"rule {TOC_RULE} is not defined")
    if _has_toc(soup):
        raise ValueError("the page already has a table of contents")
    headings = _toc_headings(soup, list(_param(g, "heading_levels", ["h2", "h3"])))
    if len(headings) < _param(g, "min_headings", 3):
        raise ValueError("the page no longer has enough headings for a table of contents")
    _ensure_heading_ids(soup, headings)
    _insert_toc(soup, _build_toc(soup, headings), headings)


# ---- L3.3 visual signposts (deterministic) -------------------------------------

def _icon_kinds(g) -> set[str]:
    wanted = set(_param(g, "examples", _ICON_GLYPHS))
    return wanted & set(_ICON_GLYPHS)


def _signpost_kind(tag: Tag, kinds: set[str]) -> str | None:
    if tag.name == "a":
        return "download" if tag.has_attr("download") and "download" in kinds else None
    for c in tag.get("class") or []:
        for word in re.split(r"[-_]+", c.lower()):
            kind = _KIND_WORDS.get(word)
            if kind in kinds:
                return kind
    kind = {"alert": "important", "note": "note"}.get((tag.get("role") or "").lower())
    if kind in kinds:
        return kind
    if tag.name in {"p", "li", "div"}:
        text = visible_text(tag)
        m = _LABEL_PREFIX.match(text) if len(text) <= 400 else None
        if m and _KIND_WORDS[m.group(1).lower()] in kinds:
            return _KIND_WORDS[m.group(1).lower()]
    return None


_HIDDEN_CLASSES = {"sr-only", "visually-hidden", "screen-reader-only", "hidden"}


def _is_hidden(tag: Tag) -> bool:
    """True if the tag, or any parent, is hidden from sighted readers (screen-reader-only, display:none, ...)."""
    for el in [tag, *tag.parents]:
        if not isinstance(el, Tag):
            continue
        classes = set(el.get("class") or [])
        style = (el.get("style") or "").replace(" ", "").lower()
        if (classes & _HIDDEN_CLASSES or el.has_attr("hidden")
                or el.get("aria-hidden") == "true"
                or "display:none" in style or "visibility:hidden" in style):
            return True
    return False


def _find_signposts(soup: BeautifulSoup, kinds: set[str]) -> list[tuple[Tag, str]]:
    found, chosen = [], set()
    for tag in soup.find_all(_SIGNPOST_TAGS):
        if any(id(p) in chosen for p in tag.parents) or tag.find(class_="genui-icon"):
            continue
        if not visible_text(tag) or _is_hidden(tag):
            continue
        kind = _signpost_kind(tag, kinds)
        if kind:
            found.append((tag, kind))
            chosen.add(id(tag))
    return found


def _apply_signpost(soup: BeautifulSoup, tag, rec: Recommendation, kinds: set[str]) -> None:
    if not isinstance(tag, Tag):
        raise ValueError(f"target '{rec.block_id}' was not found")
    if tag.find(class_="genui-icon"):
        raise ValueError("this block already has an icon")
    if rec.original and not _find_original(visible_text(tag), rec.original):
        raise ValueError("the text no longer matches (the page may have changed)")
    kind = _signpost_kind(tag, kinds)
    if kind is None:
        raise ValueError("no note, tip, warning, example or download link found here any more")
    icon = soup.new_tag("span", attrs={
        "class": ["genui-icon", f"genui-icon--{kind}"], "role": "img", "aria-label": _ICON_LABELS[kind],
    })
    icon.string = _ICON_GLYPHS[kind]
    tag.insert(0, icon)
    tag.insert(1, NavigableString(" "))


# ---- L3.2 flowcharts (model writes labels, code draws) -------------------------

def parse_flowchart_labels(text: str) -> list[str]:
    """'Open the app -> Choose a file -> Save' -> ['Open the app', 'Choose a file', 'Save'] (numbering removed)."""
    labels = []
    for part in re.split(r"\s*(?:->|→|\n)\s*", text):
        part = re.sub(r"^\s*(?:step\s*)?\d+[.):]\s*", "", part.strip(), flags=re.I)
        if part:
            labels.append(part)
    return labels


def _cue_hits(text: str, cues: list[str]) -> list[str]:
    lowered = text.lower()
    hits = []
    for c in cues:
        pattern = (r"(?<!\w)" if c[:1].isalnum() else "") + re.escape(c.lower()) + (r"(?!\w)" if c[-1:].isalnum() else "")
        if re.search(pattern, lowered):
            hits.append(c)
    return hits


def _flowchart_candidates(soup: BeautifulSoup, index: dict, cues: list[str]) -> list[dict]:
    """Blocks that look like a process: an ordered list with 3+ items, or text with 2+ different cue phrases."""
    reverse = {id(tag): bid for bid, tag in index.items()}
    found, chosen = [], set()
    for tag in soup.find_all(["ol", "ul", "p"]):
        block_id = reverse.get(id(tag))
        if block_id is None or any(id(p) in chosen for p in tag.parents):
            continue
        sibling = tag.find_next_sibling()
        if sibling is not None and "genui-flowchart" in (sibling.get("class") or []):
            continue
        text = visible_text(tag)
        if not MIN_PROCESS_WORDS <= len(text.split()) <= MAX_PROCESS_WORDS:
            continue
        items = len(tag.find_all("li", recursive=False)) if tag.name in {"ol", "ul"} else 0
        hits = _cue_hits(text, cues)
        if (tag.name == "ol" and items >= 3) or len(hits) >= 2:
            # the real <li> texts, so the mock can build labels from the lesson's own steps
            steps = [visible_text(li) for li in tag.find_all("li", recursive=False)] if tag.name in {"ol", "ul"} else []
            found.append({"block_id": block_id, "text": text, "element": tag.name, "list_items": items,
                          "cues_found": hits, "steps": steps})
            chosen.add(id(tag))
        if len(found) >= MAX_FLOWCHART_CANDIDATES:
            break
    return found


def check_flowchart_recs(recs: list[Recommendation], *, block_text: dict[str, str], max_label_words: int) -> list[str]:
    """Guard for model output: the suggestion must be 2..MAX_ITEMS short labels with no invented numbers."""
    problems = []
    for r in recs:
        if r.type != TYPE_FLOWCHART:
            problems.append(f"{r.id}: type must be '{TYPE_FLOWCHART}'.")
            continue
        labels = parse_flowchart_labels(r.suggestion)
        if not 2 <= len(labels) <= MAX_ITEMS:
            problems.append(f"{r.id}: write 2 to {MAX_ITEMS} labels separated by ' -> '.")
        if any(len(label.split()) > max_label_words or len(label) > MAX_LABEL_CHARS for label in labels):
            problems.append(f"{r.id}: each label must be at most {max_label_words} words and {MAX_LABEL_CHARS} characters.")
        extra = sorted(numbers_in(labels) - numbers_in(block_text.get(r.block_id, "")))
        if extra:
            problems.append(f"{r.id}: the labels contain numbers that are not in the block: {extra}.")
    return problems


def _evidence_from_sources(recs: list[Recommendation]) -> list[Recommendation]:
    """The model never writes the citation or the severity: both are set here."""
    g = _by_id().get(FLOWCHART_RULE)
    return [r.model_copy(update={"evidence": _evidence(g), "severity": "medium"}) for r in recs] if g else recs


def _mock_step_labels(block: dict, max_words: int) -> list[str]:
    """Mock only: short step labels taken from the block's own steps (list items if it is a list, else its clauses)."""
    parts = block.get("steps") or _STEP_SPLIT.split(block["text"])
    labels = []
    for part in parts:
        part = _STEP_CUE_PREFIX.sub("", part or "").strip(" .!?:;,-–—")
        label = " ".join(part.split()[:max_words])
        if len(label) > MAX_LABEL_CHARS:
            label = label[:MAX_LABEL_CHARS].rsplit(" ", 1)[0]
        if label:
            labels.append(label[0].upper() + label[1:])
    return labels[:MAX_ITEMS]


# internal function for testing (same role as generate_text_recommendations in level 2)
def generate_flowchart_recommendations(
    blocks: list[dict],
    findings: dict,
    *,
    start_id: int = 1,
    max_recommendations: int | None = DEFAULT_MAX_RECOMMENDATIONS,
    max_retries: int | None = None,
    config: ModelConfig | None = None,
    transport=None,
    caller=call_model,
) -> list[Recommendation]:
    """Level 3 flowchart recommendations (ids r{start_id}, ...), or raise ModelOutputError / ModelCallError / ModelConfigError."""
    config = config or ModelConfig.from_env()
    block_text = {b["block_id"]: b["text"] for b in blocks}
    max_words = _param(_by_id().get(FLOWCHART_RULE), "max_label_words", 8)
    checks = [check_status_pending]
    if not config.mock:  # the mock ignores its input, so input-matching checks only apply to a real model
        checks += [
            partial(check_known_blocks, block_ids=set(block_text)),
            partial(check_original_is_quoted, block_text=block_text),
            partial(check_rationale_numbers, findings=findings),
            partial(check_flowchart_recs, block_text=block_text, max_label_words=max_words),
        ]
    instructions = build_level3_instructions({FLOWCHART_RULE})
    if max_recommendations:
        instructions += f"\n- At most {max_recommendations} recommendations."
    # "steps" is only for the mock, so it is kept out of what the model sees
    model_blocks = [{"block_id": b["block_id"], "text": b["text"]} for b in blocks]
    messages = build_messages(instructions, RecommendationList, {"blocks": model_blocks, "findings": findings})
    recs = run_recommendation_task(
        task=TASK, messages=messages, checks=tuple(checks),
        max_retries=max_retries, config=config, transport=transport, caller=caller,
    )
    if config.mock:
        # the mock ignores its input: build each suggestion from a real block's own steps, and skip blocks
        # that do not have enough steps, so a lesson never gets another lesson's labels
        usable = []
        for b in blocks:
            labels = _mock_step_labels(b, max_words)
            if len(labels) >= MIN_MOCK_STEPS:
                usable.append((b, labels))
        recs = [
            r.model_copy(update={
                "block_id": b["block_id"],
                "original": b["text"],
                "suggestion": " -> ".join(labels),
            })
            for r, (b, labels) in zip(recs, usable)
        ]
    recs = _evidence_from_sources(recs)
    return renumber(cap_by_severity(recs, max_recommendations), start_id)


def _flowchart_figure(soup: BeautifulSoup, labels: list[str]) -> Tag:
    """A vertical flowchart as inline SVG. Colours are currentColor, so it follows the page's light/dark text colour."""
    width, box_w, box_h, gap, pad = 480, 420, 48, 32, 8
    n = len(labels)
    height = pad * 2 + n * box_h + (n - 1) * gap
    cx = width // 2
    svg = soup.new_tag("svg", attrs={
        "xmlns": "http://www.w3.org/2000/svg", "viewBox": f"0 0 {width} {height}", "role": "img",
        "aria-label": "Flowchart: " + ", then ".join(labels),
        "style": "display:block;width:100%;max-width:480px;height:auto",
    })
    title = soup.new_tag("title")
    title.string = "Flowchart of the steps"
    svg.append(title)
    for i, label in enumerate(labels):
        y = pad + i * (box_h + gap)
        svg.append(soup.new_tag("rect", attrs={
            "x": str((width - box_w) // 2), "y": str(y), "width": str(box_w), "height": str(box_h), "rx": "8",
            "fill": "none", "stroke": "currentColor", "stroke-width": "2",
        }))
        text = soup.new_tag("text", attrs={
            "x": str(cx), "y": str(y + box_h // 2), "text-anchor": "middle", "dominant-baseline": "central",
            "font-size": "16", "fill": "currentColor",
        })
        text.string = label  # inserted as text, so it is always escaped
        svg.append(text)
        if i < n - 1:
            next_y = y + box_h + gap
            svg.append(soup.new_tag("line", attrs={
                "x1": str(cx), "y1": str(y + box_h), "x2": str(cx), "y2": str(next_y - 8),
                "stroke": "currentColor", "stroke-width": "2",
            }))
            svg.append(soup.new_tag("polygon", attrs={
                "points": f"{cx - 6},{next_y - 8} {cx + 6},{next_y - 8} {cx},{next_y}", "fill": "currentColor",
            }))
    figure = soup.new_tag("figure", attrs={"class": "genui-flowchart"})
    caption = soup.new_tag("figcaption")
    caption.string = "Flowchart of the steps above"
    figure.append(svg)
    figure.append(caption)
    return figure


def _apply_flowchart(soup: BeautifulSoup, tag, rec: Recommendation) -> None:
    if not isinstance(tag, Tag):
        raise ValueError(f"target '{rec.block_id}' was not found")
    if rec.original and not _find_original(visible_text(tag), rec.original):
        raise ValueError("the text no longer matches (the page may have changed)")
    sibling = tag.find_next_sibling()
    if sibling is not None and "genui-flowchart" in (sibling.get("class") or []):
        raise ValueError("this block is already followed by a flowchart")
    labels = parse_flowchart_labels(rec.suggestion)
    if not 2 <= len(labels) <= MAX_ITEMS:
        raise ValueError(f"a flowchart needs 2 to {MAX_ITEMS} labels")
    if any(len(label) > MAX_LABEL_CHARS for label in labels):
        raise ValueError(f"a label is longer than {MAX_LABEL_CHARS} characters")
    tag.insert_after(_flowchart_figure(soup, labels))  # the original text stays


# ---- the two public functions --------------------------------------------------

def analyze_level3(
    html: str,
    enabled_rules: set[str] | None = None,
    max_recommendations: int | None = None,
    *,
    config: ModelConfig | None = None,
    transport=None,
    caller=call_model,
) -> AnalyzeResult:
    """Level 3, step 1: look at the page and return pending recommendations plus findings. Nothing is changed.

    html:                the page
    enabled_rules:       e.g. {"L3.1", "L3.3"}; None means every Level 3 rule
    max_recommendations: None means DEFAULT_MAX_RECOMMENDATIONS
    Only L3.2 calls a model, and only when the page has a block that looks like a process.
    Raises ValueError (bad input or unknown rule id), ModelConfigError, ModelCallError, ModelOutputError.
    """
    _validate_html(html)
    enabled = _resolve_enabled(enabled_rules)
    guidelines = _by_id()
    soup = BeautifulSoup(html, "html.parser")
    index = _index_blocks(soup)
    recs: list[Recommendation] = []
    findings: dict = {}

    g = guidelines.get(TOC_RULE)
    if g is not None and g.id in enabled:
        plan = _plan_toc(soup, g)
        findings["table_of_contents"] = plan
        if plan:
            shown = "; ".join(plan["headings"][:6]) + ("; ..." if len(plan["headings"]) > 6 else "")
            recs.append(_rec(
                f"r{len(recs) + 1}", "page", TYPE_TOC, "",
                f"Add a table of contents at the top with {len(plan['headings'])} links: {shown}",
                f"The page has {plan['words']} words and {len(plan['headings'])} headings but no table of contents.",
                g, "medium",
            ))

    g = guidelines.get(SIGNPOST_RULE)
    if g is not None and g.id in enabled:
        reverse = {id(tag): bid for bid, tag in index.items()}
        signposts = [(tag, kind, reverse[id(tag)]) for tag, kind in _find_signposts(soup, _icon_kinds(g)) if id(tag) in reverse]
        findings["signposts"] = len(signposts)
        for tag, kind, block_id in signposts:
            label = _ICON_LABELS[kind].lower()
            article = "an" if label[0] in "aeiou" else "a"
            recs.append(_rec(
                f"r{len(recs) + 1}", block_id, TYPE_SIGNPOST, _first_words(visible_text(tag)),
                f"Add {article} {label} icon before this text.",
                f"This looks like {article} {label} message; an icon makes it easier to spot.",
                g, "low",
            ))

    g = guidelines.get(FLOWCHART_RULE)
    if g is not None and g.id in enabled:
        candidates = _flowchart_candidates(soup, index, list(_param(g, "detect_cues", [])))
        findings["flowchart_candidates"] = [c["block_id"] for c in candidates]
        if candidates:
            model_findings = {"blocks": [{k: c[k] for k in ("block_id", "element", "list_items", "cues_found")} for c in candidates]}
            recs += generate_flowchart_recommendations(
                [{"block_id": c["block_id"], "text": c["text"], "steps": c["steps"]} for c in candidates],
                model_findings,
                start_id=len(recs) + 1,
                max_recommendations=max_recommendations or DEFAULT_MAX_RECOMMENDATIONS,
                config=config, transport=transport, caller=caller,
            )

    recs = renumber(cap_by_severity(recs, max_recommendations or DEFAULT_MAX_RECOMMENDATIONS), 1)
    return AnalyzeResult(level=3, recommendations=recs, findings=findings)


def apply_level3(html: str, accepted: list[Recommendation]) -> Level3ApplyResult:
    """Level 3, step 2: apply only the accepted recommendations.

    Every block id is resolved before anything is edited, so adding a table of contents cannot shift the ids
    of later changes. A change that cannot be applied safely goes to `skipped` with a reason; the page is
    never left half-edited by one change.
    """
    _validate_html(html)
    soup = BeautifulSoup(html, "html.parser")
    index = _index_blocks(soup)
    targets = {r.id: index.get(r.block_id) for r in accepted}
    guidelines = _by_id()
    kinds = _icon_kinds(guidelines.get(SIGNPOST_RULE))
    applied, skipped = [], []
    for rec in accepted:
        try:
            if rec.type == TYPE_TOC:
                _apply_toc(soup, guidelines.get(TOC_RULE))
            elif rec.type == TYPE_FLOWCHART:
                _apply_flowchart(soup, targets[rec.id], rec)
            elif rec.type == TYPE_SIGNPOST:
                _apply_signpost(soup, targets[rec.id], rec, kinds)
            else:
                raise ValueError(f"'{rec.type}' is not a Level 3 recommendation type")
        except ValueError as exc:
            skipped.append(SkippedRec(id=rec.id, reason=str(exc)))
            continue
        applied.append(rec.id)
    return Level3ApplyResult(html=str(soup), applied=applied, skipped=skipped)