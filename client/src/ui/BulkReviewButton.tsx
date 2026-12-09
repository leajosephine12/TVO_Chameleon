import { useId, useRef, useState } from 'react';
import { statusOf, type Decisions, type ReviewStatus, type ReviewVersion } from '../domain/review';

const actions = {
  apply: { label: 'Apply All', match: 'open', status: 'approved' },
  deselect: { label: 'Deselect All', match: 'reviewed', status: 'open' },
  approvals: { label: 'Deselect Approvals', match: 'approved', status: 'open' },
  rejections: { label: 'Deselect Rejections', match: 'rejected', status: 'open' },
} as const;

type ActionId = keyof typeof actions;
const actionIds = Object.keys(actions) as ActionId[];

interface Props {
  version: ReviewVersion;
  decisions: Decisions;
  isLoading: boolean;
  onDecide: (suggestionIds: string[], status: ReviewStatus) => void;
}

export function BulkReviewButton({ version, decisions, isLoading, onDecide }: Props) {
  const [choice, setChoice] = useState<{ version: ReviewVersion; decisions: Decisions; action: ActionId }>();
  const [isOpen, setIsOpen] = useState(false);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const optionsId = useId();
  const menuOpen = isOpen && !isLoading;

  const applicable = version.suggestions.filter(
    (suggestion) => !suggestion.adviceOnly && suggestion.patches.length > 0,
  );
  const fullyReviewed =
    applicable.length > 0 && applicable.every(({ id }) => statusOf(decisions, id) !== 'open');
  const defaultAction = fullyReviewed ? 'deselect' : 'apply';
  const actionId =
    choice?.version === version && choice.decisions === decisions ? choice.action : defaultAction;
  const action = actions[actionId];
  const candidates = actionId === 'apply' ? applicable : version.suggestions;
  const targetIds = candidates.flatMap(({ id }) => {
    const status = statusOf(decisions, id);
    return (action.match === 'reviewed' ? status !== 'open' : status === action.match) ? [id] : [];
  });

  function choose(nextAction: ActionId) {
    setChoice({ version, decisions, action: nextAction });
    setIsOpen(false);
    toggleRef.current?.focus();
  }

  function run() {
    if (actionId === 'apply') {
      const count = targetIds.length;
      if (!window.confirm(`Approve ${count} ${count === 1 ? 'suggestion' : 'suggestions'}?`)) return;
    }
    setChoice(undefined);
    setIsOpen(false);
    onDecide(targetIds, action.status);
  }

  return (
    <div
      className="bulk-review"
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setIsOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Escape' || !menuOpen) return;
        event.stopPropagation();
        setIsOpen(false);
        toggleRef.current?.focus();
      }}
    >
      <button
        type="button"
        className="bulk-review-action"
        disabled={isLoading || targetIds.length === 0}
        onClick={run}
      >
        {action.label}
      </button>
      <button
        ref={toggleRef}
        type="button"
        className="bulk-review-toggle"
        aria-label="Bulk review options"
        aria-expanded={menuOpen}
        aria-controls={optionsId}
        disabled={isLoading || version.suggestions.length === 0}
        onClick={() => setIsOpen((open) => !open)}
      >
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="m4 6 4 4 4-4"
            stroke="currentColor"
            strokeWidth="1.75"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      </button>
      <div
        id={optionsId}
        className="bulk-review-options"
        aria-label="Bulk review actions"
        role="group"
        hidden={!menuOpen}
      >
        {actionIds.map((id) => (
          <button key={id} type="button" aria-pressed={actionId === id} onClick={() => choose(id)}>
            {actions[id].label}
          </button>
        ))}
      </div>
    </div>
  );
}
