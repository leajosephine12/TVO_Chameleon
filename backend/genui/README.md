# genui: general accessibility, with the model deciding the changes

Code measures the page. The model decides how the page should change. Code checks every proposal, then applies it.
Nothing about wording, headings, labels, lists or styles is hardcoded: those come from the model.

## The flow

```
page HTML
  -> measure.py       the accessibility engine's findings (T, S, J, N, M metrics; L metrics when the page was rendered)
  -> crawl.py         bounded same-origin sample for the seven Tier E metrics
  -> context.py       pick the findings the model may act on, and quote the blocks it needs
  -> prompt.py        one prompt, listing only the metrics and typed changes that are on this page
  -> planner.py       ONE model call: {"proposals": [ {metric_id, block_id, rationale, severity, change} ]}
  -> guardrails.py    every proposal runs through the checks below; failures are dropped and reported
  -> select()         page budget and no-overlap rule
  -> preview.py       the renderer builds what each change looks like on the page
  -> recommend.py     Recommendation objects for the review UI (status "pending")
  -> advice.py        read-only cards for findings no change can fix (no model)
  -> vision.py        read-only cards from the screenshot (a second model call, only with A11Y_VISION=1)
reviewer accepts or denies
  -> service.apply_general   the accepted typed changes, applied by the renderer
```

The Recommendation is the team's shared object plus optional GenUI fields: `title`, `category`, `change`, preview
HTML/CSS, `evidence_type`, and `evidence_websites`. A dyslexia recommendation is still a valid one.

## What code decides without the model

Text size (L3), line spacing, paragraph spacing and justified text (L2) and line length (L1): the fix is the threshold itself, so
`computed.py` writes the CSS. These go through the same guardrails and apply path and are still returned when the
model step fails. Blocks that need the same CSS share one card (`change` for the first block, `more_changes` for the
rest), so a page with forty cramped paragraphs gets one layout card, listed after the model's changes.

## What the model can change

The model answers with a **typed change**: a closed list defined in
`dyslexia_engine/app/model/adapted_ui_spec.py`. There is no way to send HTML, delete or move an element, or run a script.

| Change | What it does |
|---|---|
| `replace_text` | Rewrites only the flagged words; the rest of the block is untouched |
| `split_paragraph` | Same words, cut into shorter paragraphs |
| `text_to_list`, `split_into_steps` | Turn text into a list or numbered steps |
| `split_list` | One long list becomes several lists under headings |
| `split_list_item` | One list item with several sentences becomes several items, same words |
| `add_image_label` | A visible label after an icon that has no text next to it |
| `reorder_navigation` | Reorder existing links in one flat navigation landmark |
| `add_section_heading`, `add_heading_before` | Put a heading where one is missing |
| `set_link_text`, `set_button_label`, `add_button_label`, `set_alt_text` | Specific labels and descriptions |
| `explain_term` | Wrap a term in `<abbr title="...">` (visible text unchanged) |
| `stop_autoplay` | Remove autoplay and show the controls |
| `set_style` | A short list of safe CSS properties, with checked values |

## Metrics covered

`policy.py` is the one table that says which metric may be fixed with which change, where, and how many times.
Thresholds always come from `accessibility_engine` (the metrics PDF), never from this package.

- **Measured by code, fixed with a typed change:** T1 T2 T3 T4 T6 T7 T8, S1 S2 S3 S5, J4 J5 J9 J11 J12 J14, N8,
  L1 L2 L3 L4 L11 L12, M1
- **Judged by the model itself** (no code finding; labelled "model judgement"): T5 T9 S4 S6 J15 in prose, and
  S7 J1 J2 J3 on headings (each heading is shown with the start of its section)
- **Advice only** (`advice: true`, no `change`, nothing is applied): N1 N2 N3 N6 N7 L6 M2 and a menu nested too deep
  (N8) from code; J10 N11 L5 from the screenshot. These need navigation, layout or artwork the page does not have.
  N1 N2 N3 N6 N7 are about the site around the page, so they are not shown for a captured lesson frame
  (a URL under `/frames/`), which has no site around it.
- **Not covered:** L7 to L10, T10, N10.

`docs/metrics-map.md` has the status of every metric and what is only partly done.

- **Crawl:** J6, J7 and J8 can suggest link labels. J13 can propose a glossary substitution.
  N4 and N5 can reorder a flat navigation. N9 and findings without enough evidence for an edit are report-only.

## Crawl metrics

The Capture review automatically includes cross-page suggestions when the Capture has an allowed source URL.
It reuses saved General and Dyslexia results and fills a separate crawl cache only if needed. The UI calls
`POST /analyze_general` with `crawl_only: true`, the public `crawl_url`, and `crawl_snapshot_path` for that step.
This request skips browser rendering, single-page model suggestions, and Advice. **Recheck page** refreshes all results
for the Capture. Saved links use `data-orig-href` when the capture replaced them with `#`.
The HTTP API uses the Capture service's `ALLOWED_HOSTS` (default `tvolearn.com`) for primary hosts. An
embedded source must match the saved learning-activity frame and a host in `EMBED_HOSTS` or
`tvopublishing.com`. If the services are deployed separately, give the backend read access to the
same snapshot directory using `DATA_DIR` and the same host settings. Direct library callers can opt
in with `crawl=True` and an absolute public seed URL.

```python
result = analyze_general(html, url="https://example.org/unit/page", crawl=True)
```

`crawl.py` follows unique links breadth-first on the same scheme, host, and port. Direct links are tried
before deeper links. At each page, links within the main content are tried before surrounding navigation.
It samples at most six pages total (including the supplied page), uses a five-second timeout and a one-megabyte
response limit, accepts HTML only, does not follow redirects, sends no cookies or credentials, and rejects hosts
that resolve to non-public IP addresses. External links, static assets, and failed fetches are excluded; fetch
failures appear in `result["crawl"]["warnings"]`.

| Metric | Comparison and validation |
| --- | --- |
| J6 | Compare the link label with the fetched destination title and H1 using binary word-vector cosine similarity, excluding common words. The PDF's 0.3 threshold is provisional until calibrated on TVO examples. A proposed label must be a short title or H1 actually observed on the destination. |
| J7 | Compare the destinations that use the same normalized label. |
| J8 | Compare labels for the same destination. The seed can use the unique most common label. A tie stays report-only. |
| J13 | Compare whole-word occurrences from the explicit `UNIT_TERMS` glossary in visible prose. A proposal can replace only the observed alias with the canonical term, and a sampled peer must use that term. Extend the glossary with reviewed curriculum equivalents. |
| N4 | Compare the DOM order of shared links in the first comparable navigation landmark. |
| N5 | Compare the help/contact link's landmark and one-based link position. A proposal can move only the help item within the same flat primary navigation to the unique most common peer position. Ambiguous matches and moves between landmarks stay report-only. |
| N9 | Use the Capture source as the entry page. Report top-level navigation item counts for direct links and lists, plus the shortest observed paths through sampled HTML links. Complex navigation can have an unknown item count. There is no pass/fail click limit. |

The model proposes typed `set_link_text`, `replace_text`, or `reorder_navigation` changes. The guardrails apply
each proposal to a copy of the seed and measure it again against the same sampled pages. Navigation changes
keep every existing item and must reduce mismatches without worsening other guarded metrics. The backend records
the original order, labels, and targets. The backend renderer and browser preview skip the reorder if these
no longer match the page. The reviewer can
approve the resulting preview in the app or apply accepted recommendations through `POST /adapted_general`.
Related pages serve as evidence. The analysis response includes crawl warnings and sampled URLs.
Recommendations carry `evidence_type="crawl"`, `evidence_websites`, and `evidence_pages`.
General suggestions stay in one review list. Identical proposed patches share a card, and an overlapping
cross-page replacement yields to the existing page suggestion. Relevant URLs appear under **Related page
sources** on that suggestion. Report-only findings, including N9, are grouped in a collapsed disclosure
below the suggestions.

The report includes N9 paths and observations that did not yield an edit. Crawl findings enter the model
context only when the run opts into crawl and the finding is actionable.

## The guardrails

A proposal reaches a reviewer only if it passes all of these. They live in `guardrails.py`, one function each,
and every one has a test in `backend/tests/` that fails when the check is removed.

| # | Check | What it enforces |
|---|---|---|
| 1 | known_metric | The metric was measured on this page, or is a registered judgement metric |
| 2 | action_allowed | The typed change is one the policy allows for that metric |
| 3 | scope | It is aimed at the finding's own block (or a listed block for page-wide findings) |
| 4 | quotes_exact | Quoted text is copied exactly from the live block |
| 5 | facts_preserved | No number or name is lost or invented, no content dropped |
| 6 | rewrite_size | A rewrite is not a deletion, T3/T4 rewrite the flagged sentence, and a heading rewrite replaces the whole heading with a specific one of at most 8 words |
| 7 | label_quality | Link text, button labels, alt text and headings are specific and not on the stoplists |
| 8 | css_policy | CSS values sit inside the metric's threshold, only the metric's properties |
| 9 | rationale_numbers | Numbers in the rationale are copied from the findings |
| 10 | applies_cleanly | The renderer can apply it to the live page without skipping |
| 11 | improves_metric | The page is measured again with the same code: the finding is gone, or its score is lower |
| 12 | no_regression | Measured again: no other metric gets worse |
| 13 | plain_text_only | (schema) No HTML, closed action list, closed CSS list |
| 14 | budget | At most `A11Y_MAX_CHANGES` changes per page, and the policy's limit per metric. One change of each metric before a second of any; then by the model's severity, then structure before labels before wording before CSS (`ACTION_RANK` in `policy.py`), then the PDF's tier |
| 15 | no_overlap | No two changes on the same block, or on a block and its parent |

The evidence line on each card is built from the finding (metric, what was measured, the limit, the named source),
never written by the model, so it cannot cite something that was not measured.

If every proposal fails, the model is told why and asked again (`MODEL_MAX_RETRIES`). A proposal that fails is
reported in `guardrails.rejected` of the `/analyze_general` response with its reasons.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `MODEL_MOCK`, `MODEL_BASE_URL`, `MODEL_NAME`, `MODEL_API_KEY` | | Same model settings as the rest of the backend |
| `A11Y_NO_LIMITS` | (off) | Set to 1 to lift every limit below and the per-metric limits, to see everything a page could get. Slow, and costly with a paid model |
| `A11Y_MAX_CHANGES` | 12 | Most changes proposed for one page |
| `A11Y_MAX_FINDINGS` | 20 | Most findings shown to the model |
| `A11Y_JUDGEMENT` | 1 | Set to 0 to skip the model's own judgement checks (shorter prompt, faster) |
| `A11Y_JUDGEMENT_BLOCKS` | 12 | Most prose blocks shown for judgement checks |
| `A11Y_VISION` | (off) | Set to 1 to send the screenshot to the model for J10 N11 L5. Needs a model that takes images and a rendered page |

With `MODEL_MOCK=1` a rule-based stand-in (`standin.py`) answers in place of a model, so tests, CI and a demo without
a model run the same pipeline, guardrails included. It is not the product.

## Use it

```python
from genui import analyze_general, apply_general

result = analyze_general(html)               # page-only analysis; crawl is opt-in
result = analyze_general(html, url=url, crawl=True)  # includes the bounded crawl report
adapted = apply_general(html, accepted)      # {"adapted_html", "applied", "skipped", "skipped_reasons"}
```

Tests: `cd backend && MODEL_MOCK=1 uv run pytest tests`.

## Limits

- Advice cards and the screenshot judgements skip the guardrails: they change nothing, so there is nothing to
  apply or measure again. Their title and advice come from code; only a screenshot observation is the model's words.
- Layout metrics (L1 to L4, L6, L12) need the rendered page (`render: true`, Playwright). CSS is checked against the
  threshold, not measured again, because there is no browser in the loop.
- The re-measure gate uses the same heuristics as the metrics (sentence splitting, conjunction list), so a fix is
  judged by the same rules that found the problem.
- Formula metrics (T1, T2, T7) must improve; they are not required to reach the target in one sentence.
- Meaning is protected by numbers, names and word coverage, not by understanding. A reviewer still approves each change.
