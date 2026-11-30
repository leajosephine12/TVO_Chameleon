import { afterEach, expect, it, vi } from 'vitest';
import { createLocalReviewRepository } from './localReviewRepository';

const page = { url: '/sample.html', label: 'Sample' };

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

it('rejects a failed batch write and preserves the previous decisions', async () => {
  const repository = createLocalReviewRepository(page, []);
  await repository.saveDecisions({ first: 'approved' });
  vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
    throw new DOMException('Storage is full', 'QuotaExceededError');
  });

  await expect(repository.saveDecisions({ first: 'open', second: 'approved' })).rejects.toMatchObject({
    name: 'QuotaExceededError',
  });
  expect((await repository.loadSession(page)).decisions).toEqual({ first: 'approved' });
});
