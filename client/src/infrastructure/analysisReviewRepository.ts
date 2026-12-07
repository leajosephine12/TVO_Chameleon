import type { AnalysisGateway, ReviewRepository } from '../application/ports';
import type { CrawlReport, Recommendation } from '../domain/analysis';
import { standardLessonTabs, type ReviewedPage, type ReviewVersion, type Suggestion } from '../domain/review';
import { indexBlocks, normalizeHtml, readLessonTabs } from './pageBlocks';
import {
  isAddition,
  PART,
  isPageWide,
  stableRecommendationIds,
  suggestionsFromGeneralRecommendations,
  suggestionsFromRecommendations,
} from './recommendationSuggestions';
import { additionPatches } from './levelThreePatches';

/**
 * What reviewers read when part of the analysis is missing. The technical reason (an unset model name, a
 * refused connection) means nothing to a reviewer, so it goes to the browser console for developers instead.
 */
export const MODEL_UNAVAILABLE_NOTE =
  'Wording suggestions are missing because the language model could not be reached. Only the measured layout fixes are shown.';
export const LAYOUT_UNCHECKED_NOTE =
  'Text size, line spacing and line length were not checked, because the backend could not open the page.';
export const ANALYSIS_UNAVAILABLE_NOTE =
  'Suggestions could not be loaded for this page because the analysis service did not answer. You can still view the page.';
/** Shown when some page-wide checks were found but their change could not be previewed, so they are not listed. */
export const pageWideSkippedNote = (count: number): string =>
  `${count === 1 ? 'One page-wide check' : `${count} page-wide checks`} could not be previewed, so ${
    count === 1 ? 'it is' : 'they are'
  } not listed. ${count === 1 ? 'It' : 'They'} will be tried again when you come back to this page.`;

/** What the backend is given to build a page-wide rule's CSS. That CSS does not depend on the page. */
const STUB_PAGE = '<html><head></head><body><p>Text</p></body></html>';

/**
 * The general and dyslexia analyses have separate caches. The dyslexia result combines all three levels.
 */
const GENERAL_VERSION_ID = 'general';
const DYSLEXIA_VERSION_ID = 'dyslexia';
const CRAWL_CACHE_ID = 'general-crawl-v2';
// Earlier cached results predate the expanded General metrics and three-level Dyslexia analysis.
const STORAGE_PREFIX = 'tvo-chameleon:capture-analysis:v2:';

/** What one of the two analyses found for its version, or the reason there is nothing. */
interface Found {
  suggestions: Suggestion[];
  note: string;
  crawl?: CrawlReport;
  /**
   * True when the result is incomplete: the analysis could not be run at all, or part of it failed. It is not
   * kept, so the next visit to the page tries again.
   */
  retry?: boolean;
}

const notRun = (error: unknown): Found => {
  console.warn('The analysis could not be run:', error);
  return { suggestions: [], note: ANALYSIS_UNAVAILABLE_NOTE, retry: true };
};

function readSavedAnalysis(key: string): Found | undefined {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? 'null') as Found | null;
    if (saved && !saved.retry && Array.isArray(saved.suggestions) && typeof saved.note === 'string') {
      return saved;
    }
  } catch {
    // An invalid entry or unavailable storage is a cache miss.
  }
}

function saveAnalysis(key: string, found: Found): void {
  try {
    if (found.retry) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(found));
  } catch {
    // The result remains usable in memory if storage is full or unavailable.
  }
}

/** What a page's suggestions need besides the change itself: the page they are on and its lesson tabs. */
interface Placement {
  pageUrl: string;
  knownTabIds: Set<string>;
}

/**
 * Gives each suggestion its final id and lesson tab.
 *
 * Decisions are kept for all pages together and must survive a new analysis of the same page, so each id is
 * the page plus an id built from what the recommendation is (see stableRecommendationIds). `idPrefix` keeps
 * the two analyses apart, so a decision on one version never marks a suggestion of the other.
 * A block in a panel with no tab link has no tab to show it under, so it counts as whole-page.
 */
function placed(
  suggestions: Suggestion[],
  recommendations: Recommendation[],
  { pageUrl, knownTabIds }: Placement,
  idPrefix = '',
): Suggestion[] {
  const stableIds = stableRecommendationIds(recommendations);
  // One recommendation can be several cards, one per lesson tab ("r3", "r3@2"); the part after the id is kept.
  const stable = (id: string) => {
    const [recId, part] = id.split(PART);
    return (stableIds.get(recId) ?? recId) + (part ? PART + part : '');
  };
  return suggestions.map((s) => ({
    ...s,
    id: `${pageUrl}#${idPrefix}${stable(s.id)}`,
    tabId: s.tabId && knownTabIds.has(s.tabId) ? s.tabId : null,
  }));
}

const fetchText = async (url: string): Promise<string> => {
  const response = await fetch(url);
  if (!response.ok) throw new Error(`The page could not be loaded (${response.status}).`);
  return response.text();
};

/**
 * The `src` of the frame that holds a captured lesson, such as "frames/f0.html", or null if the page has none.
 * The capture tool copies embedded lessons next to the page, and the lesson is what the backend should read.
 *
 * Only the learning-activity lesson (the frame with id "la_iframe", as in lessonFrame.js on the server)
 * counts. Course pages embed many lesson previews and other pages embed widgets; those pages are reviewed
 * as themselves, not as whichever embed happens to come first.
 */
export function findLessonFrame(pageHtml: string): string | null {
  const frame = new DOMParser()
    .parseFromString(pageHtml, 'text/html')
    .querySelector('iframe#la_iframe[src^="frames/"]');
  const src = frame?.getAttribute('src') ?? null;
  return src && /^frames\/f\d+\.html$/.test(src) ? src : null;
}

function originalPageUrl(html: string, fallback?: string): string | undefined {
  const doc = new DOMParser().parseFromString(html, 'text/html');
  for (const source of [doc.documentElement.getAttribute('data-captured-from'), fallback]) {
    if (!source) continue;
    try {
      const url = new URL(source);
      if (['http:', 'https:'].includes(url.protocol) && !url.username && !url.password) return url.href;
    } catch {
      // Fall back to the Capture metadata if the document source is invalid.
    }
  }
}

function withCrawl(general: Found, crawl: Found, html: string): Found {
  const suggestions = [...general.suggestions];
  const doc = new DOMParser().parseFromString(html, 'text/html');
  const replacementTarget = (suggestion: Suggestion) =>
    suggestion.targetSelector && suggestion.patches.some(({ kind }) => kind !== 'css')
      ? doc.querySelector(suggestion.targetSelector)
      : null;
  const baseTargets = general.suggestions.map(replacementTarget).filter((target) => target !== null);
  for (const suggestion of crawl.suggestions) {
    const patches = JSON.stringify(suggestion.patches);
    const duplicate = suggestions.findIndex((existing) => JSON.stringify(existing.patches) === patches);
    if (duplicate !== -1) {
      suggestions[duplicate] = { ...suggestions[duplicate], crawlEvidence: suggestion.crawlEvidence };
      continue;
    }
    // Keep the existing single-page approval path if the two analyses could replace the same content.
    const target = replacementTarget(suggestion);
    if (target && baseTargets.some((existing) => existing.contains(target) || target.contains(existing)))
      continue;
    suggestions.push(suggestion);
  }
  return { ...general, suggestions, crawl: crawl.crawl };
}
/**
 * Builds the review of a captured page from what the analysis backend finds in it.
 * Pages without an analysis (the sample page) and decisions come from `fallback`.
 */
export function createAnalysisReviewRepository(
  fallback: ReviewRepository,
  analysis: AnalysisGateway,
  samplePage: ReviewedPage,
): ReviewRepository {
  /** Splits a page URL into the folder it is in, so a frame's relative `src` can be loaded. */
  const folderOf = (pageUrl: string) => pageUrl.slice(0, pageUrl.lastIndexOf('/') + 1);

  /** Level 1: the rules. Page-wide ones are previewed with the CSS the backend would inject. */
  async function ruleSuggestions(html: string, placement: Placement): Promise<Found> {
    const { recommendations } = await analysis.analyze(html, 1);

    // Page-wide rules are previewed with the CSS the backend would inject for each of them. One rule whose CSS
    // could not be built is left out (it has nothing to preview); it must not take the other suggestions with it.
    // The panel says how many were left out, and the next visit tries them again.
    const pageCss: Record<string, string> = {};
    let skipped = 0;
    await Promise.all(
      recommendations.filter(isPageWide).map(async (rec) => {
        try {
          const adaptation = await analysis.adapt(STUB_PAGE, [{ ...rec, status: 'accepted' }], 1);
          pageCss[rec.id] = adaptation.injectedCss;
        } catch (error) {
          skipped += 1;
          console.warn(`The CSS for "${rec.type}" could not be built, so it is left out:`, error);
        }
      }),
    );

    const suggestions = suggestionsFromRecommendations(recommendations, indexBlocks(html), pageCss);
    return {
      suggestions: placed(suggestions, recommendations, placement),
      note: skipped > 0 ? pageWideSkippedNote(skipped) : '',
      retry: skipped > 0,
    };
  }

  /** Gives each level 3 addition the patches that make it show in the preview. */
  async function withAdditionPatches(
    html: string,
    recommendations: Recommendation[],
    suggestions: Suggestion[],
  ): Promise<Suggestion[]> {
    const blocks = indexBlocks(html);
    const original = new DOMParser().parseFromString(html, 'text/html');
    return Promise.all(
      suggestions.map(async (s) => {
        const rec = recommendations.find((r) => r.id === s.id);
        if (!rec || !isAddition(rec)) return s;
        try {
          const { adaptedHtml, applied } = await analysis.adapt(html, [{ ...rec, status: 'accepted' }], 3);
          if (!applied.includes(rec.id)) {
            console.info('LEVEL3 NOT APPLIED', rec.id, rec.type, applied);
            return s;
          }
          const adapted = new DOMParser().parseFromString(adaptedHtml, 'text/html');
          const patches = additionPatches(rec, original, adapted, blocks);
          console.info(
            'LEVEL3 PATCHES',
            rec.type,
            patches.map((p) => ({ kind: p.kind, selector: 'selector' in p ? p.selector : null })),
          );
          return { ...s, patches };
        } catch (error) {
          console.warn(`Level 3 preview for ${rec.type} could not be built:`, error);
          return s;
        }
      }),
    );
  }

  /** Levels 2 and 3: the model's suggestions. Each level has its own ids, so the two never collide. */
  async function modelSuggestions(html: string, placement: Placement, level: 2 | 3): Promise<Found> {
    const { recommendations, modelError } = await analysis.analyze(html, level);
    if (modelError) console.warn(`Dyslexia level ${level}: language model step failed: ${modelError}`);

    let suggestions = suggestionsFromRecommendations(recommendations, indexBlocks(html), {});
    if (level === 3) suggestions = await withAdditionPatches(html, recommendations, suggestions);
    console.info(
      `Dyslexia level ${level}: ${recommendations.length} recommendations, ${suggestions.length} shown`,
      [...new Set(recommendations.map((rec) => rec.type))],
    );

    return {
      suggestions: placed(suggestions, recommendations, placement, `l${level}-`),
      note: modelError ? MODEL_UNAVAILABLE_NOTE : '',
      retry: Boolean(modelError),
    };
  }

  /** The dyslexia version: rules plus the two model levels. A slow or failed model level never removes the rules. */
  async function dyslexiaSuggestions(html: string, placement: Placement): Promise<Found> {
    const [rules, text, structure] = await Promise.allSettled([
      ruleSuggestions(html, placement),
      modelSuggestions(html, placement, 2),
      modelSuggestions(html, placement, 3),
    ]);
    // The rules are the base. If they fail, the whole version counts as not run, so the next visit retries.
    if (rules.status === 'rejected') throw rules.reason;

    const levels = [rules.value];
    const notes: string[] = rules.value.note ? [rules.value.note] : [];
    let retry = Boolean(rules.value.retry);
    for (const level of [text, structure]) {
      if (level.status === 'fulfilled') {
        levels.push(level.value);
        if (level.value.note) notes.push(level.value.note);
        retry ||= Boolean(level.value.retry);
      } else {
        console.warn('A dyslexia model level could not be run:', level.reason);
        notes.push(MODEL_UNAVAILABLE_NOTE);
        retry = true;
      }
    }
    return {
      suggestions: levels.flatMap((l) => l.suggestions),
      note: [...new Set(notes)].join(' '),
      retry,
    };
  }

  async function generalSuggestions(html: string, htmlUrl: string, placement: Placement): Promise<Found> {
    const absoluteUrl = new URL(htmlUrl, window.location.origin).href;
    const { recommendations, modelError, layoutError } = await analysis.analyzeGeneral(html, absoluteUrl);

    const suggestions = suggestionsFromGeneralRecommendations(recommendations, indexBlocks(html));
    if (modelError) console.warn(`Language model step failed: ${modelError}`);
    if (layoutError) console.warn(`Layout check could not open the page: ${layoutError}`);
    const notes = [modelError && MODEL_UNAVAILABLE_NOTE, layoutError && LAYOUT_UNCHECKED_NOTE];
    return {
      suggestions: placed(suggestions, recommendations, placement, `${GENERAL_VERSION_ID}-`),
      note: notes.filter(Boolean).join(' '),
      retry: Boolean(modelError || layoutError),
    };
  }

  async function crawlSuggestions(
    html: string,
    sourceUrl: string,
    snapshotPath: string,
    placement: Placement,
  ): Promise<Found> {
    const warning = (reason: string) => ({ url: new URL(sourceUrl).origin, reason });
    try {
      const result = await analysis.analyzeCrawl(html, sourceUrl, snapshotPath);
      const { recommendations, modelError, crawl } = result;
      if (!crawl?.enabled) throw new Error('Crawl report was missing.');
      const suggestions = suggestionsFromGeneralRecommendations(recommendations, indexBlocks(html));
      return {
        suggestions: placed(suggestions, recommendations, placement, `${GENERAL_VERSION_ID}-`),
        note: '',
        retry: Boolean(modelError),
        crawl: modelError
          ? { ...crawl, warnings: [...crawl.warnings, warning('Crawl suggestions could not be generated.')] }
          : crawl,
      };
    } catch (error) {
      console.warn('Related pages could not be checked:', error);
      return {
        suggestions: [],
        note: '',
        retry: true,
        crawl: {
          enabled: true,
          pages: [],
          websites: [],
          metrics: [],
          warnings: [warning('The related-page analysis did not respond.')],
        },
      };
    }
  }

  // Share in-flight work and keep results usable even if browser storage is unavailable.
  const results = new Map<string, Promise<Found>>();
  function analyseVersion(
    pageUrl: string,
    versionId: string,
    forceAnalysis: boolean,
    run: () => Promise<Found>,
  ): Promise<Found> {
    // Each capture has a new URL, including when the same source page is captured again.
    const key = `${STORAGE_PREFIX}${pageUrl}#${versionId}`;
    if (!forceAnalysis) {
      const existing = results.get(key);
      if (existing) return existing;
      const saved = readSavedAnalysis(key);
      if (saved) {
        const result = Promise.resolve(saved);
        results.set(key, result);
        return result;
      }
    }
    const result = run()
      .catch(notRun)
      .then((found) => {
        // An older request may finish after a recheck. Only the current result can update the cache.
        if (results.get(key) === result) {
          if (found.retry) results.delete(key);
          saveAnalysis(key, found);
        }
        return found;
      });
    results.set(key, result);
    return result;
  }

  /** Loads the page, dyslexia and related-page results independently for the same captured HTML. */
  async function analysePage(page: ReviewedPage, forceAnalysis: boolean) {
    const pageHtml = await fetchText(page.url);
    const targetFrame = findLessonFrame(pageHtml);
    const htmlUrl = targetFrame ? folderOf(page.url) + targetFrame : page.url;
    // Both the backend and indexBlocks count tags in this exact string, so their block ids always agree.
    const html = normalizeHtml(targetFrame ? await fetchText(htmlUrl) : pageHtml);

    const lessonTabs = standardLessonTabs(readLessonTabs(html));
    const placement = { pageUrl: page.url, knownTabIds: new Set(lessonTabs.map((tab) => tab.id)) };
    const sourceUrl = originalPageUrl(html, page.sourceUrl);
    const [general, dyslexia, crawl] = await Promise.all([
      analyseVersion(page.url, GENERAL_VERSION_ID, forceAnalysis, () =>
        generalSuggestions(html, htmlUrl, placement),
      ),
      analyseVersion(page.url, DYSLEXIA_VERSION_ID, forceAnalysis, () =>
        dyslexiaSuggestions(html, placement),
      ),
      sourceUrl
        ? analyseVersion(page.url, CRAWL_CACHE_ID, forceAnalysis, () =>
            crawlSuggestions(html, sourceUrl, new URL(htmlUrl, window.location.origin).pathname, placement),
          )
        : undefined,
    ]);
    return {
      targetFrame,
      lessonTabs,
      found: {
        [GENERAL_VERSION_ID]: crawl ? withCrawl(general, crawl, html) : general,
        [DYSLEXIA_VERSION_ID]: dyslexia,
      } as Record<string, Found>,
    };
  }

  /** Puts what each analysis found (or why there is nothing) into its own version. */
  const withAnalysis = (versions: ReviewVersion[], found: Record<string, Found>) =>
    versions.map((v) =>
      found[v.id]
        ? {
            ...v,
            suggestions: found[v.id].suggestions,
            note: `${v.note} ${found[v.id].note}`.trim(),
            crawl: found[v.id].crawl,
          }
        : v,
    );

  return {
    loadSession: async (page, { forceAnalysis = false } = {}) => {
      const base = await fallback.loadSession(page);
      if (page.url === samplePage.url) return base;

      const blankVersions = base.versions.map((v) => ({
        ...v,
        suggestions: [],
      }));
      try {
        const { targetFrame, lessonTabs, found } = await analysePage(page, forceAnalysis);
        return { ...base, targetFrame, lessonTabs, versions: withAnalysis(blankVersions, found) };
      } catch (error) {
        // Without the captured page there is nothing to analyse, so say what is missing instead of failing.
        const notAnalysed = notRun(error);
        return {
          ...base,
          versions: withAnalysis(blankVersions, {
            [GENERAL_VERSION_ID]: notAnalysed,
            [DYSLEXIA_VERSION_ID]: notAnalysed,
          }),
        };
      }
    },
    saveDecisions: fallback.saveDecisions,
  };
}
