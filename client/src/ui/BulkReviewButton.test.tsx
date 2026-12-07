import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import type { Decisions, ReviewVersion } from '../domain/review';
import { sampleVersions } from '../infrastructure/sampleSession';
import { BulkReviewButton } from './BulkReviewButton';

it('confirms only applicable changes and switches to Deselect All while Advice is still open', () => {
  const [sample] = sampleVersions[0].suggestions;
  const version: ReviewVersion = {
    ...sampleVersions[0],
    suggestions: [
      { ...sample, id: 'change', patches: [{ kind: 'css', css: 'p { color: black; }' }] },
      { ...sample, id: 'advice', adviceOnly: true, patches: [] },
      { ...sample, id: 'no-preview', patches: [] },
    ],
  };
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
  const onDecide = vi.fn();
  const container = document.createElement('div');
  const root = createRoot(container);
  const render = (decisions: Decisions) =>
    act(() =>
      root.render(
        <BulkReviewButton version={version} decisions={decisions} isLoading={false} onDecide={onDecide} />,
      ),
    );

  try {
    render({});
    const action = container.querySelector<HTMLButtonElement>('.bulk-review-action')!;
    expect(action.textContent).toBe('Apply All');
    act(() => action.click());
    expect(confirm).toHaveBeenLastCalledWith('Approve 1 suggestion?');
    expect(onDecide).not.toHaveBeenCalled();
    act(() => action.click());
    expect(onDecide).toHaveBeenCalledTimes(1);
    expect(onDecide).toHaveBeenCalledWith(['change'], 'approved');

    render({ change: 'approved' });
    expect(action.textContent).toBe('Deselect All');
  } finally {
    act(() => root.unmount());
    confirm.mockRestore();
    vi.unstubAllGlobals();
  }
});
