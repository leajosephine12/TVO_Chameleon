import type { Patch } from '../domain/review';
import type { NavigationLink } from '../domain/analysis';

/** Set on everything the review adds to the page, so all of it can be taken out again. */
export const MARKER = 'data-chameleon';
/** Set on every element the selected suggestion is about, so each one gets the same red outline. */
export const HIGHLIGHT_ATTR = 'data-chameleon-highlight';
/** Set, in addition, only on a highlighted element that is hidden (skip link, screen-reader-only text). */
export const REVEAL_ATTR = 'data-chameleon-reveal';
/** The outline's red. It matches --accent in styles.css, which the panel uses for the open suggestion. */
export const HIGHLIGHT_COLOUR = '#b93a0f';

const HIGHLIGHT_CSS = `
[${HIGHLIGHT_ATTR}] {
  outline: 3px solid ${HIGHLIGHT_COLOUR} !important;
  outline-offset: 2px !important;
}
/* reveal declarations apply only to elements that are actually hidden, so normal elements keep their layout */
[${REVEAL_ATTR}] {
  position: static !important;
  clip: auto !important;
  clip-path: none !important;
  width: auto !important;
  height: auto !important;
  overflow: visible !important;
  opacity: 1 !important;
  visibility: visible !important;
}`;

/** True for elements made invisible on purpose but still present: skip links, sr-only text, opacity 0. */
function isVisuallyHidden(el: Element): boolean {
  const view = el.ownerDocument.defaultView;
  if (!view) return false;
  const style = view.getComputedStyle(el);
  if (style.display === 'none') return false; // the reveal rules cannot show this, so leave it alone
  if (style.visibility === 'hidden' || parseFloat(style.opacity) === 0) return true;
  if ((style.position === 'absolute' || style.position === 'fixed') && /^rect\(/.test(style.clip)) return true;
  const rect = el.getBoundingClientRect();
  if (rect.width <= 2 && rect.height <= 2) return true; // the usual 1px x 1px sr-only box
  // Off the top or left of the page itself (skip links at left: -9999px or top: -40px).
  // Scroll offsets are added so an element merely scrolled out of view does not count.
  return rect.right + view.scrollX <= 0 || rect.bottom + view.scrollY <= 0;
}

type Undo = () => void;
const undos = new WeakMap<Document, Undo[]>();

/** Remembers how to put a change back, so the next call can start from the original page. */
function recordUndo(doc: Document, undo: Undo): void {
  undos.set(doc, [...(undos.get(doc) ?? []), undo]);
}

/** Swaps only the matching words, so the links and styling around them stay as they were. */
function replaceText(target: Element, find: string, text: string): boolean {
  const doc = target.ownerDocument;
  const walker = doc.createTreeWalker(target, 4 /* NodeFilter.SHOW_TEXT */);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const textNode = node;
    const original = textNode.nodeValue ?? '';
    const normalized = original.replace(/\s+/g, ' ');
    if (normalized.includes(find)) {
      textNode.nodeValue = normalized.replace(find, () => text);
      recordUndo(doc, () => {
        textNode.nodeValue = original;
      });
      return true;
    }
  }
  return false;
}

/** Swaps an element for the given HTML, or for nothing when the HTML is empty. Returns the new elements. */
function replaceElement(target: Element, html: string): Element[] {
  const doc = target.ownerDocument;
  const template = doc.createElement('template');
  template.innerHTML = html;
  const replacement = Array.from(template.content.childNodes);
  const anchor = doc.createComment(''); // keeps the place when there is nothing to put there
  target.replaceWith(anchor, ...replacement);
  recordUndo(doc, () => {
    replacement.forEach((node) => node.parentNode?.removeChild(node));
    anchor.replaceWith(target);
  });
  return replacement.filter((node): node is Element => node.nodeType === 1 /* Node.ELEMENT_NODE */);
}

function setStyleAttribute(target: Element, style: string): void {
  const previous = target.getAttribute('style');
  if (style) target.setAttribute('style', style);
  else target.removeAttribute('style');
  recordUndo(target.ownerDocument, () => {
    if (previous === null) target.removeAttribute('style');
    else target.setAttribute('style', previous);
  });
}

function matchesNavigation(target: Element, expected: NavigationLink[]): boolean {
  const links = Array.from(target.querySelectorAll('a'));
  return (
    target.localName === 'nav' &&
    links.length === expected.length &&
    links.every((link, i) => {
      const href = link.getAttribute('href');
      const destination = href === '#' ? link.getAttribute('data-orig-href') || '#' : href;
      const label = (link.textContent ?? '').replace(/\s+/g, ' ').trim();
      return label === expected[i][0] && destination === expected[i][1];
    })
  );
}

/**
 * Puts a document in the state these patches describe, first removing anything added last time.
 * `highlightSelector` may match several elements, and all of them are outlined, including any that an
 * approved change replaces with new markup. Only the ones that are actually hidden are also revealed.
 */
export function applyPatches(doc: Document, patches: Patch[], highlightSelector: string | null): void {
  doc.querySelectorAll(`[${MARKER}]`).forEach((el) => el.remove());
  (undos.get(doc) ?? []).reverse().forEach((undo) => undo());
  undos.delete(doc);
  doc.querySelectorAll(`[${HIGHLIGHT_ATTR}], [${REVEAL_ATTR}]`).forEach((el) => {
    el.removeAttribute(HIGHLIGHT_ATTR);
    el.removeAttribute(REVEAL_ATTR);
  });

  // Found before the patches run, because a replaced element is no longer on the page to be found after.
  const highlighted = new Set<Element>(highlightSelector ? doc.querySelectorAll(highlightSelector) : []);

  const css: string[] = [];
  patches.forEach((patch) => {
    if (patch.kind === 'css') {
      css.push(patch.css);
      return;
    }
    // An approved change can split a block into several elements that all keep its selector (a paragraph
    // split in two), so text is looked for in each of them, not only the first.
    const targets = Array.from(doc.querySelectorAll(patch.selector));
    const target = targets[0];
    if (!target) {
      console.warn(`Patch skipped: nothing on the page matches "${patch.selector}"`);
      return;
    }
    if (patch.kind === 'replaceText') {
      if (!targets.some((el) => replaceText(el, patch.find, patch.text))) {
        console.warn(`Patch skipped: "${patch.selector}" does not contain the text to replace`);
      }
      return;
    }
    if (patch.kind === 'replaceElement') {
      if (patch.expectedNavigation && !matchesNavigation(target, patch.expectedNavigation)) {
        console.warn(`Patch skipped: navigation no longer matches the reviewed page "${patch.selector}"`);
        return;
      }
      const replacements = replaceElement(target, patch.html);
      if (highlighted.has(target)) replacements.forEach((el) => highlighted.add(el));
      return;
    }
    if (patch.kind === 'setStyle') {
      setStyleAttribute(target, patch.style);
      return;
    }
    const template = doc.createElement('template');
    template.innerHTML = patch.html;
    Array.from(template.content.children).forEach((el) => el.setAttribute(MARKER, ''));
    target[patch.position](template.content);
  });
  css.push(HIGHLIGHT_CSS);

  const style = doc.createElement('style');
  style.setAttribute(MARKER, '');
  style.textContent = css.join('\n');
  doc.head.append(style);

  // The hidden check runs before any attribute is set, so one element's reveal cannot change another's
  // measurements, and after the style element is in, so it sees the page's real styles.
  const connected = Array.from(highlighted).filter((el) => el.isConnected);
  const hidden = connected.filter(isVisuallyHidden);
  connected.forEach((el) => el.setAttribute(HIGHLIGHT_ATTR, ''));
  hidden.forEach((el) => el.setAttribute(REVEAL_ATTR, ''));
}