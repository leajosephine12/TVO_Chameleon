import { useCallback, useEffect, useState } from 'react';
import type { ReviewedPage, ReviewSession, ReviewStatus } from '../domain/review';
import type { ReviewRepository } from './ports';

/**
 * Loads the review of a page and records decisions, undoing a decision that could not be saved.
 * `isLoading` is true from the moment the page changes until its review has arrived. Until then `session`
 * still holds the previous page's review, so callers must not show it as this page's.
 */
export function useReviewSession(repository: ReviewRepository, page: ReviewedPage, crawl = false) {
  const [session, setSession] = useState<ReviewSession | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loaded, setLoaded] = useState<{ page: ReviewedPage; crawl: boolean } | null>(null);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    repository
      .loadSession(page, { crawl })
      .then((review) => {
        if (cancelled) return;
        setSession(review);
        setLoaded({ page, crawl });
      })
      .catch(() => {
        if (cancelled) return;
        setError('The review could not be loaded.');
        setLoaded({ page, crawl });
      });
    return () => {
      cancelled = true;
    };
  }, [repository, page, crawl]);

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

  return { session, error, decide, isLoading: loaded?.page !== page || loaded?.crawl !== crawl };
}
