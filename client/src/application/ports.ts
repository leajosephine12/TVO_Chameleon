import type {
  Adaptation,
  Analysis,
  DyslexiaLevel,
  GeneralAdaptation,
  GeneralAnalysis,
  Recommendation,
} from '../domain/analysis';
import type { CaptureJob, PageCapture } from '../domain/capture';
import type { Decisions, ReviewedPage, ReviewSession } from '../domain/review';

/** What the app needs from a data source. A server-backed version implements this same interface. */
export interface ReviewRepository {
  loadSession(page: ReviewedPage, options?: { forceAnalysis?: boolean }): Promise<ReviewSession>;
  saveDecisions(decisions: Decisions): Promise<void>;
}

/** What the app needs from the capture tool. */
export interface CaptureGateway {
  listCaptures(): Promise<PageCapture[]>;
  startCapture(url: string): Promise<string>;
  getJob(jobId: string): Promise<CaptureJob>;
}

/** What the app needs from the analysis backend. All calls must be given the same HTML. */
export interface AnalysisGateway {
  /** Dyslexia analysis. Level 1 is the rules (fonts, spacing, colours, italics) with no model call. Levels 2 and 3 call the model. */
  analyze(html: string, level?: DyslexiaLevel): Promise<Analysis>;
  /** General accessibility. `url` is where the backend can open the same page to measure its layout. */
  analyzeGeneral(html: string, url: string): Promise<GeneralAnalysis>;
  analyzeCrawl(html: string, sourceUrl: string, snapshotPath: string): Promise<GeneralAnalysis>;
  /** Applies accepted or edited dyslexia recommendations of the given level. */
  adapt(html: string, recommendations: Recommendation[], level?: DyslexiaLevel): Promise<Adaptation>;
  /** Applies accepted or edited general accessibility recommendations. */
  adaptGeneral(html: string, recommendations: Recommendation[]): Promise<GeneralAdaptation>;
}
