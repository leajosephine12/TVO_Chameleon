"""What the model returns, and the recommendation the review UI shows.

The model proposes a typed page change (the GenUI spec in dyslexia_engine/app/model/adapted_ui_spec.py) for a metric.
For replace_text the model rewrites only the flagged words. For reorder_navigation it proposes the new order,
and the code records the original links from the page.
"""
from typing import Annotated, Literal, Union, get_args

from app.model.adapted_ui_spec import (
    AddButtonLabel, AddHeadingBefore, AddSectionHeading, ExplainTerm, GroupMenuItems, PlainText, SetAltText,
    AddImageLabel, NavigationOrder, SetButtonLabel, SetLinkText, SetStyle, SplitIntoSteps, SplitList,
    SplitListItem, SplitParagraph,
    StopAutoplay, TextToList,
)
from app.schemas import Recommendation
from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class RewriteText(BaseModel):
    """Replace only `original` (copied exactly from the block) with `value`. The rest of the block is untouched."""

    model_config = ConfigDict(extra="forbid")

    action: Literal["replace_text"] = "replace_text"
    original: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    value: PlainText


ModelChange = Annotated[
    Union[
        RewriteText, SetStyle, TextToList, SplitIntoSteps, AddButtonLabel, GroupMenuItems, SetLinkText,
        SetButtonLabel, SetAltText, AddSectionHeading, SplitParagraph, ExplainTerm, AddHeadingBefore,
        StopAutoplay, SplitList, SplitListItem, AddImageLabel, NavigationOrder,
    ],
    Field(discriminator="action"),
]


# action name -> the class that holds its fields, so the planner can drop keys an action does not have
ACTION_CLASSES = {cls.model_fields["action"].default: cls for cls in get_args(get_args(ModelChange)[0])}


class Proposal(BaseModel):
    """One change the model proposes: which metric it fixes, where, how, and why in one short sentence."""

    metric_id: str
    block_id: str
    rationale: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    severity: Literal["low", "medium", "high"] = "medium"
    change: ModelChange


class A11yRecommendation(Recommendation):
    """The shared Recommendation, plus what the general-accessibility flow needs to preview and apply it.

    The extra fields are optional, so a dyslexia recommendation is still a valid A11yRecommendation.
    """

    title: str | None = None
    category: str | None = None  # reading | cognitive | wcag
    change: dict | None = Field(default=None, description="The typed page change (a GenUI spec change)")
    preview_html: str | None = Field(default=None, description="What replaces the block on the page, built by the renderer")
    preview_css: str | None = Field(default=None, description="CSS declarations for a set_style change")
    more_changes: list[dict] = Field(default_factory=list, description="The same change on other blocks, for a card that covers several (layout fixes)")
    advice: bool = Field(default=False, description="Read-only: something measured that no typed change can fix (advice.py)")
    evidence_type: Literal["page", "crawl"] = "page"
    evidence_websites: list[str] = Field(default_factory=list)
    evidence_pages: list[str] = Field(default_factory=list)
