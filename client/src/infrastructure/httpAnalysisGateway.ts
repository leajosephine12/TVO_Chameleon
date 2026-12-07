import type { AnalysisGateway } from '../application/ports';
import type { CrawlReport, DyslexiaLevel, Recommendation } from '../domain/analysis';
import { requestJson } from './requestJson';

interface AnalyzeResponse {
  recommendations: Recommendation[];
  model_error: string | null;
}

// Level 1 skips are plain ids. Level 2/3 skips are objects with a reason.
type RawSkipped = string | { id?: string; block_id?: string; reason?: string };

interface AdaptedResponse {
  adapted_html: string;
  injected_css?: string; // level 1 only
  applied: string[];
  skipped: RawSkipped[];
}

interface AdaptedGeneralResponse {
  adapted_html: string;
  applied?: string[];
  skipped?: RawSkipped[];
}

const postJson = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json' },
  body: JSON.stringify(body),
});

const normalizeSkipped = (items: RawSkipped[] = []): { id: string; reason?: string }[] =>
  items.map((s) =>
    typeof s === 'string' ? { id: s } : { id: s.id ?? s.block_id ?? 'unknown', reason: s.reason },
  );

async function generalAnalysis(body: object) {
  const response = await requestJson<AnalyzeResponse & { layout_error: string | null; crawl?: CrawlReport }>(
    '/backend/analyze_general',
    postJson(body),
  );
  return {
    recommendations: response.recommendations,
    modelError: response.model_error,
    layoutError: response.layout_error,
    crawl: response.crawl,
  };
}

/** Talks to the analysis backend through the capture server's /backend forwarding (see backendProxy.js). */
export function createHttpAnalysisGateway(): AnalysisGateway {
  return {
    analyze: async (html: string, level: DyslexiaLevel = 1) => {
      // Only level 1 is rules-only. Levels 2 and 3 need the model call.
      const body = level === 1 ? { html, level, rules_only: true } : { html, level };
      const response = await requestJson<AnalyzeResponse>('/backend/analyze', postJson(body));
      return { recommendations: response.recommendations, modelError: response.model_error };
    },
    analyzeGeneral: (html, url) => generalAnalysis({ html, url, render: true }),
    analyzeCrawl: (html, sourceUrl, snapshotPath) =>
      generalAnalysis({ html, crawl_url: sourceUrl, crawl_snapshot_path: snapshotPath, crawl_only: true }),
    adapt: async (html: string, recommendations: Recommendation[], level: DyslexiaLevel = 1) => {
      const response = await requestJson<AdaptedResponse>(
        '/backend/adapted',
        postJson({ html, recommendations, level }),
      );
      const details = normalizeSkipped(response.skipped);
      return {
        adaptedHtml: response.adapted_html,
        injectedCss: response.injected_css ?? '',
        applied: response.applied,
        skipped: details.map((d) => d.id),
        skippedDetails: details,
      };
    },

    adaptGeneral: async (html: string, recommendations: Recommendation[]) => {
      const response = await requestJson<AdaptedGeneralResponse>(
        '/backend/adapted_general',
        postJson({ html, recommendations }),
      );
      return {
        adaptedHtml: response.adapted_html,
        applied: response.applied ?? [],
        skipped: normalizeSkipped(response.skipped).map((d) => d.id),
      };
    },
  };
}
