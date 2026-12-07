import { describe, expect, it } from 'vitest';
import type { Recommendation } from '../domain/analysis';
import { indexBlocks } from './pageBlocks';
import {
  describeElement,
  stableRecommendationIds,
  suggestionsFromGeneralRecommendations,
  suggestionsFromRecommendations,
} from './recommendationSuggestions';

function recommendation(overrides: Partial<Recommendation>): Recommendation {
  return {
    id: 'r1',
    block_id: 'p-1',
    type: 'long_sentence',
    original: '',
    suggestion: '',
    rationale: 'Because.',
    evidence: 'Guideline',
    severity: 'low',
    status: 'pending',
    ...overrides,
  };
}

const suggestionsFor = (html: string, recs: Recommendation[], pageCss: Record<string, string> = {}) =>
  suggestionsFromRecommendations(recs, indexBlocks(`<body>${html}</body>`), pageCss);

describe('italic and underline recommendations', () => {
  it('replace the element when it is the tag the backend meant and the text is the same', () => {
    const [suggestion] = suggestionsFor('<p>Read <em data-cid="a">this</em></p>', [
      recommendation({
        block_id: 'em-1',
        type: 'italic_text',
        original: '<em>this</em>',
        suggestion: '<strong>this</strong>',
      }),
    ]);

    expect(suggestion.patches).toEqual([
      { kind: 'replaceElement', selector: '[data-cid="a"]', html: '<strong>this</strong>' },
    ]);
  });

  it('are left out when the block is not an italic tag, as when ids have drifted', () => {
    const suggestions = suggestionsFor('<p data-cid="a">this</p>', [
      recommendation({ block_id: 'p-1', type: 'italic_text', suggestion: '<strong>this</strong>' }),
    ]);

    expect(suggestions).toEqual([]);
  });

  it('are left out when the replacement has different text than the block', () => {
    const suggestions = suggestionsFor('<em data-cid="a">this</em>', [
      recommendation({
        block_id: 'em-1',
        type: 'italic_text',
        suggestion: '<strong>something else</strong>',
      }),
    ]);

    expect(suggestions).toEqual([]);
  });

  it('accept <u> for underlines only', () => {
    const html = '<u data-cid="a">this</u>';
    const underline = recommendation({ block_id: 'u-1', type: 'underline_text', suggestion: 'this' });

    expect(suggestionsFor(html, [underline])).toHaveLength(1);
    expect(suggestionsFor(html, [{ ...underline, type: 'italic_text' }])).toEqual([]);
  });
});

describe('inline style recommendations', () => {
  it('set the style when the block has the style the backend saw', () => {
    const [suggestion] = suggestionsFor('<p data-cid="a" style="text-decoration: underline;">Text</p>', [
      recommendation({ type: 'inline_style', original: 'text-decoration: underline;', suggestion: '' }),
    ]);

    expect(suggestion.patches).toEqual([{ kind: 'setStyle', selector: '[data-cid="a"]', style: '' }]);
  });

  it('show only the declarations that change, not the whole style attribute', () => {
    const style = 'color: red; text-decoration: underline; width: 100%; z-index: -1;';
    const [suggestion] = suggestionsFor(`<p data-cid="a" style="${style}">Text</p>`, [
      recommendation({
        type: 'inline_style',
        original: style,
        suggestion: 'color: red; width: 100%; z-index: -1',
      }),
    ]);

    expect(suggestion.before).toBe('text-decoration: underline');
    expect(suggestion.after).toBe('(removed)');
    expect(suggestion.whatWouldChange).toBe(`Remove "text-decoration: underline" from the element's style.`);
  });

  it('are left out when the block has a different style or none', () => {
    const rec = recommendation({ type: 'inline_style', original: 'text-decoration: underline;' });

    expect(suggestionsFor('<p data-cid="a" style="color: red">Text</p>', [rec])).toEqual([]);
    expect(suggestionsFor('<p data-cid="a">Text</p>', [rec])).toEqual([]);
  });
});

describe('text recommendations', () => {
  const rewrite = { type: 'long_sentence', suggestion: 'Short.' };

  it('replace a sentence that sits in one piece of the block', () => {
    const [suggestion] = suggestionsFor('<p data-cid="a">Intro. A long sentence here. Outro.</p>', [
      recommendation({ ...rewrite, original: 'A long sentence here.' }),
    ]);

    expect(suggestion.patches).toEqual([
      { kind: 'replaceText', selector: '[data-cid="a"]', find: 'A long sentence here.', text: 'Short.' },
    ]);
  });

  it('are left out when a link splits the sentence, because only one text node can be replaced', () => {
    const suggestions = suggestionsFor('<p data-cid="a">A long <a href="#">linked</a> sentence.</p>', [
      recommendation({ ...rewrite, original: 'A long linked sentence.' }),
    ]);

    expect(suggestions).toEqual([]);
  });

  it('look for the sentence with its whitespace collapsed, as the page text is', () => {
    const [suggestion] = suggestionsFor('<p data-cid="a">A long  sentence\nhere.</p>', [
      recommendation({ ...rewrite, original: 'A long  sentence\nhere.' }),
    ]);

    expect(suggestion.patches[0]).toMatchObject({ kind: 'replaceText', find: 'A long sentence here.' });
  });

  it('are left out when the model quoted text that is not in the block', () => {
    const suggestions = suggestionsFor('<p data-cid="a">Something else.</p>', [
      recommendation({ ...rewrite, original: 'A long sentence here.' }),
    ]);

    expect(suggestions).toEqual([]);
  });
});

describe('page-wide recommendations', () => {
  it('use the CSS the backend produced and point at no element', () => {
    const [suggestion] = suggestionsFor(
      '<p data-cid="a">Text</p>',
      [recommendation({ id: 'r7', block_id: 'page', type: 'color' })],
      { r7: 'body { color: #3a3a3a; }' },
    );

    expect(suggestion.patches).toEqual([{ kind: 'css', css: 'body { color: #3a3a3a; }' }]);
    expect(suggestion.targetSelector).toBeNull();
  });

  it('are left out when the backend produced no CSS for them', () => {
    expect(
      suggestionsFor('<p data-cid="a">Text</p>', [recommendation({ block_id: 'page', type: 'color' })]),
    ).toEqual([]);
  });
});

describe('describeElement', () => {
  it('names the element in plain words instead of showing its tag', () => {
    expect(describeElement('p')).toBe('Paragraph');
    expect(describeElement('h2')).toBe('Heading');
    expect(describeElement('li')).toBe('List item');
  });

  it('reads the tag out of a block id', () => {
    expect(describeElement('p-12')).toBe('Paragraph');
  });

  it('uses a neutral name for a tag it does not know', () => {
    expect(describeElement('custom-widget')).toBe('Text on the page');
  });
});

describe('general accessibility recommendations', () => {
  const blocks = indexBlocks('<body><p data-cid="a">One long sentence.</p><p>Not captured.</p></body>');

  it("swap the block for the HTML the backend rendered, with the backend's title and category", () => {
    const [suggestion] = suggestionsFromGeneralRecommendations(
      [
        recommendation({
          type: 'S1',
          title: 'Paragraph is long',
          category: 'cognitive',
          preview_html: '<p>One.</p><p>Long sentence.</p>',
        }),
      ],
      blocks,
    );

    expect(suggestion).toMatchObject({ title: 'Paragraph is long', category: 'cognitive' });
    expect(suggestion.patches).toEqual([
      { kind: 'replaceElement', selector: '[data-cid="a"]', html: '<p>One.</p><p>Long sentence.</p>' },
    ]);
  });

  it('style the block for a measured layout fix, with every declaration marked important', () => {
    const [suggestion] = suggestionsFromGeneralRecommendations(
      [recommendation({ type: 'L2+L3', preview_css: 'line-height: 1.5; font-size: 16px' })],
      blocks,
    );

    expect(suggestion.patches).toEqual([
      {
        kind: 'css',
        css: '[data-cid="a"] { line-height: 1.5 !important; font-size: 16px !important; }',
      },
    ]);
  });

  it('are left out when the block is not on the captured page or nothing can be previewed', () => {
    const [pageWide] = suggestionsFromGeneralRecommendations(
      [recommendation({ type: 'L12', block_id: 'page', preview_css: 'font-family: Verdana, sans-serif' })],
      blocks,
    );
    expect(pageWide.patches).toEqual([
      { kind: 'css', css: 'body { font-family: Verdana, sans-serif !important; }' },
    ]);
    expect(pageWide.location).toBe('Whole page');

    const inTab = (cid: string, tabId: string | null) => ({
      ...blocks['p-1'],
      selector: `[data-cid="${cid}"]`,
      tabId,
    });
    const shared = suggestionsFromGeneralRecommendations(
      [
        recommendation({
          id: 'r4',
          type: 'L2',
          preview_css: 'line-height: 1.5',
          more_changes: [{ block_id: 'p-8' }, { block_id: 'p-9' }, { block_id: 'p-404' }],
        }),
      ],
      { 'p-1': inTab('a', 'minds-on'), 'p-8': inTab('y', 'action'), 'p-9': inTab('z', 'minds-on') },
    );
    // One card per lesson tab, each styling and outlining only the blocks in that tab.
    expect(shared.map((s) => [s.id, s.tabId, s.location, s.targetSelector])).toEqual([
      ['r4', 'minds-on', '2 text blocks', '[data-cid="a"], [data-cid="z"]'],
      ['r4@2', 'action', 'Paragraph', '[data-cid="y"]'],
    ]);
    expect(shared[0].patches).toEqual([
      { kind: 'css', css: '[data-cid="a"], [data-cid="z"] { line-height: 1.5 !important; }' },
    ]);

    const [advice] = suggestionsFromGeneralRecommendations(
      [recommendation({ type: 'N6', block_id: 'page', title: 'More than one main menu', advice: true })],
      blocks,
    );
    expect(advice).toMatchObject({
      adviceOnly: true,
      patches: [],
      location: 'Whole page',
      targetSelector: null,
    });

    const suggestions = suggestionsFromGeneralRecommendations(
      [recommendation({ block_id: 'p-2', preview_html: '<p>x</p>' }), recommendation({ block_id: 'p-1' })],
      blocks,
    );

    expect(suggestions).toEqual([]);
  });
});

describe('stableRecommendationIds', () => {
  const italic = recommendation({
    id: 'r1',
    block_id: 'i-1',
    type: 'italic_text',
    original: '<i>a</i>',
    suggestion: '<b>a</b>',
  });
  const rewrite = recommendation({
    id: 'r2',
    block_id: 'p-3',
    type: 'long_sentence',
    original: 'Long.',
    suggestion: 'Short.',
  });

  it('gives a recommendation the same id when the backend numbers it differently', () => {
    const first = stableRecommendationIds([italic, rewrite]);
    const second = stableRecommendationIds([
      { ...rewrite, id: 'r1' },
      { ...italic, id: 'r2' },
    ]);

    expect(second.get('r2')).toBe(first.get('r1'));
    expect(second.get('r1')).toBe(first.get('r2'));
  });

  it('gives different changes to the same block different ids', () => {
    const other = { ...rewrite, id: 'r3', suggestion: 'Shorter.' };

    const ids = stableRecommendationIds([rewrite, other]);

    expect(ids.get('r2')).not.toBe(ids.get('r3'));
  });

  it('numbers identical recommendations so each keeps its own decision', () => {
    const ids = stableRecommendationIds([rewrite, { ...rewrite, id: 'r9' }]);

    expect(ids.get('r9')).toBe(`${ids.get('r2')}~2`);
  });
});

describe('priority', () => {
  it('reads a severity in any case, and treats one outside the contract as medium', () => {
    const html = '<em data-cid="a">this</em>';
    const italic = { block_id: 'em-1', type: 'italic_text', suggestion: '<strong>this</strong>' };
    const priorityFor = (severity: string) =>
      suggestionsFor(html, [
        recommendation({ ...italic, severity: severity as Recommendation['severity'] }),
      ])[0].priority;

    expect(priorityFor('High')).toBe('high');
    expect(priorityFor('critical')).toBe('medium');
  });
});
