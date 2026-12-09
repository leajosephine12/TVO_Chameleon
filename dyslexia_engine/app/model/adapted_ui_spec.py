"""TVO_Chameleon/dyslexia_engine/app/model/adapted_ui_spec.py
GenUI spec for call 3: a closed list of safe, typed changes, each aimed at one block_id.

>>> To change the schema, change this file (and the two builders that fill it: adapted_ui.py and adapted_ui_model.py). <<<

    {"changes": [<change>, ...]}      every change has "block_id" and "action"; "action" picks the shape.

Content changes (unchanged from the first placeholder, same JSON shape):
- replace_text:     {"value"}  the new text of the whole block (plain text; the renderer inserts it as text, never as HTML).
- set_style:        {"value"}  CSS declarations, e.g. "line-height: 1.6; font-size: 18px". Only safe properties are allowed.

Structural changes (rebuild the content of ONE block in a fixed, renderer-defined way):
- text_to_list:     {"list_type": "bulleted|numbered", "items": [...], "expected_original"}
- split_into_steps: {"steps": [...], "intro"?, "expected_original"}
- add_button_label: {"label", "placement": "after_icon|below_icon", "expected_original"?}
- group_menu_items: {"groups": [{"label", "item_ids": [...]}, ...]}
- set_link_text:    {"text", "expected_original"}
- set_button_label: {"label", "expected_original"}
- set_alt_text:     {"alt", "expected_original"}
- add_section_heading: {"heading", "level", "expected_original"}
- split_paragraph:   {"parts": [...], "expected_original"}  the same words cut into shorter paragraphs (no rewriting)
- explain_term:      {"term", "explanation", "expected_original"}  wraps the term in <abbr title="..."> (text unchanged)
- add_heading_before: {"heading", "level", "expected_original"}  a heading placed in front of the block
- stop_autoplay:     {}  removes autoplay from a video/audio element and shows its controls
- split_list:        {"groups": [{"label", "item_ids": [...]}, ...], "level"?}  one list becomes several, each under a heading
- split_list_item:   {"items": [...], "expected_original"}  one list item becomes several, same words (no rewriting)
- add_image_label:   {"label"}  a visible text label right after an image or icon that has no text next to it
- reorder_navigation: {"item_ids": [...], "expected_items": [[label, href], ...]}  reorder unchanged links

There is deliberately no way to send HTML, run an arbitrary DOM operation, delete an element or move one.
expected_original is a precondition: the block's text as the backend saw it. If the live text differs
(ignoring whitespace), the renderer skips the change instead of applying it to stale content.
"""
import re
from typing import Annotated, Literal, Union

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints, model_validator

from .guards import MAX_CHANGES, MAX_ITEM_CHARS, MAX_ITEMS, MAX_LABEL_CHARS, lost_facts

ALLOWED_CSS_PROPERTIES = frozenset({
    "font-size", "font-family", "font-weight", "font-style", "line-height", "letter-spacing", "word-spacing",
    "max-width", "margin", "margin-top", "margin-bottom", "padding", "color", "background-color",
    "text-align", "text-decoration", "column-count", "min-width", "min-height",
})
_VALUE = re.compile(r"^[\w\s.,%#()'\"-]+$")
_FORBIDDEN_IN_VALUE = ("url(", "expression", "javascript", "@import", "var(")
# Something that looks like a real tag or comment: "<b>", "</p>", "<img src=x>", "<!-- -->", "<!DOCTYPE html>".
# A lone "<" in prose ("5 <x litres", "x < y and y > z") is just text. The renderer inserts text as text anyway.
_HTML_TAG = re.compile(r"</?[a-zA-Z][^<>]*>|<![a-zA-Z-][^<>]*>")


def parse_css(css: str) -> dict[str, str]:
    """Parse 'prop: value; prop: value' into a dict, or raise ValueError. Unsafe or unknown properties are rejected."""
    declarations: dict[str, str] = {}
    for part in css.split(";"):
        if not part.strip():
            continue
        prop, sep, value = part.partition(":")
        prop, value = prop.strip().lower(), value.strip()
        if not sep or not value:
            raise ValueError(f"'{part.strip()}' is not a CSS declaration like 'line-height: 1.6'.")
        if prop not in ALLOWED_CSS_PROPERTIES:
            raise ValueError(f"CSS property '{prop}' is not allowed (allowed: {', '.join(sorted(ALLOWED_CSS_PROPERTIES))}).")
        if not _VALUE.match(value) or any(bad in value.lower() for bad in _FORBIDDEN_IN_VALUE):
            raise ValueError(f"CSS value '{value}' for '{prop}' is not allowed.")
        declarations[prop] = value
    if not declarations:
        raise ValueError("No CSS declarations found.")
    return declarations


def format_css(declarations: dict[str, str]) -> str:
    return "; ".join(f"{p}: {v}" for p, v in declarations.items())


def _plain(text: str) -> str:
    if _HTML_TAG.search(text):
        raise ValueError("must be plain text, not HTML.")
    return text


def _not_page(block_id: str) -> str:
    if block_id == "page":
        raise ValueError("structural changes need a real block_id, not 'page'.")
    return block_id


# Stripped, non-empty, plain text.
PlainText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_ITEM_CHARS), AfterValidator(_plain)]
# A short one-line label (no line breaks).
Label = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_LABEL_CHARS, pattern=r"^[^\r\n]+$"),
    AfterValidator(_plain),
]
# Renderer ids are generated as '<tag>-<document-order>', for example 'p-4' / 'li-12'.
# Keep this CSS-selector-safe; 'page' is the one special target and is valid only for set_style.
BlockId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]*-\d+$")]
StyleTargetId = Annotated[str, StringConstraints(pattern=r"^(?:page|[a-z][a-z0-9]*-\d+)$")]
TargetId = Annotated[BlockId, AfterValidator(_not_page)]
Original = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Structural(BaseModel):
    model_config = ConfigDict(extra="forbid")  # only the fields of the chosen action


class ReplaceText(BaseModel):
    block_id: TargetId
    action: Literal["replace_text"] = "replace_text"
    value: str

    @model_validator(mode="after")
    def _check_value(self) -> "ReplaceText":
        if not self.value.strip():
            raise ValueError("replace_text needs a non-empty value.")
        if self.block_id == "page":
            raise ValueError("replace_text cannot target 'page'; it needs a real block_id.")
        if _HTML_TAG.search(self.value):
            raise ValueError("replace_text value must be plain text, not HTML.")
        return self


class SetStyle(BaseModel):
    block_id: StyleTargetId
    action: Literal["set_style"] = "set_style"
    value: str

    @model_validator(mode="after")
    def _check_value(self) -> "SetStyle":
        self.value = format_css(parse_css(self.value))
        return self


class TextToList(_Structural):
    """Show the block's content as a list. The renderer puts each item in as text."""

    block_id: TargetId
    action: Literal["text_to_list"] = "text_to_list"
    list_type: Literal["bulleted", "numbered"]
    items: list[PlainText] = Field(min_length=2, max_length=MAX_ITEMS)
    expected_original: Original

    @model_validator(mode="after")
    def _preserve_facts(self) -> "TextToList":
        missing = lost_facts(self.expected_original, " ".join(self.items))
        if missing:
            raise ValueError(f"list items lost facts from expected_original: {', '.join(missing)}.")
        return self


class SplitIntoSteps(_Structural):
    """Show the block's content as numbered steps, with an optional plain-text line before them."""

    block_id: TargetId
    action: Literal["split_into_steps"] = "split_into_steps"
    steps: list[PlainText] = Field(min_length=2, max_length=MAX_ITEMS)
    intro: PlainText | None = None
    expected_original: Original

    @model_validator(mode="after")
    def _preserve_facts(self) -> "SplitIntoSteps":
        rewritten = " ".join([self.intro or "", *self.steps])
        missing = lost_facts(self.expected_original, rewritten)
        if missing:
            raise ValueError(f"steps lost facts from expected_original: {', '.join(missing)}.")
        return self


class AddButtonLabel(_Structural):
    """Add a visible text label next to an icon-only button. The button and what it does are unchanged."""

    block_id: TargetId
    action: Literal["add_button_label"] = "add_button_label"
    label: Label
    placement: Literal["after_icon", "below_icon"] = "after_icon"
    expected_original: Original | None = None


class SetLinkText(_Structural):
    """Replace only an anchor's visible text; href and other attributes are preserved."""

    block_id: TargetId
    action: Literal["set_link_text"] = "set_link_text"
    text: Label
    expected_original: Original


class SetButtonLabel(_Structural):
    """Replace a vague visible button label and its accessible name."""

    block_id: TargetId
    action: Literal["set_button_label"] = "set_button_label"
    label: Label
    expected_original: Original


class SetAltText(_Structural):
    """Replace an image's alt attribute. Empty expected_original supports missing alt text."""

    block_id: TargetId
    action: Literal["set_alt_text"] = "set_alt_text"
    alt: PlainText
    expected_original: str = Field(max_length=MAX_ITEM_CHARS)


class AddSectionHeading(_Structural):
    """Insert a heading as the first child of a section/article that has none."""

    block_id: TargetId
    action: Literal["add_section_heading"] = "add_section_heading"
    heading: Label
    level: Literal[2, 3, 4, 5, 6] = 2
    expected_original: Original


MAX_PARTS = 8
MAX_EXPLANATION_CHARS = 200


class SplitParagraph(_Structural):
    """Cut one paragraph into several shorter ones. The words are not changed, only where the paragraph breaks."""

    block_id: TargetId
    action: Literal["split_paragraph"] = "split_paragraph"
    parts: list[PlainText] = Field(min_length=2, max_length=MAX_PARTS)
    expected_original: Original

    @model_validator(mode="after")
    def _same_words(self) -> "SplitParagraph":
        if " ".join(" ".join(self.parts).split()) != " ".join(self.expected_original.split()):
            raise ValueError("the parts must contain exactly the words of expected_original, in order, with nothing added or removed.")
        return self


class ExplainTerm(_Structural):
    """Mark a term or abbreviation so its explanation shows on hover and to screen readers. The visible text is unchanged."""

    block_id: TargetId
    action: Literal["explain_term"] = "explain_term"
    term: Label
    explanation: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_EXPLANATION_CHARS, pattern=r"^[^\r\n]+$"),
        AfterValidator(_plain),
    ]
    expected_original: Original


class AddHeadingBefore(_Structural):
    """Insert a heading in front of a block, to break up a long run of content."""

    block_id: TargetId
    action: Literal["add_heading_before"] = "add_heading_before"
    heading: Label
    level: Literal[2, 3, 4, 5, 6] = 2
    expected_original: Original


class StopAutoplay(_Structural):
    """Stop a video or audio element from starting by itself and give it visible controls."""

    block_id: TargetId
    action: Literal["stop_autoplay"] = "stop_autoplay"


class MenuGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Label
    item_ids: list[TargetId] = Field(min_length=1, max_length=MAX_ITEMS)


class GroupMenuItems(_Structural):
    """Add group headings inside a menu. Items are never moved, reordered or removed:
    all groups' item_ids, in order, must equal the menu's current items, or the renderer skips the change."""

    block_id: TargetId
    action: Literal["group_menu_items"] = "group_menu_items"
    groups: list[MenuGroup] = Field(min_length=2, max_length=MAX_ITEMS)

    @model_validator(mode="after")
    def _check_items(self) -> "GroupMenuItems":
        ids = [i for g in self.groups for i in g.item_ids]
        if len(ids) != len(set(ids)):
            raise ValueError("each menu item may appear in only one group, once.")
        if self.block_id in ids:
            raise ValueError("the menu itself cannot be one of its items.")
        return self


class SplitList(_Structural):
    """Cut a long list into several shorter lists, each under its own heading. Items keep their order and their text:
    all groups' item_ids, in order, must equal the list's current items, or the renderer skips the change."""

    block_id: TargetId
    action: Literal["split_list"] = "split_list"
    groups: list[MenuGroup] = Field(min_length=2, max_length=MAX_ITEMS)
    level: Literal[2, 3, 4, 5, 6] = 3

    @model_validator(mode="after")
    def _check_items(self) -> "SplitList":
        ids = [i for g in self.groups for i in g.item_ids]
        if len(ids) != len(set(ids)):
            raise ValueError("each list item may appear in only one group, once.")
        if self.block_id in ids:
            raise ValueError("the list itself cannot be one of its items.")
        return self


class SplitListItem(_Structural):
    """Cut one list item that holds several sentences into several items. The words are not changed."""

    block_id: TargetId
    action: Literal["split_list_item"] = "split_list_item"
    items: list[PlainText] = Field(min_length=2, max_length=MAX_PARTS)
    expected_original: Original

    @model_validator(mode="after")
    def _same_words(self) -> "SplitListItem":
        if " ".join(" ".join(self.items).split()) != " ".join(self.expected_original.split()):
            raise ValueError("the items must contain exactly the words of expected_original, in order, with nothing added or removed.")
        return self


class AddImageLabel(_Structural):
    """Put a visible text label right after an image or icon that has no text next to it. The image is unchanged."""

    block_id: TargetId
    action: Literal["add_image_label"] = "add_image_label"
    label: Label


class NavigationOrder(_Structural):
    """The order proposed by the model for the existing navigation items."""

    block_id: TargetId
    action: Literal["reorder_navigation"] = "reorder_navigation"
    item_ids: list[BlockId] = Field(min_length=2, max_length=MAX_ITEMS)


class ReorderNavigation(NavigationOrder):
    """Reorder links only if their original labels, targets and order still match."""

    expected_items: list[tuple[str, str | None]] = Field(min_length=2, max_length=MAX_ITEMS)


Change = Annotated[
    Union[
        ReplaceText, SetStyle, TextToList, SplitIntoSteps, AddButtonLabel, GroupMenuItems,
        SetLinkText, SetButtonLabel, SetAltText, AddSectionHeading,
        SplitParagraph, ExplainTerm, AddHeadingBefore, StopAutoplay, SplitList, SplitListItem, AddImageLabel, ReorderNavigation,
    ],
    Field(discriminator="action"),
]
CONTENT_ACTIONS = ("replace_text", "set_style")
STRUCTURAL_ACTIONS = (
    "text_to_list", "split_into_steps", "add_button_label", "group_menu_items",
    "set_link_text", "set_button_label", "set_alt_text", "add_section_heading",
    "split_paragraph", "explain_term", "add_heading_before", "stop_autoplay", "split_list",
    "split_list_item", "add_image_label", "reorder_navigation",
)


class AdaptedUISpec(BaseModel):
    changes: list[Change] = Field(max_length=MAX_CHANGES)

    @model_validator(mode="after")
    def _check_block_combinations(self) -> "AdaptedUISpec":
        """Allow one content/structural rebuild plus one style change per block."""
        content_by_block: dict[str, str] = {}
        style_blocks: set[str] = set()
        for change in self.changes:
            if change.action == "set_style":
                if change.block_id in style_blocks:
                    raise ValueError(f"block '{change.block_id}' has more than one set_style change; merge their declarations.")
                style_blocks.add(change.block_id)
                continue
            previous = content_by_block.get(change.block_id)
            if previous is not None:
                raise ValueError(
                    f"block '{change.block_id}' has both '{previous}' and '{change.action}'; "
                    "combine its feedback into one content/structural change."
                )
            content_by_block[change.block_id] = change.action
        return self


class SkippedRecommendation(BaseModel):
    id: str
    reason: str


class AdaptedUIResult(BaseModel):
    """The spec, plus accepted recommendations that could not be turned into a change (so nothing disappears silently)."""

    spec: AdaptedUISpec
    skipped: list[SkippedRecommendation] = []
