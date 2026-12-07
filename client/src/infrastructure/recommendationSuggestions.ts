import type { Recommendation } from '../domain/analysis';
import type { Category, Patch, Priority, Suggestion } from '../domain/review';
import { collapseWhitespace, textOfHtml, type PageBlock } from './pageBlocks';

/** Recommendations that describe the whole page. Their CSS comes from the backend's /adapted call. */
const PAGE_WIDE_TYPES = ['typography', 'spacing', 'color', 'layout', 'emphasis'];

/**
 * Level 3 types that add something to the page. They are listed for review, but have no preview yet:
 * the backend's `suggestion` only describes the addition, and its markup comes from /adapted with level 3.
 */
const ADDITION_TYPES = ['table_of_contents', 'visual_signpost', 'flowchart'];

const TITLES: Record<string, string> = {
  italic_text: 'Italic text',
  underline_text: 'Underlined text',
  inline_style: 'Style the guidelines avoid',
  typography: 'Font and text size',
  spacing: 'Letter, word and line spacing',
  color: 'Text and background colours',
  layout: 'Columns and line length',
  emphasis: 'Italics and underlines in the page CSS',
  long_sentence: 'Sentence is long',
  difficult_word: 'Wording may be difficult',
  line_spacing: 'Lines are close together',
  table_of_contents: 'Add a table of contents',
  visual_signpost: 'Add a visual signpost',
  flowchart: 'Add a flowchart',
};

/** The tags the backend reports for each element-level type (ITALIC_TAGS and "u" in adaptation_engine.py). */
const TAGS_FOR_TYPE: Record<string, string[]> = {
  italic_text: ['i', 'em', 'cite', 'dfn'],
  underline_text: ['u'],
};

/** Plain names for the HTML tags a suggestion can point at, so reviewers never see "p" or "li". */
const ELEMENT_NAMES: Record<string, string> = {
  p: 'Paragraph',
  h1: 'Heading',
  h2: 'Heading',
  h3: 'Subheading',
  h4: 'Subheading',
  h5: 'Subheading',
  h6: 'Subheading',
  li: 'List item',
  ul: 'List',
  ol: 'List',
  a: 'Link',
  button: 'Button',
  span: 'Text',
  div: 'Section',
  td: 'Table cell',
  th: 'Table heading',
  label: 'Form label',
  blockquote: 'Quote',
  figcaption: 'Image caption',
  i: 'Italic text',
  em: 'Italic text',
  cite: 'Italic text',
  dfn: 'Italic text',
  u: 'Underlined text',
  strong: 'Bold text',
  b: 'Bold text',
};

//  * A level 3 suggestion that adds something to the page. It starts with no patches; the repository fills them
//  * in from the backend's /adapted call (see additionPatches).
export const isAddition = (rec: Recommendation): boolean => ADDITION_TYPES.includes(rec.type);

/** A block id looks like "p-3": its tag, then its position in the page. Falls back to a neutral name. */
export function describeElement(tagOrBlockId: string): string {
  const tag = tagOrBlockId.split('-')[0].toLowerCase();
  return ELEMENT_NAMES[tag] ?? 'Text on the page';
}

const isCssDeclaration = (text: string) => /^[a-z-]+\s*:/i.test(text);

/** Icon fonts use <i> tags, so the backend reports them as italics. There is no text in them to restyle. */
const hasNoText = (block: PageBlock) => block.text === '';

/**
 * The change a recommendation makes once it is approved, or null when it cannot be shown on this page.
 * Which kind of change depends on what the backend put in `original` and `suggestion` for this type.
 */
function patchFor(
  rec: Recommendation,
  block: PageBlock | undefined,
  pageCss: Record<string, string>,
): Patch | null {
  if (PAGE_WIDE_TYPES.includes(rec.type)) {
    const css = pageCss[rec.id];
    return css ? { kind: 'css', css } : null;
  }
  if (!block || hasNoText(block)) return null;

  switch (rec.type) {
    case 'italic_text':
    case 'underline_text':
      // `suggestion` is the element's replacement HTML, for example <strong>…</strong>. If the block is a
      // different element than the one the backend meant, swapping it would put the wrong content there.
      return TAGS_FOR_TYPE[rec.type].includes(block.tag) && textOfHtml(rec.suggestion) === block.text
        ? { kind: 'replaceElement', selector: block.selector, html: rec.suggestion }
        : null;
    case 'inline_style':
      // `original` is the style attribute the backend saw, and `suggestion` is its new value.
      return block.style !== null && collapseWhitespace(block.style) === collapseWhitespace(rec.original)
        ? { kind: 'setStyle', selector: block.selector, style: rec.suggestion }
        : null;
    case 'line_spacing':
      return isCssDeclaration(rec.suggestion)
        ? { kind: 'css', css: `${block.selector} { ${rec.suggestion} !important; }` }
        : null;
    case 'long_sentence':
    case 'difficult_word': {
      // The model works from the page text. replaceText changes one text node, so the sentence has to sit
      // inside a single node: a link or other tag in the middle of it would leave nothing to match.
      const find = collapseWhitespace(rec.original);
      return block.textNodes.some((text) => text.includes(find))
        ? { kind: 'replaceText', selector: block.selector, find, text: rec.suggestion }
        : null;
    }
    default:
      return null;
  }
}

const declarationsOf = (style: string): string[] =>
  style
    .split(';')
    .map((declaration) => collapseWhitespace(declaration))
    .filter(Boolean);

/**
 * An element's inline style can hold twenty declarations while the change touches one. The review panel shows
 * only the declarations the change takes out and puts in, not the whole attribute.
 */
function styleChange(original: string, suggestion: string): { removed: string[]; added: string[] } {
  const kept = new Set(declarationsOf(suggestion).map((d) => d.toLowerCase()));
  const had = new Set(declarationsOf(original).map((d) => d.toLowerCase()));
  return {
    removed: declarationsOf(original).filter((d) => !kept.has(d.toLowerCase())),
    added: declarationsOf(suggestion).filter((d) => !had.has(d.toLowerCase())),
  };
}

function describeChange(rec: Recommendation, patch: Patch): string {
  switch (patch.kind) {
    case 'replaceElement':
      return 'Replace the element with the suggested markup.';
    case 'setStyle': {
      const { removed, added } = styleChange(rec.original, patch.style);
      if (removed.length && !added.length) return `Remove "${removed.join('; ')}" from the element's style.`;
      return patch.style
        ? `Change the element's style to "${patch.style}".`
        : "Remove the element's inline style.";
    }
    case 'replaceText':
      return 'Replace the text with the suggested wording.';
    default:
      return PAGE_WIDE_TYPES.includes(rec.type) ? rec.suggestion : `Add the style "${rec.suggestion}".`;
  }
}

const PRIORITIES: Priority[] = ['high', 'medium', 'low'];

/** The model can answer with a severity outside the contract ("critical", "High"); that must not show as "undefined priority". */
function priorityOf(severity: string): Priority {
  const normalized = String(severity ?? '')
    .trim()
    .toLowerCase();
  return PRIORITIES.find((priority) => priority === normalized) ?? 'medium';
}

function toSuggestion(rec: Recommendation, patch: Patch, block: PageBlock | undefined): Suggestion {
  const isPageWide = PAGE_WIDE_TYPES.includes(rec.type);
  let before = rec.original;
  let after = rec.suggestion || '(removed)';
  if (patch.kind === 'setStyle') {
    const { removed, added } = styleChange(rec.original, patch.style);
    if (removed.length || added.length) {
      before = removed.join('; ') || '(none)';
      after = added.join('; ') || '(removed)';
    }
  }
  return {
    id: rec.id,
    // A type with no title yet gets a neutral one rather than its internal code, such as "J5".
    title: TITLES[rec.type] ?? 'Suggested change',
    location: isPageWide ? 'Whole page' : describeElement(block?.tag ?? rec.block_id),
    excerpt: isPageWide ? undefined : block?.text || undefined,
    summary: rec.rationale,
    category: 'reading',
    priority: priorityOf(rec.severity),
    wcagCheck: null,
    evidence: rec.evidence,
    ...(rec.evidence_type === 'crawl' && {
      crawlEvidence: { websites: rec.evidence_websites ?? [], pages: rec.evidence_pages ?? [] },
    }),
    whatWouldChange: describeChange(rec, patch),
    before,
    after,
    targetSelector: block?.selector ?? null,
    tabId: isPageWide ? null : (block?.tabId ?? null),
    patches: [patch],
  };
}

/**
 * A level 3 suggestion that adds something to the page. It is shown for review with the backend's
 * description of the change, and has no patches, so approving it changes nothing in the preview yet.
 */
function additionSuggestion(rec: Recommendation, block: PageBlock | undefined): Suggestion {
  const wholePage = rec.block_id === 'page';
  const target = wholePage ? undefined : block;
  return {
    ...toSuggestion(rec, { kind: 'css', css: '' }, target),
    location: wholePage ? 'Whole page' : describeElement(block?.tag ?? rec.block_id),
    whatWouldChange: rec.suggestion,
    patches: [],
  };
}

/**
 * Turns the backend's recommendations into suggestions for the review panel.
 * A recommendation is left out when its change cannot be applied to the page, for example when its block is
 * not the element the backend meant or the model quoted text that is not in one piece in the block, so
 * every suggestion shown can be previewed. The exception is an addition (level 3), which is listed
 * without a preview.
 */
export function suggestionsFromRecommendations(
  recommendations: Recommendation[],
  blocks: Record<string, PageBlock>,
  pageCss: Record<string, string>,
): Suggestion[] {
  return recommendations.flatMap((rec) => {
    const block = blocks[rec.block_id];
    if (ADDITION_TYPES.includes(rec.type)) return [additionSuggestion(rec, block)];
    const patch = patchFor(rec, block, pageCss);
    return patch ? [toSuggestion(rec, patch, block)] : [];
  });
}

const CATEGORIES: Category[] = ['reading', 'cognitive', 'wcag'];

/** "font-size: 16px; line-height: 1.5" with !important on each declaration, so the page's own CSS cannot win. */
const important = (declarations: string): string =>
  declarations
    .split(';')
    .map((declaration) => declaration.trim())
    .filter(Boolean)
    .map((declaration) => `${declaration} !important;`)
    .join(' ');

/**
 * Turns the general accessibility recommendations (POST /analyze_general) into suggestions.
 * The backend's renderer has already built what each change looks like, so nothing is worked out here:
 * a style change is CSS for the block, and any other change is the HTML that replaces the block.
 * A recommendation is left out when its block is not on the captured page. Advice is always kept.
 */
export function suggestionsFromGeneralRecommendations(
  recommendations: Recommendation[],
  blocks: Record<string, PageBlock>,
): Suggestion[] {
  return recommendations.flatMap((rec) => {
    const block = blocks[rec.block_id];
    if (rec.advice) {
      // Nothing to preview or apply: the card says what was found, and the element is outlined if there is one.
      return [
        {
          ...toSuggestion(rec, { kind: 'css', css: '' }, block),
          ...(block ? {} : { location: 'Whole page' }),
          title: rec.title ?? 'Advice',
          category: CATEGORIES.find((category) => category === rec.category) ?? 'reading',
          whatWouldChange: 'Nothing changes on the page. This is advice for its author.',
          patches: [],
          adviceOnly: true,
        },
      ];
    }
    const general = {
      title: rec.title ?? 'Suggested change',
      category: CATEGORIES.find((category) => category === rec.category) ?? 'reading',
    };
    if (rec.preview_css) {
      const style = (selector: string): Patch => ({
        kind: 'css',
        css: `${selector} { ${important(rec.preview_css ?? '')} }`,
      });
      const whatWouldChange = `Add the style "${rec.suggestion}".`;
      // A page-wide style (too many fonts) has no block: it goes on the body, where the backend applies it.
      if (rec.block_id === 'page') {
        return [
          {
            ...toSuggestion(rec, style('body'), undefined),
            ...general,
            location: 'Whole page',
            whatWouldChange,
          },
        ];
      }
      // A layout fix shared by several blocks is one card for each lesson tab they are in, because only one
      // tab is on screen at a time: a card for blocks in three tabs would show its change in one of them.
      const covered = [block, ...(rec.more_changes ?? []).map((change) => blocks[change.block_id])].filter(
        (b): b is PageBlock => b !== undefined,
      );
      const byTab = new Map<string | null, PageBlock[]>();
      covered.forEach((b) => byTab.set(b.tabId, [...(byTab.get(b.tabId) ?? []), b]));
      return Array.from(byTab.values(), (group, index) => {
        const selector = group.map((b) => b.selector).join(', ');
        return {
          ...toSuggestion(rec, style(selector), group[0]),
          ...general,
          ...(group.length > 1 && { location: `${group.length} text blocks`, excerpt: undefined }),
          // "@2", "@3": the same recommendation in another tab (see `placed` in analysisReviewRepository.ts).
          id: index === 0 ? rec.id : `${rec.id}${PART}${index + 1}`,
          targetSelector: selector,
          whatWouldChange,
        };
      });
    }
    if (!block || !rec.preview_html) return [];
    const expectedNavigation = rec.change?.expected_items;
    if (rec.change?.action === 'reorder_navigation' && !expectedNavigation?.length) return [];
    const patch: Patch = {
      kind: 'replaceElement',
      selector: block.selector,
      html: rec.preview_html,
      ...(expectedNavigation && { expectedNavigation }),
    };
    return [
      {
        ...toSuggestion(rec, patch, block),
        ...general,
        whatWouldChange: 'Change this part of the page as shown below.',
      },
    ];
  });
}

/** Separates a recommendation's id from the number of the lesson tab its card is for, as in "r3@2". */
export const PART = '@';

/** True when the recommendation needs the backend's CSS instead of an element on the page. */
export const isPageWide = (rec: Recommendation): boolean => PAGE_WIDE_TYPES.includes(rec.type);

/** A short, fixed fingerprint of a piece of text (32-bit FNV-1a, as hex). */
function fingerprint(text: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    hash ^= text.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
}

/**
 * An id for each recommendation that stays the same when the page is analysed again.
 *
 * The backend numbers recommendations in the order it finds them ("r1", "r2", ...). That order changes
 * when the model answers differently, so a decision saved under "r3" could land on another suggestion.
 * This id is built from what the recommendation is (its type, its block, and the change it makes), so a
 * saved decision always finds the same suggestion. Identical recommendations get "~2", "~3" and so on.
 *
 * @returns the stable id for each backend id
 */
export function stableRecommendationIds(recommendations: Recommendation[]): Map<string, string> {
  const timesSeen = new Map<string, number>();
  return new Map(
    recommendations.map((rec) => {
      const base = `${rec.type}:${rec.block_id}:${fingerprint(`${rec.original}\u0000${rec.suggestion}`)}`;
      const seen = (timesSeen.get(base) ?? 0) + 1;
      timesSeen.set(base, seen);
      return [rec.id, seen === 1 ? base : `${base}~${seen}`];
    }),
  );
}
