"""
dyslexia_engine/app/model/per_level_prompts/level3_adaptedUI.py

Builds the Level 3 prompt text from guidelines/level3_adaptedUI.py.
Only rules with handling "generate" need the model, so only those go in the prompt (today: L3.2 flowcharts).
The deterministic rules (L3.1 table of contents, L3.3 icons) are done by code in levels/level3_structure_media.py.
This file holds NO rule wording. To change a rule, edit the guideline (its `how`, `handling`, or params).
"""
from ...guidelines.level3_adaptedUI import GENERATE, get_guidelines_by_handling
from ..guards import MAX_ITEMS


def _render_params(params: dict) -> str:
    """Optional extras from a guideline."""
    max_words = params.get("max_label_words")
    return f"Each label has at most {max_words} words." if max_words else ""


def build_level3_instructions(enabled_ids: set[str] | None = None) -> str:
    """The Level 3 model prompt. enabled_ids=None means every 'generate' rule.

    enabled_ids may only hold ids of 'generate' rules (get_guidelines_by_handling raises ValueError otherwise).
    """
    guidelines = get_guidelines_by_handling(GENERATE, enabled_ids)
    lines = []
    for g in guidelines:
        how = g.params.get("how")
        if not how:
            raise ValueError(f"Guideline {g.id} has handling 'generate' but no 'how' text.")
        extra = _render_params(g.params)
        lines.append(f"- {g.id} {g.title}: {how}" + (f" {extra}" if extra else ""))
    if not lines:
        raise ValueError("No Level 3 'generate' rules are enabled, so there is nothing to put in the prompt.")
    rules = "\n".join(lines)
    max_words = min(g.params.get("max_label_words", 8) for g in guidelines)
    return f"""\
You help make web pages easier to follow for students with dyslexia and reading difficulties.
You are given blocks of a page that may describe a process (ordered lists, or text with words like "first", "then", "finally") and notes about each block.

Rules (apply only the ones that fit):
{rules}

How to apply them:
- Write ONE recommendation per block that really describes steps in a fixed order. Skip a block that is only a description, a list of unrelated items, or an opinion.
- Use the steps in the order of the text. Never invent, merge or reorder steps. Never add a number, name or fact that is not in the block.
- The original text stays on the page. You only write the short labels; the system draws the chart.

Field guide:
- id: "r1", "r2", ... (the system renumbers them).
- block_id: the block the steps came from.
- type: "flowchart".
- original: the first 10 words of the block, copied exactly. Never empty.
- suggestion: the step labels in order, separated by " -> ", for example "Open the app -> Choose a file -> Press save". At most {max_words} words per label, 2 to {MAX_ITEMS} labels. No numbering, no HTML.
- rationale: one short sentence. If you mention a number, copy it from the findings exactly.
- evidence: the rule id you applied, for example "L3.2".
- severity: "medium" for clearly numbered steps, "low" for steps hidden inside a sentence.
- status: "pending".
If no block is a real process, return {{"recommendations": []}}.

Keep the reply short, because a long reply is slow:
- 'rationale' is at most 15 words.
- Write compact JSON: no indentation and no blank lines."""