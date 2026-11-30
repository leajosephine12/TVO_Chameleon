import { useCallback, useEffect, useRef, useState } from 'react';
import type { ReviewedPage, ReviewSession, ReviewStatus } from '../domain/review';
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
    (suggestionId: string, status: ReviewStatus) => {
      const setStatus = (next: ReviewStatus | undefined) =>
        setSession((s) => s && { ...s, decisions: { ...s.decisions, [suggestionId]: next ?? 'open' } });
      const previous = session?.decisions[suggestionId];
      setError(null);
      setStatus(status);
      repository.saveDecision(suggestionId, status).catch(() => {
        setStatus(previous);
        setError('That decision could not be saved. Try again.');
      });
    },
    [repository, session],
  );

  return { session, error, decide, recheck, isLoading: loadedPageUrl !== page.url };
}
