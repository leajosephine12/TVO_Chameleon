import { useCallback, useEffect, useRef, useState } from 'react';
import type { Decisions, ReviewedPage, ReviewSession, ReviewStatus } from '../domain/review';
import type { ReviewRepository } from './ports';

/**
 * Loads the review of a page and records decisions, undoing a decision that could not be saved.
 * Until a load or recheck finishes, `session` still holds the last review that arrived.
 */
export function useReviewSession(repository: ReviewRepository, page: ReviewedPage) {
  const [session, setSession] = useState<ReviewSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loadedPageUrl, setLoadedPageUrl] = useState<string | null>(null);
  const activeLoad = useRef(0);

  const load = useCallback(
    async (forceAnalysis = false) => {
      const request = ++activeLoad.current;
      setLoadedPageUrl(null);
      setError(null);
      try {
        const loaded = await repository.loadSession(page, { forceAnalysis });
        if (request !== activeLoad.current) return;
        setSession(loaded);
      } catch {
        if (request !== activeLoad.current) return;
        setError('The review could not be loaded.');
        // Keep the panel's version layout without showing stale suggestions for the failed page.
        setSession(
          (previous) =>
            previous && {
              ...previous,
              targetFrame: null,
              lessonTabs: [],
              versions: previous.versions.map((version) => ({
                ...version,
                suggestions: [],
                crawl: undefined,
              })),
            },
        );
      }
      setLoadedPageUrl(page.url);
    },
    [repository, page],
  );

  useEffect(() => {
    void load();
    return () => {
      activeLoad.current++;
    };
  }, [load]);

  const recheck = () => void load(true);

  const decide = useCallback(
    (suggestionIds: string[], status: ReviewStatus) => {
      if (suggestionIds.length === 0) return;
      const changes: Decisions = Object.fromEntries(suggestionIds.map((id) => [id, status]));
      const previous: Decisions = Object.fromEntries(
        suggestionIds.map((id) => [id, session?.decisions[id] ?? 'open']),
      );
      const setDecisions = (decisions: Decisions) =>
        setSession((s) => s && { ...s, decisions: { ...s.decisions, ...decisions } });
      setError(null);
      setDecisions(changes);
      repository.saveDecisions(changes).catch(() => {
        setDecisions(previous);
        setError(
          suggestionIds.length === 1
            ? 'That decision could not be saved. Try again.'
            : 'Those decisions could not be saved. Try again.',
        );
      });
    },
    [repository, session],
  );

  return { session, error, decide, recheck, isLoading: loadedPageUrl !== page.url };
}
