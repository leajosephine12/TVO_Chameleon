"""
dyslexia_engine/app/guidelines/level3_structure_media.py
Level 3 guidelines: add *structure and media support* around the content.

Level 1 changes how text looks (CSS). Level 2 changes what the text says (model rewrites).
Level 3 adds navigation aids and extra formats (table of contents, flowcharts, icons, audio),
so most of these rules do not rewrite a sentence. They add or suggest new elements.

SINGLE SOURCE OF TRUTH. Edit rules here and only here.

Each rule's `params` has two control keys:
  handling: "deterministic" -> can be done by code alone (no model), e.g. build a table of
                               contents from the headings already on the page.
            "generate"      -> needs the model to produce new content (e.g. a flowchart
                               description or an audio script). Not applied automatically yet.
            "unsupported"   -> kept as a guideline and shown as a recommendation only
                               (no safe way to apply it today).
  how:      one concrete instruction: what to do and what NOT to touch.

The `source` field holds the reference codes from the research table (technique IDs
or "Dys_spec" for the dyslexia specification). Fill in the TODOs.
"""
from ..schemas import Guideline

DETERMINISTIC = "deterministic"
GENERATE = "generate"
UNSUPPORTED = "unsupported"

# ---- Tunable values ----------------------------------------------------------
TOC_MIN_WORDS = 600          # a page counts as "longer" above this many words
TOC_MIN_HEADINGS = 3         # no table of contents for pages with fewer headings
TOC_HEADING_LEVELS = ["h2", "h3"]
SPLIT_MIN_WORDS = 1500       # suggest splitting a topic above this many words
PROCESS_CUE_PHRASES = ["step 1", "first,", "then", "next,", "finally", "how to", "procedure", "process"]
ICON_EXAMPLES = {
    "important": "warning icon",
    "tip": "lightbulb icon",
    "note": "information icon",
    "example": "pencil icon",
    "download": "arrow-down icon",
}
AUDIO_FORMATS = ["mp3", "wav"]

LEVEL3_GUIDELINES: list[Guideline] = [
    Guideline(id="L3.1.1", level=3, category="Consistent structure and layout", title="Table of contents",
              rule="Include a linked table of contents for longer pages to help readers navigate to relevant sections.",
              params={"handling": DETERMINISTIC,
                      "how": "On longer pages, add a list of links at the top, one per heading. "
                             "Add an id to each heading so the links work. Do not change heading text.",
                      "min_words": TOC_MIN_WORDS, "min_headings": TOC_MIN_HEADINGS,
                      "heading_levels": TOC_HEADING_LEVELS, "linked": True, "position": "top_of_content"},
              source="TODO"),

    Guideline(id="L3.1.2", level=3, category="Consistent structure and layout", title="Split complex topics",
              rule="Consider dividing complex topics into multiple web pages when they require substantial detail.",
              params={"handling": UNSUPPORTED,
                      "how": "Recommendation only. Flag very long pages and suggest where they could be split "
                             "(for example at each H2). Do not split or move content automatically.",
                      "min_words": SPLIT_MIN_WORDS, "suggest_split_at": "h2", "recommend_only": True},
              source="Scope. (2023, January 3). Writing dyslexic friendly content: Colours and fonts. Scope for Business. https://business.scope.org.uk/how-to-write-better-website-content-for-people-with-dyslexia/"),

    Guideline(id="L3.2.1", level=3, category="Additional media and visual support", title="Flowcharts",
              rule="Use flowcharts to explain processes and procedures visually.",
              params={"handling": GENERATE,
                      "how": "Find step-by-step processes and turn them into a simple flowchart "
                             "(one short label per step, in the same order). Keep the original text.",
                      "detect_cues": PROCESS_CUE_PHRASES, "max_label_words": 8, "keep_original_text": True},
              source="Scope. (2023, January 3). Writing dyslexic friendly content: Colours and fonts. Scope for Business. https://business.scope.org.uk/how-to-write-better-website-content-for-people-with-dyslexia/"),

    Guideline(id="L3.2.2", level=3, category="Additional media and visual support", title="Visual signposts",
              rule="Use icons to help readers identify important information and navigate content.",
              params={"handling": DETERMINISTIC,
                      "how": "Add a small icon before important notes, tips, warnings and examples. "
                             "Icons must have a text alternative and never replace the text.",
                      "examples": ICON_EXAMPLES, "icon_is_decorative_only": False, "needs_alt_text": True},
              source="Scope. (2023, January 3). Writing dyslexic friendly content: Colours and fonts. Scope for Business. https://business.scope.org.uk/how-to-write-better-website-content-for-people-with-dyslexia/"),

    # NOTE: the original table repeated the id L3.2.2 for this row. Renamed to L3.2.3.
    # Change it back if your research table really uses L3.2.2 twice.
    Guideline(id="L3.2.3", level=3, category="Additional media and visual support", title="Video and audio",
              rule="Provide audio explanations for complex information.",
              params={"handling": GENERATE,
                      "how": "Write a short, plain spoken script for complex sections, to be turned into audio. "
                             "Add an audio player next to the section. Do not remove the written text.",
                      "formats": AUDIO_FORMATS, "keep_written_text": True, "player_has_controls": True},
              source="Scope. (2023, January 3). Writing dyslexic friendly content: Colours and fonts. Scope for Business. https://business.scope.org.uk/how-to-write-better-website-content-for-people-with-dyslexia/"),
]


def get_guidelines(level: int) -> list[Guideline]:
    return [g for g in LEVEL3_GUIDELINES if g.level == level]


def get_guidelines_by_handling(handling: str, enabled_ids: set[str] | None = None) -> list[Guideline]:
    """Rules with the given handling, optionally limited to `enabled_ids`.

    enabled_ids=None means every rule with that handling. An id that does not exist, or that
    has a different handling, raises ValueError, so a typo fails loudly instead of silently
    dropping a rule.
    """
    matching = [g for g in LEVEL3_GUIDELINES if g.params.get("handling") == handling]
    if enabled_ids is None:
        return matching
    valid = {g.id for g in matching}
    unknown = set(enabled_ids) - valid
    if unknown:
        raise ValueError(f"Not '{handling}' rules (unknown or different handling): {sorted(unknown)}. "
                         f"Valid: {sorted(valid)}")
    return [g for g in matching if g.id in enabled_ids]