import { useCallback, useEffect, useRef, useState } from 'react';
import { latestCapturePerLink, type PageCapture } from '../domain/capture';
import type { CaptureGateway } from './ports';

export interface CaptureProgress {
  status: 'idle' | 'running' | 'done' | 'error';
  log: string[];
  error: string | null;
}

const POLL_MS = 800;
const RECONNECT_MS = 3000;
const IDLE: CaptureProgress = { status: 'idle', log: [], error: null };

interface CaptureRefresh {
  gateway: CaptureGateway;
  completedDuringRequest: PageCapture[] | null;
  retryTimer?: ReturnType<typeof setTimeout>;
}

/** Lists earlier captures and runs new ones. `onCaptured` must be stable, as with useCallback. */
export function useCaptures(gateway: CaptureGateway, onCaptured: (capture: PageCapture) => void) {
  const [captures, setCaptures] = useState<PageCapture[]>([]);
  const [serverReachable, setServerReachable] = useState(true);
  const [progress, setProgress] = useState<CaptureProgress>(IDLE);
  const [jobId, setJobId] = useState<string | null>(null);

  const captureRefresh = useRef<CaptureRefresh | null>(null);
  // Opening the menu and reconnecting use the same request, even if both happen at once.
  const refresh = useCallback((): void => {
    const state = captureRefresh.current;
    if (!state || state.gateway !== gateway || state.completedDuringRequest) return;
    clearTimeout(state.retryTimer);
    const completed: PageCapture[] = [];
    state.completedDuringRequest = completed;
    gateway
      .listCaptures()
      .then((list) => {
        if (captureRefresh.current !== state) return;
        state.completedDuringRequest = null;
        // Use the server's current list and preserve captures that finished while it was being fetched.
        setCaptures(latestCapturePerLink([...list, ...completed]));
        setServerReachable(true);
      })
      .catch(() => {
        if (captureRefresh.current !== state) return;
        state.completedDuringRequest = null;
        setServerReachable(false);
        state.retryTimer = setTimeout(refresh, RECONNECT_MS);
      });
  }, [gateway]);

  useEffect(() => {
    const state: CaptureRefresh = { gateway, completedDuringRequest: null };
    captureRefresh.current = state;
    refresh();
    return () => {
      captureRefresh.current = null;
      clearTimeout(state.retryTimer);
    };
  }, [gateway, refresh]);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    const poll = () =>
      gateway
        .getJob(jobId)
        .then((job) => {
          if (cancelled) return;
          setProgress({ status: job.status, log: job.log, error: job.error });
          if (job.status === 'running') {
            timer = setTimeout(poll, POLL_MS);
            return;
          }
          setJobId(null);
          const { capture } = job;
          if (capture) {
            captureRefresh.current?.completedDuringRequest?.push(capture);
            setCaptures((list) => latestCapturePerLink([capture, ...list]));
            onCaptured(capture);
          }
        })
        .catch(() => {
          if (cancelled) return;
          setJobId(null);
          setProgress((p) => ({ ...p, status: 'error', error: 'Lost contact with the capture server.' }));
        });
    void poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [gateway, jobId, onCaptured]);

  const startCapture = useCallback(
    (url: string) => {
      setProgress({ status: 'running', log: [], error: null });
      gateway
        .startCapture(url)
        .then((id) => {
          setServerReachable(true);
          setJobId(id);
        })
        .catch((e: Error) => setProgress({ status: 'error', log: [], error: e.message }));
    },
    [gateway],
  );

  return { captures, serverReachable, progress, startCapture, refresh };
}
