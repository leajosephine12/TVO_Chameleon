import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import type { PageCapture } from '../domain/capture';
import type { CaptureGateway } from './ports';
import { useCaptures } from './useCaptures';

const oldCapture: PageCapture = {
  id: 'old',
  title: 'Old',
  sourceUrl: 'https://tvolearn.com/old',
  capturedAt: '2026-12-01T00:00:00Z',
  pageUrl: '/snapshots/old/index.html',
};
const newCapture: PageCapture = {
  id: 'new',
  title: 'New',
  sourceUrl: 'https://tvolearn.com/new',
  capturedAt: '2026-12-02T00:00:00Z',
  pageUrl: '/snapshots/new/index.html',
};

it('shares the reconnect request and keeps only concurrent completions alongside the fresh list', async () => {
  vi.useFakeTimers();
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  let resolveReconnect!: (list: PageCapture[]) => void;
  let resolveRefresh!: (list: PageCapture[]) => void;
  const reconnect = new Promise<PageCapture[]>((resolve) => (resolveReconnect = resolve));
  const freshList = new Promise<PageCapture[]>((resolve) => (resolveRefresh = resolve));
  const listCaptures = vi
    .fn<CaptureGateway['listCaptures']>()
    .mockRejectedValueOnce(new Error('Offline'))
    .mockReturnValueOnce(reconnect)
    .mockReturnValueOnce(freshList);
  const gateway: CaptureGateway = {
    listCaptures,
    startCapture: async () => 'job',
    getJob: async () => ({ status: 'done', log: [], error: null, capture: newCapture }),
  };
  const onCaptured = vi.fn();
  let hook!: ReturnType<typeof useCaptures>;
  function Harness() {
    hook = useCaptures(gateway, onCaptured);
    return null;
  }
  const root = createRoot(document.createElement('div'));
  try {
    await act(async () => root.render(<Harness />));
    expect(hook.serverReachable).toBe(false);

    act(() => {
      vi.advanceTimersByTime(3000);
    });
    act(() => hook.refresh());
    expect(listCaptures).toHaveBeenCalledTimes(2);
    await act(async () => resolveReconnect([oldCapture]));
    expect(hook.serverReachable).toBe(true);
    expect(hook.captures).toEqual([oldCapture]);

    act(() => hook.refresh());
    await act(async () => hook.startCapture(newCapture.sourceUrl));
    expect(onCaptured).toHaveBeenCalledWith(newCapture);
    await act(async () => resolveRefresh([]));
    expect(hook.captures).toEqual([newCapture]);
  } finally {
    act(() => root.unmount());
    vi.unstubAllGlobals();
    vi.useRealTimers();
  }
});
