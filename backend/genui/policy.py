"""The guardrail policy for general accessibility: what the model may change, and how much.

This is policy, not content. It never says WHAT a heading, label or rewrite should be (the model decides that);
it says which metric may be fixed with which typed action, where, and how many times.

Numbers come from accessibility_engine THRESHOLDS (the metrics PDF), never from here.
"""
import os
from dataclasses import dataclass, replace

from accessibility_metrics.thresholds import THRESHOLDS

# A11Y_NO_LIMITS=1 lifts every budget in this file (changes per page and per metric, findings and blocks shown to
# the model, proposals checked), to see everything a page could get. Slow, and costly with a paid model.
NO_LIMITS = os.environ.get("A11Y_NO_LIMITS", "") == "1"
UNLIMITED = 10_000

# Whole page: how many things may change in one analysis. Reviewer attention is the budget.
MAX_CHANGES = UNLIMITED if NO_LIMITS else int(os.environ.get("A11Y_MAX_CHANGES", "12"))
# The model reads at most this many findings and this much page text per call.
MAX_FINDINGS_IN_PROMPT = UNLIMITED if NO_LIMITS else int(os.environ.get("A11Y_MAX_FINDINGS", "20"))
MAX_BLOCK_CHARS = 2000
MAX_ANCHORS = 40
MAX_JUDGEMENT_BLOCKS = UNLIMITED if NO_LIMITS else int(os.environ.get("A11Y_JUDGEMENT_BLOCKS", "12"))


@dataclass(frozen=True)
class MetricPolicy:
    title: str  # shown on the card
    category: str  # reading | cognitive | wcag (the review panel's filter)
    actions: tuple[str, ...]  # the typed changes allowed for this metric, nothing else
    max_changes: int  # per page
    scope: str  # block: the finding's own block | anchor: a listed block (page-wide finding) | term: a block holding the term | judgement: a listed prose block | heading: a listed heading (also a judgement)
    guidance: str  # one line of what a good fix looks like


def _t(metric_id: str, key: str):
    return THRESHOLDS[metric_id][key]


POLICY: dict[str, MetricPolicy] = {
    # --- text (the model rewrites only the flagged words; the numbers and names must survive) ---
    "T1": MetricPolicy("Reading level is high", "reading", ("replace_text",), 3, "block",
                       f"Rewrite the hardest sentence in shorter, simpler words. Target grade <= {_t('T1', 'max_grade')}."),
    "T2": MetricPolicy("Wording is hard", "reading", ("replace_text",), 3, "block",
                       "Swap the unfamiliar words in one sentence for common ones."),
    "T3": MetricPolicy("Sentence is long", "reading", ("replace_text",), 4, "block",
                       f"Cut the sentence into shorter ones of at most {_t('T3', 'max_words')} words (ideal {_t('T3', 'ideal')})."),
    "T4": MetricPolicy("Sentence chains clauses", "reading", ("replace_text",), 3, "block",
                       f"Split the sentence so each has at most {_t('T4', 'max_conjunctions')} conjunctions."),
    "T5": MetricPolicy("Sentence nests clauses", "reading", ("replace_text",), 2, "judgement",
                       "Rewrite the sentence as shorter ones with at most one subordinate clause each."),
    "T6": MetricPolicy("Passive voice", "reading", ("replace_text",), 3, "block",
                       "Rewrite one of the sentences under 'examples' in active voice. Only when the block says who does the "
                       "action: never invent who did it."),
    "T7": MetricPolicy("Rare words", "reading", ("replace_text",), 3, "block",
                       "Replace the rare words in one sentence with familiar ones; keep names."),
    "T8": MetricPolicy("Abbreviation is never explained", "reading", ("explain_term",), 3, "term",
                       "Give the abbreviation its full expansion as the explanation."),
    "T9": MetricPolicy("Term is not explained", "reading", ("explain_term",), 2, "judgement",
                       "Explain the term in a few plain words."),
    # --- structure and chunking ---
    "S1": MetricPolicy("Paragraph is long", "cognitive", ("split_paragraph", "text_to_list", "split_into_steps"), 3, "block",
                       f"Break it into parts of at most {_t('S1', 'max_words')} words and {_t('S1', 'max_sentences')} sentences, using the same words."),
    "S2": MetricPolicy("Too few headings", "cognitive", ("add_heading_before",), 3, "anchor",
                       f"Add a heading before a block where a new topic starts: about one per {_t('S2', 'words_per_heading')} words."),
    "S3": MetricPolicy("Section has no heading", "cognitive", ("add_section_heading",), 3, "block",
                       "Add a short heading that names what the section is about."),
    "S4": MetricPolicy("Items listed inline", "cognitive", ("text_to_list",), 2, "judgement",
                       "Turn the inline enumeration into a list; keep every item."),
    "S5": MetricPolicy("List is hard to scan", "cognitive", ("split_list", "split_list_item"), 4, "block",
                       f"A list (measured 'items'): split_list into lists under short headings, at most {_t('S5', 'max_items')} "
                       "items each. A list item (measured 'sentences'): split_list_item, one sentence per item, same words."),
    "S6": MetricPolicy("Step packs several actions", "cognitive", ("split_into_steps",), 2, "judgement",
                       "Split into numbered steps with one action each."),
    "S7": MetricPolicy("Heading hides its key word", "cognitive", ("replace_text",), 2, "heading",
                       "Reorder the heading so its key word is in the first two words. Keep the same words where you can."),
    # --- judgement of wording and labels ---
    "J1": MetricPolicy("Headings are too alike", "cognitive", ("replace_text",), 2, "heading",
                       "Rewrite one of the headings so it names what is different about its section."),
    "J2": MetricPolicy("Heading is generic", "cognitive", ("replace_text",), 2, "heading",
                       "Name the topic of the section in at most 8 words."),
    "J3": MetricPolicy("Heading does not match its section", "cognitive", ("replace_text",), 2, "heading",
                       "Name what the section is actually about, in at most 8 words, using words from the section."),
    "J4": MetricPolicy("Page title and main heading differ", "wcag", ("replace_text",), 1, "block",
                       "Rewrite the whole main heading so it uses the key words of the page title given under 'title'. "
                       "Leave it out when the heading describes the page better than the title does."),
    "J5": MetricPolicy("Link text says nothing", "wcag", ("set_link_text",), 4, "block",
                       "Say where the link goes or what it does, in a few words."),
    "J9": MetricPolicy("Menu labels are too alike", "cognitive", ("set_link_text",), 2, "block",
                       "Rename this link so it differs from the other label under 'labels': say what is different about it."),
    "J7": MetricPolicy("Link text points to different pages", "wcag", ("set_link_text",), 4, "block",
                       "Make this link label specific to its destination and distinguish it from the other targets."),
    "J8": MetricPolicy("Link text varies for the same page", "wcag", ("set_link_text",), 4, "block",
                       "Use the clearest label already used for this destination elsewhere in the unit."),
    "J6": MetricPolicy("Link text may not match its destination", "wcag", ("set_link_text",), 4, "block",
                       "Choose a label from allowed_labels only if the destination evidence confirms the link's purpose."),
    "J11": MetricPolicy("Icon has no text", "wcag", ("add_button_label",), 4, "block",
                        "Add a short visible label for what the button does."),
    "J12": MetricPolicy("Alt text is missing or generic", "wcag", ("set_alt_text",), 4, "block",
                        "Describe what the image shows or does, in one short sentence."),
    "J13": MetricPolicy("Terminology differs across pages", "cognitive", ("replace_text",), 4, "block",
                        "Replace exactly the quoted term with the glossary form shown in the finding."),
    "J14": MetricPolicy("Button label is vague", "wcag", ("set_button_label",), 4, "block",
                        "Use a verb plus an object, such as 'Send application'."),
    "J15": MetricPolicy("Unclear reference", "reading", ("replace_text",), 2, "judgement",
                        "Replace 'this', 'it' or 'the above' with what it refers to."),
    # --- navigation ---
    "N4": MetricPolicy("Navigation order differs across pages", "cognitive", ("reorder_navigation",), 1, "block",
                       "Reorder existing items to match the observed order across sampled pages. Keep every item."),
    "N5": MetricPolicy("Help link position differs across pages", "cognitive", ("reorder_navigation",), 1, "block",
                       "Move the help link to target_position. Keep every other navigation item in its relative order."),
    "N8": MetricPolicy("Menu is too large", "cognitive", ("split_list",), 2, "block",
                       f"Cut it into lists under short headings, at most {_t('N8', 'max_links')} links each."),
    "L11": MetricPolicy("Icon has no text next to it", "cognitive", ("add_image_label",), 4, "block",
                        "Add a short label for what the icon means. Only when its file name, alt text or hint makes the "
                        "meaning clear: never guess."),
    # --- layout (CSS only, from the rendered page) ---
    "L1": MetricPolicy("Lines are too long", "reading", ("set_style",), 2, "block",
                       f"Limit the line length to at most {_t('L1', 'max_chars')} characters (ideal 50-75)."),
    "L2": MetricPolicy("Lines are cramped", "reading", ("set_style",), 3, "block",
                       f"Line height at least {_t('L2', 'min_line_height')}; no justified text."),
    "L3": MetricPolicy("Text is small", "reading", ("set_style",), 3, "block",
                       f"Body text at least {_t('L3', 'min_px'):g}px."),
    "L4": MetricPolicy("Target is small", "wcag", ("set_style",), 2, "block",
                       "Make the clickable area at least 24 by 24 pixels."),
    "L12": MetricPolicy("Too many fonts", "reading", ("set_style",), 1, "block",
                        f"Use at most {_t('L12', 'max_font_families')} font families."),
    # --- motion ---
    "M1": MetricPolicy("Media starts by itself", "wcag", ("stop_autoplay",), 2, "block",
                       "Stop autoplay and show the controls."),
}

if NO_LIMITS:
    POLICY = {metric: replace(policy, max_changes=UNLIMITED) for metric, policy in POLICY.items()}

# Metrics the model may raise itself (accessibility_engine.judgement.TEXT_JUDGEMENT), each labelled 'model judgement'.
JUDGEMENT_SCOPES = ("judgement", "heading")
JUDGEMENT_METRICS = tuple(m for m, p in POLICY.items() if p.scope in JUDGEMENT_SCOPES)

# Metrics measured by formula: a fix must lower the number (a sentence rewrite rarely reaches the target outright).
FORMULA_KEYS = {"T1": "flesch_kincaid_grade", "T2": "dale_chall", "T7": "rare_pct", "T6": "passive_sentences"}
# Metrics whose rewrite replaces a whole heading (the heading judgements, and J4 on the main heading).
HEADING_REWRITES = tuple(m for m, p in POLICY.items() if p.scope == "heading") + ("J4",)

# How much a reader notices a change. Selection breaks ties with it (before the PDF's tier), so a page's budget
# goes to changes of structure and labels before it goes to one more reworded sentence.
ACTION_RANK = {
    **dict.fromkeys(("split_into_steps", "text_to_list", "split_list", "split_list_item", "split_paragraph", "reorder_navigation",
                     "add_section_heading", "add_heading_before"), 0),  # structure
    **dict.fromkeys(("set_link_text", "set_button_label", "add_button_label", "add_image_label", "set_alt_text",
                     "explain_term", "stop_autoplay"), 1),  # labels and controls
    "replace_text": 2,  # wording
    "set_style": 3,  # layout
}

# Report-only or unsupported metrics never reach the model.
TIER_ORDER = {"C": 0, "D": 1, "E": 2, "F": 3}
