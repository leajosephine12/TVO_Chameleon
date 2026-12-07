# Metrics → implementation map

Source: `docs/metrics.pdf` (TVO Chameleon Metrics — Beyond WCAG 2.0 AA).
The crawl implementation status is in Bucket 3. Other implementation details are under "Status and next steps".

## The split

Every metric lands in exactly one of four buckets. Only bucket 1 (and the
code half of hybrids) goes into the MCP server; buckets 3–4 go into the
model prompt instead.

1. **CODE** — deterministic, no AI. Implemented as logic inside the existing
   MCP tools. These findings are *facts* the model receives as input.
2. **CODE+NLP** — deterministic but needs a local NLP model (spaCy parser,
   sentence embeddings). Still no LLM judgement; add after bucket 1 works.
3. **CRAWL** — needs multiple pages of the unit. The GenUI library has an
   bounded same-origin crawl for J6–J8, J13, N4, N5 and N9.
   Semantic or underspecified metrics stay deferred; see `backend/genui/README.md`.
4. **MODEL** — real judgement. These are *not* coded. They become
   instructions in the backend's model-call prompts ("check whether each
   heading matches its section content"), optionally with code-extracted
   candidates attached.

## How findings reach the model

Already wired in the architecture — no new interface needed:

```
fetch_page ──> blocks ──────────────┐
analyze_text(blocks) ──> findings ──┤──> model call #1 (text recommendations)
structure_checks(url) ─> findings ──┤
run_axe(url) ──────────> violations ┤──> model call #2 (layout recommendations, + screenshot)
layout_metrics(url) ───> metrics ───┘
```

Each code finding carries `metric_id` (e.g. `"T3"`), the measured value, the
threshold, and the source citation from the PDF — so the model can copy them
straight into the recommendation contract's `rationale` and `evidence`
fields instead of inventing numbers. The system prompt tells the model:
*ground every recommendation in a finding; do not re-derive metrics.*

## Tool mapping (bucket 1 — implement in MCP server)

One new tool: `structure_checks(url)` — DOM-only checks (BeautifulSoup, no
browser). Everything else fits the existing four tools.

### `analyze_text(blocks)` — textstat + word lists, prose blocks only
| ID | Metric | How |
|---|---|---|
| T1 | Flesch-Kincaid grade | `textstat.flesch_kincaid_grade` per prose block; flag if differs from T2 by >2 grades |
| T2 | Dale-Chall / Spache | `textstat.dale_chall_readability_score` / `textstat.spache_readability` |
| T3 | Sentence length | sentence split, word count; flag >25 |
| T4 | Conjunctions per sentence | token match against conjunction list; flag >2 |
| T6 | Passive voice | be-verb + past-participle regex heuristic; report-only |
| T7 | Rare words | % tokens outside Dale-Chall 3000 list, proper nouns excluded (capitalised mid-sentence heuristic); flag >10% |
| S1 | Paragraph length | per block: flag >50 words or >5 sentences |

Prose-block filter: T-metrics run only on paragraph blocks — `fetch_page`
must tag each block with its element type so nav/list/table/heading blocks
are excluded (the PDF requires this for T1).

### `structure_checks(url)` — NEW tool, static DOM
| ID | Metric | How |
|---|---|---|
| S2 | Heading density | headings vs words; flag <1 per ~200 words |
| S3 | Section headings present | content section (e.g. `section`, long text run) without heading |
| S5 | List length | `ol/ul` with >7 `li`; `li` with >1 sentence |
| T8 | Unexplained abbreviations | all-caps token with no `<abbr>`, no parenthesised expansion at first use |
| J5 | Generic link text | link text in stoplist ('click here', 'more', 'here', 'read more') |
| J11 | Icon without text label | `a`/`button` whose only content is `img`/`svg` |
| J14 | Vague button label | stoplist half only ('Submit', 'OK', 'Go'); verb+object check stays bucket 4 |
| J12 | Alt text quality | heuristic half: alt empty / equals filename / 'image' / 'picture' |
| N1 | Location cue | `aria-current` or highlighted nav item present |
| N2 | Breadcrumb | `nav`+`ol`+`aria-current` present when URL depth >=3 |
| N3 | Multiple ways | count of {nav, search box, sitemap link, related links, ToC} >= 2 |
| N6 | Single navigation system | >1 primary nav landmark |
| N7 | In-site Back/Home | home link present on page |
| N8 | Dropdown depth/size | nested menu depth <=2, <=6 links per dropdown (static part) |
| L11 | Icons paired with text | `img`/`svg` without adjacent text sibling |
| M1 | Autoplay | `video[autoplay]`/`audio[autoplay]` without visible pause control (detection half) |
| M2 | Carousel | carousel markup heuristic: >5 slides, auto-advance attribute (detection half) |

### `layout_metrics(url)` — Playwright + `getComputedStyle`
| ID | Metric | How |
|---|---|---|
| L1 | Line length | rendered chars per line on prose elements; flag >80 |
| L2 | Line height / spacing / justify | computed `line-height` >=1.5, paragraph margin >=1.5x, `text-align: justify` flag |
| L3 | Body font size | computed `font-size` >=16px (>=18.7px target for younger children) |
| L6 | Reflow | set viewport 320px, detect horizontal scroll |
| L7 | Visual consistency | **Deferred, not implemented.** computed-style variance across same-role elements (all h2, buttons, links) |
| L8 | Visual density | **Deferred, not implemented.** interactive elements per viewport, text:whitespace ratio; report-only |
| L9/L10 | Fold checks | **Deferred, not implemented.** bounding boxes vs first viewport: links above fold, content visibly continues below (measurement half) |
| L12 | Fonts / colours | distinct font-families (flag >2) and colour count |

### `run_axe(url)` — axe-core, same Playwright session
| ID | Metric | How |
|---|---|---|
| — | WCAG baseline | default axe ruleset, as already planned |
| L4 | Target size | enable axe `target-size` rule (disabled by default — PDF notes this) |

**Dependency consequence:** `analyze_text` and `structure_checks` need no
browser (textstat, word lists, BeautifulSoup). `fetch_page`, `layout_metrics`,
`run_axe` share one Playwright instance — one render serves blocks,
screenshot, computed styles, and axe injection.

## Bucket 2 — CODE+NLP (deterministic, add later)

Not built this way. T5, S7 and J1 to J3 are judged by the model, and J4 and J9 are measured with word overlap;
see "Status and next steps".

| ID | Metric | Needs |
|---|---|---|
| T5 | Nested/subordinate clauses | spaCy dependency parse; flag >=2 subordinate clauses |
| S7 | Front-loaded headings | POS tagging: key noun within first two words |
| J1 | Headings too similar | sentence-embedding cosine >0.8 or >=60% shared lemmas |
| J2 | Generic heading | stoplist (code now) + similarity to own section <0.3 |
| J3 | Heading vs section content | similarity <0.3 |
| J4 | Title vs h1 | similarity <0.5 |
| J9 | Nav labels too similar | pairwise cosine >0.8 |

These bolt onto `analyze_text`/`structure_checks` behind the same finding
format; a small local embedding model keeps them deterministic and cheap.

## Bucket 3 — CRAWL

`backend/genui/crawl.py` starts with the analyzed page and samples up to five
unique, same-origin HTML pages, breadth-first over their links. The page selection is
bounded; crawled pages inform recommendations but are never modified.

| ID | Status | Measurement / action |
|---|---|---|
| J7 | Implemented | Exact repeated link label with multiple destinations; the model may propose a typed `set_link_text` change on the analyzed page. |
| J8 | Implemented | Report inconsistent labels for a shared destination. The model may propose `set_link_text` when the seed differs from the unique most-common label. Other inconsistencies are report-only. |
| N4 | Implemented for flat navigation | Compare the DOM order of shared links in the first comparable navigation landmark. The model may propose `reorder_navigation` when the seed navigation is flat. Complex markup remains report-only. |
| J6 | Implemented, calibration pending | Compare the link label to the sampled destination title or H1 using binary word-vector cosine similarity. A proposal can use a short observed heading. |
| J13 | Implemented with a glossary | Compare explicit glossary aliases in seed prose with the canonical term found on related pages. |
| N5 | Implemented for flat navigation | Compare the help link's semantic landmark and ordinal. Move only the help item within the same flat landmark when sampled peers agree. Other differences are report-only. |
| N9 | Report-only | Count top-level navigation items and report observed click depth from the Capture source through sampled links. |

The review UI automatically requests missing crawl results for Captures with a source URL.
The API uses `crawl_url` and `crawl_only: true` for an incremental check. Library callers can
use `analyze_general(..., crawl=True)`. It stays on the same scheme/host/port,
is capped at six pages including the seed, and uses bounded HTML-only
requests. Crawl findings retain the metric source, sampled page URLs and website
origins. Recommendations are marked as crawl evidence and can change only the seed.

## Bucket 4 — MODEL judgement (prompt instructions, never coded)

T9 (jargon needing definition — code supplies word-list candidates), T10
(overall reading level verdict), S4 (inline enumeration should be a list),
S6 (one action per step), J10 (icon relates to label — vision call), J12/J14
judgement halves, J15 (ambiguous references), N10 (search spellcheck
quality), N11 (primary action identifiable — vision call), M2 judgement
half, L5 (non-text contrast — PDF: 0% automated), L9 ("key" links is a
judgement).

T10 and N10 are left out on purpose and L9 is deferred; see "Status and next steps" for the reasons.

## Shared conventions (when implementing)

- **One finding schema everywhere:**
  `{metric_id, block_id|selector, measured, threshold, source, detail}` —
  slots directly into the recommendation contract's `rationale`/`evidence`.
- **One `THRESHOLDS` dict** in the MCP server, keyed by metric ID. The PDF's
  "Calibrate? = Yes" rows (T5, T7, T9, S4, S6, J1–J3, J9, J12–J15, N11, L12)
  are exactly the values teachers/testers will want to tune — never inline
  these numbers.
- **Tier (C/D/E/F) rides along** on each finding so the UI can prioritise.

## Status and next steps

The table records the implemented General and cross-page checks.
Of the 57 metrics in this map:

| Status | Count | Metrics |
|---|---|---|
| Measured by code, fix shown in the General tab | 25 | T1 T2 T3 T4 T6 T7 T8, S1 S2 S3 S5, J4 J5 J9 J11 J12 J14, N8, L1 L2 L3 L4 L11 L12, M1 |
| Judged by the model, fix shown in the General tab | 9 | T5 T9, S4 S6 S7, J1 J2 J3 J15 |
| Measured by code, shown as an advice card (nothing changes on the page) | 7 | N1 N2 N3 N6 N7, L6, M2 |
| Judged by the model from the screenshot, shown as an advice card (only with `A11Y_VISION=1`) | 3 | J10 N11 L5 |
| Measured by the bounded crawl | 7 | J6 J7 J8 J13 N4 N5 N9 |
| Not implemented | 6 | L7 L8 L9 L10 (deferred); T10 N10 (left out) |

**Fix or advice.** A metric gets a fix when one of the typed page changes can repair it, and an advice card when
nothing on this page can: the fix would need navigation that does not exist (N1 N2 N3 N6 N7), a new layout (L6),
fewer slides (M2), or a redrawn icon or a different visual design (J10 N11 L5). An advice card says what was found
and what the page's author can do; the reviewer notes or dismisses it. The five navigation ones are skipped for a
captured lesson frame: the lesson is captured without the site's menu, breadcrumb and search, so they would describe
the capture and not the site. Advice is built in `backend/genui/advice.py`
and `vision.py`; fixes follow `backend/genui/policy.py`.

**Bucket 2 without language tools.** T5, S7 and J1 to J3 are judged by the model in the same call as the other
judgements, so no parser or embedding model was added. J4 and J9 are measured by code with word overlap in place
of the PDF's sentence embeddings.

### What is only partly done

| Metric | What is missing |
|---|---|
| T6 | The detector is a rough pattern (a form of "be" plus a past participle). The model is told to skip a sentence that never says who does the action. |
| J4 | The fix rewrites the main heading, never the `<title>`. Word overlap misses synonyms. |
| J9 | Word overlap with the 0.8 limit rarely fires. Calibrate it on real menus. |
| J12 J14 | Only the stoplist half: the model is not asked to judge alt text or button labels that pass the stoplist. |
| S5 | A list item that contains a link or bold text is not split, to keep its markup. |
| N8 | A menu with too many links is fixed; a menu nested too deep is advice. |
| L2 | The PDF's paragraph spacing (1.5 times the line height) flags most pages. `min_paragraph_spacing` may need calibrating. |
| L4 | The model picks `min-width`, `min-height` or `padding`; only `padding` works on a link inside text. |
| L11 | The model cannot see the icon. It works from the file name, alt text and class names, and is told to skip when unsure. |
| L12 | The fix sets one font on `body`, which blocks with their own font ignore. The colour count is reported, with no limit. |
| J10 N11 L5 | Off by default. No card points at an element, and a decision may not survive a new analysis, because the model words its observation differently each time. |

L1, L2 and L3 are fixed by code (`backend/genui/computed.py`). Every other fix is written by the model, so it needs
a real model: the `MODEL_MOCK=1` stand-in covers only simple cases.

### Next steps, in order

1. **Run it against a real model.** Everything on this branch was tested with the stand-in and with fixed fake
   replies. The nine judgement metrics, T6, J4, L4, L11 and L12 have never been seen with real model output.
   Check the suggestions on a few captured lessons and tune the wording in `accessibility_metrics/judgement.py`
   and the `guidance` lines in `policy.py`.
2. **Try the screenshot judgements.** Set `A11Y_VISION=1` with a model that takes images. A full-page screenshot
   of a long lesson may be larger than the model accepts; crop or tile it in `vision.py` if so. The client does
   not show `vision_error` yet.
3. **Calibrate the limits reviewers complain about.** Likely first: L2 paragraph spacing, the J4 and J9
   similarity limits, and the cap of three advice cards per metric (`MAX_PER_METRIC` in `advice.py`).
4. **Calibrate the bounded crawl.** Check J6 destination-label similarity and J13 glossary coverage on TVO
   lessons. N9 reports sampled paths without a pass/fail limit. Full-unit coverage would need explicit unit boundaries.
5. **Move the shared code out of `dyslexia_engine`.** The typed changes, the renderer, the model client and the
   guards are used by the general flow but live in `dyslexia_engine/app/model`. Do this after the open PRs are
   merged, as one change that only moves code. Fix the test files there that no longer import first.
6. **L7 to L10.** Still deferred until a reviewer asks.

Left out on purpose: T10 (T1 and T2 already cover it per paragraph) and N10 (a captured page has no working search).

### Future: changes that need more than today's typed changes

- **A subheading where a paragraph changes topic.** `add_heading_before` exists, but it belongs to S2, which is
  measured. A model judgement for it needs its own metric id, and the PDF has none.
- **Visible definition for a term.** `explain_term` only adds a hover tooltip, which touch-screen and keyboard
  users may never see. A definition in brackets or a small glossary would help more.
- **Alt text judged from the image itself.** Several lesson images have empty alt text. The model would need to
  see each image; today only the whole-page screenshot is sent, and only for J10 N11 L5.
- **A fix for the page title.** J4 can only change the heading.
