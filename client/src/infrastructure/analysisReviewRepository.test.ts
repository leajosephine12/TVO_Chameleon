import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { AnalysisGateway, ReviewRepository } from '../application/ports';
import type { Recommendation } from '../domain/analysis';
import type { ReviewedPage } from '../domain/review';
import {
  ANALYSIS_UNAVAILABLE_NOTE,
  LAYOUT_UNCHECKED_NOTE,
  createAnalysisReviewRepository,
  findLessonFrame,
  MODEL_UNAVAILABLE_NOTE,
  pageWideSkippedNote,
} from './analysisReviewRepository';

const LESSON = `<body>
  <a href="#mindsOn" data-tab-trigger="mindsOn" data-tab-order="0">Minds On</a>
  <a href="#action" data-tab-trigger="action" data-tab-order="1">Action</a>
  <a href="#consolidation" data-tab-trigger="consolidation" data-tab-order="2">Consolidation</a>
  <section id="mindsOn" data-tab-panel="0"><p data-cid="a">Intro</p></section>
  <section id="action" data-tab-panel="0"><p data-cid="b"><i data-cid="c">Key</i></p></section>
  <section id="consolidation" data-tab-panel="0"><p data-cid="d">Wrap up</p></section>
</body>`;

/** A lesson whose tabs are not the usual three. */
const OTHER_TABS_LESSON = `<body>
  <a href="#one" data-tab-trigger="one" data-tab-order="0">Reading</a>
  <a href="#two" data-tab-trigger="two" data-tab-order="1">Quiz</a>
  <section id="one" data-tab-panel="0"><p data-cid="a">Text</p></section>
  <section id="two" data-tab-panel="0"><p data-cid="b"><i data-cid="c">Key</i></p></section>
</body>`;

const ITALIC_IN_ACTION_TAB: Recommendation = {
  id: 'r1',
  block_id: 'i-1',
  type: 'italic_text',
  original: '<i>Key</i>',
  suggestion: '<strong>Key</strong>',
  rationale: 'Italics are hard to read.',
  evidence: 'Level 1 guideline',
  severity: 'low',
  status: 'pending',
};

/** A level 2 (plain-language) recommendation. The backend numbers from "r1" at every level. */
const LONG_SENTENCE_IN_MINDS_ON_TAB: Recommendation = {
  id: 'r1',
  block_id: 'p-1',
  type: 'long_sentence',
  original: 'Intro',
  suggestion: 'Start',
  rationale: 'Shorter sentences are easier to read.',
  evidence: 'Level 2 guideline',
  severity: 'low',
  status: 'pending',
};

const SPLIT_IN_MINDS_ON_TAB: Recommendation = {
  id: 'r1',
  block_id: 'p-1',
  type: 'S1',
  title: 'Paragraph is long',
  original: 'Intro',
  suggestion: 'In. Tro.',
  rationale: 'Shorter paragraphs are easier to follow.',
  evidence: 'S1',
  severity: 'low',
  status: 'pending',
  preview_html: '<p data-cid="a">In.</p><p data-cid="a">Tro.</p>',
};

const samplePage: ReviewedPage = { label: 'Sample', url: '/sample.html' };
const capturedPage: ReviewedPage = { label: 'Captured', url: '/snapshots/x/frames/f0.html' };

const fallback: ReviewRepository = {
  loadSession: async () => ({
    targetFrame: null,
    lessonTabs: [],
    versions: [
      { id: 'general', name: 'General', shortName: 'general', note: '', suggestions: [] },
      { id: 'dyslexia', name: 'Dyslexia', shortName: 'dyslexia', note: '', suggestions: [] },
    ],
    decisions: {},
  }),
  saveDecisions: async () => undefined,
};

/**
 * A fake backend. The results passed in are for the dyslexia rules (level 1), one per call, in order.
 * Levels 2 and 3 return nothing unless a test sets `modelLevels[2]` or `modelLevels[3]`.
 */
function backendReturning(...results: Array<Recommendation[] | Error>) {
  const modelLevels: Record<2 | 3, Recommendation[] | Error> = { 2: [], 3: [] };
  const analyze = vi.fn<AnalysisGateway['analyze']>(async (_html, level = 1) => {
    const next = level === 1 ? (results.shift() ?? []) : modelLevels[level];
    if (next instanceof Error) throw next;
    return { recommendations: next, modelError: null };
  });
  const analyzeGeneral = vi.fn<AnalysisGateway['analyzeGeneral']>(async () => ({
    recommendations: [SPLIT_IN_MINDS_ON_TAB],
    modelError: null,
    layoutError: null,
  }));
  const analyzeCrawl = vi.fn<AnalysisGateway['analyzeCrawl']>(async () => ({
    recommendations: [],
    modelError: null,
    layoutError: null,
  }));
  const gateway: AnalysisGateway = {
    analyze,
    analyzeGeneral,
    analyzeCrawl,
    adapt: async () => ({ adaptedHtml: '', injectedCss: '', applied: [], skipped: [] }),
    adaptGeneral: async () => ({ adaptedHtml: '', applied: [], skipped: [] }),
  };
  return { analyze, analyzeGeneral, analyzeCrawl, gateway, modelLevels };
}

// The repository logs the technical reason for a missing analysis; keep that out of the test output.
beforeEach(() => {
  localStorage.clear();
  vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  vi.spyOn(console, 'info').mockImplementation(() => undefined);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function serveLesson(html = LESSON) {
  vi.stubGlobal('fetch', async () => new Response(html));
}

const dyslexiaOf = (session: { versions: Array<{ id: string }> }) =>
  (session.versions.find((v) => v.id === 'dyslexia') as
    { suggestions: Array<{ id: string; tabId: string | null }>; note: string } | undefined) ?? {
    suggestions: [],
    note: '',
  };

describe('createAnalysisReviewRepository', () => {
  it('only fills the missing crawl cache and preserves existing page results', async () => {
    const source = 'https://lesson.example/unit';
    serveLesson();
    const { analyze, analyzeGeneral, analyzeCrawl, gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);
    const before = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );
    const html = `<html data-captured-from="${source}"><nav data-cid="nav">Overview Help</nav>${LESSON}</html>`;
    serveLesson(html);
    analyzeCrawl.mockResolvedValue({
      recommendations: [
        {
          ...SPLIT_IN_MINDS_ON_TAB,
          type: 'N4',
          block_id: 'nav-1',
          title: 'Navigation order',
          preview_html: '<nav data-cid="nav">Help Overview</nav>',
          evidence_type: 'crawl',
          evidence_pages: [source, 'https://lesson.example/related'],
          evidence_websites: ['https://lesson.example'],
        },
      ],
      modelError: null,
      layoutError: null,
      crawl: {
        enabled: true,
        pages: [source, 'https://lesson.example/related'],
        websites: ['https://lesson.example'],
        metrics: ['N4'],
        warnings: [],
      },
    });
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);
    const session = await repository.loadSession(capturedPage);
    const reopened = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    expect(analyzeCrawl.mock.calls[0].slice(1)).toEqual([source, capturedPage.url]);
    expect(session.versions[0].suggestions[0]).toEqual(before.versions[0].suggestions[0]);
    expect(session.versions[0].suggestions[1].crawlEvidence?.pages).toEqual([
      source,
      'https://lesson.example/related',
    ]);
    expect(session.versions[0].crawl?.websites).toEqual(['https://lesson.example']);
    expect(reopened).toEqual(session);
    expect(analyze).toHaveBeenCalledTimes(3);
    expect(analyzeGeneral).toHaveBeenCalledTimes(1);
    expect(analyzeCrawl).toHaveBeenCalledTimes(1);
    await repository.loadSession(capturedPage, { forceAnalysis: true });
    expect(analyze).toHaveBeenCalledTimes(6);
    expect(analyzeGeneral).toHaveBeenCalledTimes(2);
    expect(analyzeCrawl).toHaveBeenCalledTimes(2);
  });

  it('gives identical suggestions one approval and preserves single-page suggestions when patches conflict', async () => {
    const source = 'https://lesson.example/unit';
    serveLesson(`<html data-captured-from="${source}">${LESSON}</html>`);
    const { analyzeCrawl, gateway } = backendReturning([]);
    const duplicate = {
      ...SPLIT_IN_MINDS_ON_TAB,
      id: 'cross-page-1',
      type: 'J13',
      evidence_type: 'crawl' as const,
      evidence_pages: [source, 'https://lesson.example/related'],
    };
    analyzeCrawl.mockResolvedValue({
      recommendations: [
        duplicate,
        { ...duplicate, id: 'cross-page-2', preview_html: '<p data-cid="a">Another edit.</p>' },
      ],
      modelError: null,
      layoutError: null,
      crawl: { enabled: true, pages: [source], websites: [], metrics: [], warnings: [] },
    });
    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );
    const suggestions = session.versions[0].suggestions;

    expect(suggestions).toHaveLength(1);
    expect(suggestions[0].id).toContain('#general-S1:');
    expect(suggestions[0].crawlEvidence?.pages).toEqual(duplicate.evidence_pages);
  });

  it('gives the lesson tabs and puts each suggestion under the tab it is in', async () => {
    serveLesson();
    const { gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    expect(session.lessonTabs.map((tab) => tab.id)).toEqual(['mindsOn', 'action', 'consolidation']);
    const dyslexia = session.versions.find((v) => v.id === 'dyslexia');
    expect(dyslexia?.suggestions.map((s) => s.tabId)).toEqual(['action']);
  });

  it('fills the general version from its own analysis, under its own tab and ids', async () => {
    serveLesson();
    const { analyze, analyzeGeneral, gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);

    const session = await repository.loadSession(capturedPage);
    await repository.loadSession(capturedPage);

    const [general] = session.versions.find((v) => v.id === 'general')?.suggestions ?? [];
    const [dyslexia] = session.versions.find((v) => v.id === 'dyslexia')?.suggestions ?? [];
    expect(general).toMatchObject({ title: 'Paragraph is long', tabId: 'mindsOn' });
    // Both backends number from "r1": the ids must differ, and must not depend on that number.
    expect(general.id).toContain('#general-S1:p-1:');
    expect(dyslexia.id).not.toBe(general.id);
    // The dyslexia analysis asks for all three levels; the general one runs once.
    expect(analyze.mock.calls.map(([, level]) => level).sort()).toEqual([1, 2, 3]);
    expect(analyzeGeneral).toHaveBeenCalledTimes(1);
  });

  it('keeps one list when the lesson does not have the usual three tabs', async () => {
    serveLesson(OTHER_TABS_LESSON);
    const { gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    expect(session.lessonTabs).toEqual([]);
    expect(session.versions.find((v) => v.id === 'dyslexia')?.suggestions.map((s) => s.tabId)).toEqual([
      null,
    ]);
  });

  it('analyses a page once, however many times it is opened', async () => {
    serveLesson();
    const { analyze, gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);

    await repository.loadSession(capturedPage);
    const again = await repository.loadSession(capturedPage);

    expect(analyze).toHaveBeenCalledTimes(3); // levels 1, 2 and 3, once each
    expect(again.versions.find((v) => v.id === 'dyslexia')?.suggestions).toHaveLength(1);
  });

  it('restores both versions after switching captures and reloading the app', async () => {
    serveLesson();
    const otherPage = { ...capturedPage, url: '/snapshots/y/frames/f0.html' };
    const { analyze, analyzeGeneral, gateway } = backendReturning([ITALIC_IN_ACTION_TAB], []);
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);

    const first = await repository.loadSession(capturedPage);
    const other = await repository.loadSession(otherPage);
    expect(other.versions.find((v) => v.id === 'dyslexia')?.suggestions).toEqual([]);
    expect(await repository.loadSession(capturedPage)).toEqual(first);

    const reopened = createAnalysisReviewRepository(fallback, gateway, samplePage);
    expect(await reopened.loadSession(capturedPage)).toEqual(first);
    expect(await reopened.loadSession(otherPage)).toEqual(other);
    expect(analyze).toHaveBeenCalledTimes(6);
    expect(analyzeGeneral).toHaveBeenCalledTimes(2);
  });

  it('rechecks both versions despite saved results and keeps the new results after a reload', async () => {
    serveLesson();
    const { analyze, analyzeGeneral, gateway } = backendReturning([ITALIC_IN_ACTION_TAB], []);
    const first = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );
    expect(first.versions.map((version) => version.suggestions.length)).toEqual([1, 1]);

    analyzeGeneral.mockResolvedValueOnce({ recommendations: [], modelError: null, layoutError: null });
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);
    const checked = await repository.loadSession(capturedPage, { forceAnalysis: true });
    expect(checked.versions.map((version) => version.suggestions.length)).toEqual([0, 0]);
    expect(
      await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(capturedPage),
    ).toEqual(checked);
    expect(analyze).toHaveBeenCalledTimes(6);
    expect(analyzeGeneral).toHaveBeenCalledTimes(2);
  });

  it('can recheck the same capture repeatedly after layout failures', async () => {
    serveLesson();
    const { analyze, analyzeGeneral, gateway } = backendReturning();
    const unavailableLayout = { recommendations: [], modelError: null, layoutError: 'Temporary error' };
    analyzeGeneral.mockResolvedValueOnce(unavailableLayout).mockResolvedValueOnce(unavailableLayout);
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);

    const first = await repository.loadSession(capturedPage);
    const retry = await repository.loadSession(capturedPage, { forceAnalysis: true });
    const recovered = await repository.loadSession(capturedPage, { forceAnalysis: true });

    expect(first.versions[0].note).toContain(LAYOUT_UNCHECKED_NOTE);
    expect(retry.versions[0].note).toContain(LAYOUT_UNCHECKED_NOTE);
    expect(recovered.versions[0].note).not.toContain(LAYOUT_UNCHECKED_NOTE);
    expect(analyze).toHaveBeenCalledTimes(9);
    expect(analyzeGeneral).toHaveBeenCalledTimes(3);
  });

  it('retries a failed recheck on the next visit even when it previously saved a result', async () => {
    serveLesson();
    const { analyze, analyzeGeneral, gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);
    await repository.loadSession(capturedPage);

    analyzeGeneral.mockResolvedValueOnce({ recommendations: [], modelError: null, layoutError: 'Timeout' });
    const incomplete = await repository.loadSession(capturedPage, { forceAnalysis: true });
    expect(incomplete.versions[0].note).toContain(LAYOUT_UNCHECKED_NOTE);

    const reopened = createAnalysisReviewRepository(fallback, gateway, samplePage);
    const recovered = await reopened.loadSession(capturedPage);
    expect(recovered.versions[0].suggestions).toHaveLength(1);
    expect(recovered.versions[0].note).not.toContain(LAYOUT_UNCHECKED_NOTE);
    expect(analyze).toHaveBeenCalledTimes(6);
    expect(analyzeGeneral).toHaveBeenCalledTimes(3);
  });

  it('tries again when the first analysis failed, for example because the backend was down', async () => {
    serveLesson();
    const { analyze, analyzeGeneral, gateway } = backendReturning(new Error('down'), [ITALIC_IN_ACTION_TAB]);
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);

    const failed = await repository.loadSession(capturedPage);
    const retried = await repository.loadSession(capturedPage);

    expect(failed.versions.find((v) => v.id === 'dyslexia')?.suggestions).toHaveLength(0);
    expect(retried.versions.find((v) => v.id === 'dyslexia')?.suggestions).toHaveLength(1);
    expect(analyze).toHaveBeenCalledTimes(6); // three levels, twice
    // The general analysis did not fail, so its result (which can take the model minutes) is kept.
    expect(analyzeGeneral).toHaveBeenCalledTimes(1);
  });

  it('adds the level 2 suggestions to the dyslexia version, under ids that cannot clash with level 1', async () => {
    serveLesson();
    const { gateway, modelLevels } = backendReturning([ITALIC_IN_ACTION_TAB]);
    modelLevels[2] = [LONG_SENTENCE_IN_MINDS_ON_TAB]; // also "r1", like the level 1 recommendation

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    const { suggestions } = dyslexiaOf(session);
    expect(suggestions).toHaveLength(2);
    expect(suggestions[0].id).toContain('#italic_text:i-1:');
    expect(suggestions[1].id).toContain('#l2-long_sentence:p-1:');
    expect(suggestions[1].tabId).toBe('mindsOn');
    expect(new Set(suggestions.map((s) => s.id)).size).toBe(2);
  });

  it('keeps the rules and says so when a model level fails', async () => {
    serveLesson();
    const { gateway, modelLevels } = backendReturning([ITALIC_IN_ACTION_TAB]);
    modelLevels[2] = new Error('model down');

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    const dyslexia = dyslexiaOf(session);
    expect(dyslexia.suggestions).toHaveLength(1);
    expect(dyslexia.note).toContain(MODEL_UNAVAILABLE_NOTE);
    expect(dyslexia.note).not.toContain('model down');
  });

  it('keeps the rules and hides the technical reason when the model reports a modelError', async () => {
    serveLesson();
    const { gateway, analyze } = backendReturning();
    analyze.mockImplementation(async (_html, level = 1) =>
      level === 3
        ? { recommendations: [], modelError: 'MODEL_NAME is not set' }
        : { recommendations: level === 1 ? [ITALIC_IN_ACTION_TAB] : [], modelError: null },
    );

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    const dyslexia = dyslexiaOf(session);
    expect(dyslexia.suggestions).toHaveLength(1);
    expect(dyslexia.note).toContain(MODEL_UNAVAILABLE_NOTE);
    expect(dyslexia.note).not.toContain('MODEL_NAME');
    expect(console.warn).toHaveBeenCalledWith(expect.stringContaining('MODEL_NAME is not set'));
  });

  it('tells the reviewer in plain words when the language model was not reached, and keeps the details in the console', async () => {
    serveLesson();
    const { gateway, analyzeGeneral } = backendReturning([ITALIC_IN_ACTION_TAB]);
    analyzeGeneral.mockResolvedValue({
      recommendations: [],
      modelError: 'MODEL_NAME is not set',
      layoutError: null,
    });

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    const note = session.versions.find((v) => v.id === 'general')?.note ?? '';
    expect(note).toContain(MODEL_UNAVAILABLE_NOTE);
    expect(note).not.toContain('MODEL_NAME');
    expect(console.warn).toHaveBeenCalledWith(expect.stringContaining('MODEL_NAME is not set'));
  });

  it('retries missing model output after a reload and restores the successful version', async () => {
    serveLesson();
    const { analyze, analyzeGeneral, gateway } = backendReturning([ITALIC_IN_ACTION_TAB]);
    analyzeGeneral.mockResolvedValueOnce({
      recommendations: [],
      modelError: 'Unavailable',
      layoutError: null,
    });

    await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(capturedPage);
    const reopened = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    expect(reopened.versions.map((version) => version.suggestions.length)).toEqual([1, 1]);
    expect(analyze).toHaveBeenCalledTimes(3);
    expect(analyzeGeneral).toHaveBeenCalledTimes(2);
  });

  it('says in plain words when the layout was not checked, and keeps the details in the console', async () => {
    serveLesson();
    const { gateway, analyzeGeneral } = backendReturning([ITALIC_IN_ACTION_TAB]);
    analyzeGeneral.mockResolvedValue({
      recommendations: [],
      modelError: null,
      layoutError: 'net::ERR_CONNECTION_REFUSED',
    });

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    const note = session.versions.find((v) => v.id === 'general')?.note ?? '';
    expect(note).toContain(LAYOUT_UNCHECKED_NOTE);
    expect(note).not.toContain('ERR_CONNECTION_REFUSED');
    expect(console.warn).toHaveBeenCalledWith(expect.stringContaining('ERR_CONNECTION_REFUSED'));
  });

  it('says on every version that the suggestions could not be loaded, without the technical reason', async () => {
    serveLesson();
    const { gateway, analyzeGeneral } = backendReturning(new Error('connect ECONNREFUSED 127.0.0.1:8001'));
    analyzeGeneral.mockRejectedValue(new Error('connect ECONNREFUSED 127.0.0.1:8001'));

    const session = await createAnalysisReviewRepository(fallback, gateway, samplePage).loadSession(
      capturedPage,
    );

    for (const version of session.versions) {
      expect(version.note).toContain(ANALYSIS_UNAVAILABLE_NOTE);
      expect(version.note).not.toContain('ECONNREFUSED');
    }
  });

  it('keeps the other dyslexia suggestions when the CSS for one page-wide rule cannot be built, says so, and tries again', async () => {
    serveLesson();
    const pageWide: Recommendation = {
      ...ITALIC_IN_ACTION_TAB,
      id: 'r2',
      block_id: 'page',
      type: 'typography',
      original: '',
      suggestion: 'Use a sans-serif font.',
    };
    const { analyze, analyzeGeneral, gateway } = backendReturning(
      [ITALIC_IN_ACTION_TAB, pageWide],
      [ITALIC_IN_ACTION_TAB, pageWide],
    );
    gateway.adapt = vi
      .fn<AnalysisGateway['adapt']>()
      .mockRejectedValueOnce(new Error('500'))
      .mockResolvedValue({
        adaptedHtml: '',
        injectedCss: 'body { font-family: sans-serif; }',
        applied: [],
        skipped: [],
      });
    const repository = createAnalysisReviewRepository(fallback, gateway, samplePage);
    const dyslexiaOf = (session: Awaited<ReturnType<ReviewRepository['loadSession']>>) =>
      session.versions.find((v) => v.id === 'dyslexia');

    const first = dyslexiaOf(await repository.loadSession(capturedPage));
    expect(first?.suggestions.map((s) => s.title)).toEqual(['Italic text']);
    expect(first?.note).toContain(pageWideSkippedNote(1));
    expect(first?.note).not.toContain(ANALYSIS_UNAVAILABLE_NOTE);

    // The incomplete result is not kept, so coming back runs the dyslexia analysis again and finds the rule.
    const second = dyslexiaOf(await repository.loadSession(capturedPage));
    expect(second?.suggestions.map((s) => s.title)).toEqual(['Italic text', 'Font and text size']);
    expect(second?.note).not.toContain(pageWideSkippedNote(1));
    expect(analyze).toHaveBeenCalledTimes(6); // three levels, twice
    expect(analyzeGeneral).toHaveBeenCalledTimes(1);
  });

  it('counts the page-wide checks that were left out', () => {
    expect(pageWideSkippedNote(1)).toMatch(
      /^One page-wide check could not be previewed, so it is not listed\./,
    );
    expect(pageWideSkippedNote(2)).toMatch(
      /^2 page-wide checks could not be previewed, so they are not listed\./,
    );
  });
});

describe('findLessonFrame', () => {
  it('finds the learning activity lesson', () => {
    expect(findLessonFrame('<iframe id="la_iframe" src="frames/f0.html"></iframe>')).toBe('frames/f0.html');
  });

  it("does not take a course page's first lesson preview for the page", () => {
    const coursePage = `
      <iframe id="u1_l1_iframe" src="frames/f0.html"></iframe>
      <iframe id="u1_l2_iframe" src="frames/f1.html"></iframe>`;
    expect(findLessonFrame(coursePage)).toBeNull();
  });

  it('ignores a lesson frame that points anywhere but the copied frames', () => {
    expect(findLessonFrame('<iframe id="la_iframe" src="frames/../../x.html"></iframe>')).toBeNull();
  });
});
