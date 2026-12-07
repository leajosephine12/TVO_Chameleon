import type { Recommendation } from '../domain/analysis';
import type { Patch } from '../domain/review';
import type { PageBlock } from './pageBlocks';

const HEADINGS = 'h1,h2,h3,h4,h5,h6';

/** The element in `to` that is at the same position among its tag as `el` is in `from`. */
function sameElementIn(el: Element, from: Document, to: Document): Element | null {
  const tag = el.tagName.toLowerCase();
  const index = [...from.querySelectorAll(tag)].indexOf(el);
  return index >= 0 ? (to.querySelectorAll(tag)[index] ?? null) : null;
}

/** The selector of the block that is this element, if the element is a known block. */
function selectorOf(el: Element, doc: Document, blocks: Record<string, PageBlock>): string | null {
  for (const block of Object.values(blocks)) {
    try {
      if (doc.querySelector(block.selector) === el) return block.selector;
    } catch {
      /* a selector the browser rejects cannot match */
    }
  }
  return null;
}

function tocPatches(original: Document, adapted: Document, blocks: Record<string, PageBlock>): Patch[] {
  const nav = adapted.querySelector('nav.genui-toc');
  if (!nav) return [];
  const patches: Patch[] = [];

  // The backend gives headings an id so the links work. Swap in the heading it produced.
  for (const heading of original.querySelectorAll(HEADINGS)) {
    if (heading.id) continue;
    const adaptedHeading = sameElementIn(heading, original, adapted);
    const selector = selectorOf(heading, original, blocks);
    if (adaptedHeading?.id && selector) {
      patches.push({ kind: 'replaceElement', selector, html: adaptedHeading.outerHTML });
    }
  }

  // Where the nav goes: after the element before it, else at the top of <main>, else at the top of <body>.
  const previous = nav.previousElementSibling;
  const previousInOriginal = previous && sameElementIn(previous, adapted, original);
  const previousSelector = previousInOriginal && selectorOf(previousInOriginal, original, blocks);
  if (previousSelector) {
    patches.push({ kind: 'insert', selector: previousSelector, position: 'after', html: nav.outerHTML });
  } else {
    const inMain = nav.parentElement?.tagName.toLowerCase() === 'main';
    patches.push({ kind: 'insert', selector: inMain ? 'main' : 'body', position: 'prepend', html: nav.outerHTML });
  }
  return patches;
}

/**
 * The patches for one level 3 recommendation, built from what the backend's /adapted call did to the page.
 * `adapted` is the page after applying only this recommendation to `original`.
 */
export function additionPatches(
  rec: Recommendation,
  original: Document,
  adapted: Document,
  blocks: Record<string, PageBlock>,
): Patch[] {
  const block = blocks[rec.block_id];
  switch (rec.type) {
    case 'table_of_contents':
      return tocPatches(original, adapted, blocks);
    case 'visual_signpost': {
      const icon = adapted.querySelector('.genui-icon');
      return icon && block
        ? [{ kind: 'insert', selector: block.selector, position: 'prepend', html: `${icon.outerHTML} ` }]
        : [];
    }
    case 'flowchart': {
      const figure = adapted.querySelector('figure.genui-flowchart');
      return figure && block
        ? [{ kind: 'insert', selector: block.selector, position: 'after', html: figure.outerHTML }]
        : [];
    }
    default:
      return [];
  }
}