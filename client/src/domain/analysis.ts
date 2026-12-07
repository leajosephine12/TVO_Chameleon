/**
 * What the analysis backend (backend/main.py) sends and receives. The field names are the backend's
 * `Recommendation` contract (dyslexia_engine/app/schemas.py), so they stay in snake_case.
 */
export type RecommendationStatus = 'pending' | 'accepted' | 'denied' | 'edited';

export type NavigationLink = [label: string, href: string | null];

export interface Recommendation {
  id: string;
  /** "<tag>-<n>": the n-th such tag in the analysed HTML, for example "p-4". "page" for page-wide rules. */
  block_id: string;
  /** For example "italic_text", "typography", "long_sentence". */
  type: string;
  original: string;
  suggestion: string;
  rationale: string;
  evidence: string;
  severity: 'low' | 'medium' | 'high';
  status: RecommendationStatus;
  /** The fields below are only set by the general accessibility analysis (backend/genui). */
  title?: string | null;
  /** "reading", "cognitive" or "wcag". */
  category?: string | null;
  change?: { action: string; expected_items?: NavigationLink[] } | null;
  /** The HTML that replaces the block once the change is applied, built by the backend's renderer. */
  preview_html?: string | null;
  /** CSS declarations for the block, for a style change such as "font-size: 16px; line-height: 1.5". */
  preview_css?: string | null;
  /** The other blocks a card covers, when one layout fix applies to several. The first is `block_id`. */
  more_changes?: { block_id: string }[];
  /** True for something that was measured but cannot be changed for the reader, such as a missing breadcrumb. */
  advice?: boolean;
  evidence_type?: 'page' | 'crawl';
  evidence_websites?: string[];
  evidence_pages?: string[];
}

export interface Analysis {
  recommendations: Recommendation[];
  /** Set when the model step failed: it could not be reached, gave unusable output or is set up wrongly. The rule-based recommendations are still there. */
  modelError: string | null;
}

export interface GeneralAnalysis extends Analysis {
  /** Set when the page could not be rendered, so text size, line spacing and line length were not checked. */
  layoutError: string | null;
  crawl?: CrawlReport;
}

export interface CrawlReport {
  enabled: boolean;
  page_count?: number;
  pages: string[];
  websites: string[];
  metrics: string[];
  warnings: { url: string; reason: string }[];
  report_findings?: { metric_id: string; detail: string; pages: string[] }[];
  navigation?: {
    entry_page: string;
    routes: { page: string; click_depth: number | null; path: string[]; top_level_items: number | null }[];
  };
}

/** 1 = CSS representation, 2 = plain-language text, 3 = structure and media. */
export type DyslexiaLevel = 1 | 2 | 3;

/** The result of applying the accepted recommendations. */
export interface Adaptation {
  /** The adapted page. Levels 2 and 3 change the HTML itself, so this is what to preview. */
  adaptedHtml: string;
  /** Level 1 only (empty for levels 2 and 3). Page-wide CSS rules. */
  injectedCss: string;
  applied: string[];
  /** Ids of recommendations that were not applied. */
  skipped: string[];
  /** Same skips with the backend's reason, for example "block contains links or inline formatting". */
  skippedDetails?: { id: string; reason?: string }[];
}

export interface GeneralAdaptation {
  adaptedHtml: string;
  applied: string[];
  skipped: string[];
}
