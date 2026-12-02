"""Layout fixes that need no model: the measurement and the threshold already say what the CSS must be.

Text size (L3), line spacing and justified text (L2) and line length (L1) are measured on the rendered page.
The fix is the threshold itself, so code writes it. It goes through the same guardrails, preview and apply path as a
model proposal, and it is still there when the model is slow, wrong or switched off.
(L4 target size and L12 font count stay with the model: which padding or which font is a choice, not a number.)
"""
from accessibility_metrics.thresholds import THRESHOLDS

from .context import build_context
from .guardrails import check_proposal
from .policy import MAX_CHANGES
from .recommend import to_recommendation
from .schemas import A11yRecommendation, Proposal

COMPUTED_METRICS = ("L1", "L2", "L3")
MAX_BLOCKS_PER_CARD = 40  # ponytail: one apply takes 100 changes (the spec's MAX_CHANGES); raise the two together
_WHY = {"L1": "Lines are longer than the limit.", "L2": "Lines or paragraphs are too close together, or justified.",
        "L3": "Text is smaller than the limit."}


def _css(f: dict) -> str:
    measured, t = f["measured"], THRESHOLDS[f["metric_id"]]
    if f["metric_id"] == "L1":
        return f"max-width: {t['max_chars']}ch"
    if f["metric_id"] == "L3":
        return f"font-size: {t['min_px']:g}px"
    parts = []
    if measured.get("line_height", t["min_line_height"]) < t["min_line_height"]:
        parts.append(f"line-height: {t['min_line_height']}")
    if measured.get("text_align") == "justify":
        parts.append("text-align: left")
    if measured.get("paragraph_spacing", t["min_paragraph_spacing"]) < t["min_paragraph_spacing"]:
        # em counts in font sizes, so the gap is the (possibly raised) line height times the limit
        gap = max(measured.get("line_height", 0), t["min_line_height"]) * t["min_paragraph_spacing"]
        parts.append(f"margin-bottom: {gap:.2f}em")
    return "; ".join(parts)


def computed_recommendations(html: str, findings: list[dict], start_id: int = 1) -> tuple[list[A11yRecommendation], list[dict]]:
    """(recommendations, rejected) for the layout findings among `findings`. Never calls a model.

    One recommendation per problem: every block that needs the same CSS for the same reasons is on one card
    (`change` for the first block, `more_changes` for the rest). A paragraph that is both small and cramped gets
    both declarations at once, because the page-change spec allows one style change per block."""
    # max_findings: the default is a prompt limit. Cutting here would leave a block with half of its fix.
    ctx = build_context(html, [f for f in findings if f["metric_id"] in COMPUTED_METRICS], judgement=False,
                        max_findings=len(findings))
    ctx.baseline = findings
    per_block: dict[str, list[Proposal]] = {}
    rejected = []
    for f in ctx.findings:
        p = Proposal.model_validate({
            "metric_id": f["metric_id"], "block_id": f["block_id"], "rationale": _WHY[f["metric_id"]],
            "change": {"action": "set_style", "block_id": f["block_id"], "value": _css(f)},
        })
        _, problems = check_proposal(p, ctx)
        if problems:
            rejected.append({"metric_id": p.metric_id, "block_id": p.block_id, "action": "set_style", "reasons": problems})
        else:
            per_block.setdefault(p.block_id, []).append(p)

    # One card per problem, not per block: blocks that need the same CSS for the same reasons share a card.
    by_fix: dict[tuple[str, str], list[str]] = {}
    for block_id, proposals in per_block.items():
        key = ("+".join(p.metric_id for p in proposals), "; ".join(p.change.value for p in proposals))
        by_fix.setdefault(key, []).append(block_id)
    cards = [(key, ids[i : i + MAX_BLOCKS_PER_CARD]) for key, ids in by_fix.items() for i in range(0, len(ids), MAX_BLOCKS_PER_CARD)]

    recs = []
    for (types, _), block_ids in cards[MAX_CHANGES:]:
        rejected += [{"metric_id": types, "block_id": block_id, "action": "set_style",
                      "reasons": [f"over the page budget of {MAX_CHANGES} changes."]} for block_id in block_ids]
    for (types, css), block_ids in cards[:MAX_CHANGES]:  # reviewer attention is the budget
        parts = [to_recommendation(0, p, p.change, ctx, None, p.change.value) for p in per_block[block_ids[0]]]
        shared = f" Applies to {len(block_ids)} text blocks." if len(block_ids) > 1 else ""
        recs.append(parts[0].model_copy(update={
            "id": f"r{start_id + len(recs)}",
            "type": types,
            "title": parts[0].title if len(parts) == 1 else "Text is hard to read as laid out",
            "original": "; ".join(r.original for r in parts), "suggestion": css,
            "rationale": " ".join(r.rationale for r in parts) + shared, "evidence": " ".join(r.evidence for r in parts),
            "change": {"action": "set_style", "block_id": block_ids[0], "value": css}, "preview_css": css,
            "more_changes": [{"action": "set_style", "block_id": b, "value": css} for b in block_ids[1:]],
        }))
    return recs, rejected
