/**
 * Immutable workbench store (FE-04 subset for M0).
 *
 * The Worker snapshot is the source of truth; this store only caches the last known
 * state plus a little UI state (selection, notices, locally observed `opened`).
 * Nothing here ever mutates a Job's state.
 */

import type { DailyIssue, Health, Job, Queues, Snapshot } from '../contracts/types';
import type { ScenarioId } from '../fixtures';

export type WorkbenchStatus =
  | 'idle'
  | 'loading'
  | 'ready'
  | 'contract_mismatch'
  | 'unavailable';

export interface Notice {
  kind: 'info' | 'error';
  text: string;
}

export interface WorkbenchState {
  scenario: ScenarioId;
  bridgeKind: 'fake' | 'file';
  status: WorkbenchStatus;
  issues: DailyIssue[];
  jobs: Job[];
  queues: Queues | null;
  health: Health | null;
  selectedCandidateId: string | null;
  lastSeq: number;
  seenEventIds: string[];
  notice: Notice | null;
  pendingCommands: string[];
  /** Local observation only: opening a PDF reports `opened`, never `finished`. */
  openedKeys: string[];
  contractDetail: string | null;
}

export type WorkbenchAction =
  | { type: 'scenario/changed'; scenario: ScenarioId }
  | { type: 'snapshot/loading' }
  | { type: 'snapshot/loaded'; snapshot: Snapshot; notice?: Notice | null }
  | { type: 'snapshot/failed'; status: 'contract_mismatch' | 'unavailable'; detail: string }
  | { type: 'candidate/selected'; candidateId: string | null }
  | { type: 'command/pending'; key: string }
  | { type: 'command/settled'; key: string; notice: Notice | null }
  | { type: 'notice/set'; notice: Notice | null }
  | { type: 'pdf/opened'; key: string }
  | { type: 'events/merged'; nextSeq: number; eventIds: string[] };

export const initialState = (scenario: ScenarioId, bridgeKind: 'fake' | 'file'): WorkbenchState => ({
  scenario,
  bridgeKind,
  status: 'idle',
  issues: [],
  jobs: [],
  queues: null,
  health: null,
  selectedCandidateId: null,
  lastSeq: 0,
  seenEventIds: [],
  notice: null,
  pendingCommands: [],
  openedKeys: [],
  contractDetail: null,
});

export function reduce(state: WorkbenchState, action: WorkbenchAction): WorkbenchState {
  switch (action.type) {
    case 'scenario/changed':
      return { ...initialState(action.scenario, state.bridgeKind), notice: null };
    case 'snapshot/loading':
      return { ...state, status: 'loading' };
    case 'snapshot/loaded': {
      const issues = action.snapshot.issues;
      const selectedCandidateId = state.selectedCandidateId ?? issues[0]?.candidates[0]?.candidateId ?? null;
      return {
        ...state,
        status: 'ready',
        issues,
        jobs: action.snapshot.jobs,
        queues: action.snapshot.queues ?? null,
        health: action.snapshot.health,
        selectedCandidateId,
        lastSeq: Math.max(state.lastSeq, action.snapshot.seq),
        contractDetail: null,
        notice: action.notice === undefined ? state.notice : action.notice,
      };
    }
    case 'snapshot/failed':
      return {
        ...state,
        status: action.status,
        contractDetail: action.detail,
        notice: { kind: 'error', text: action.detail },
      };
    case 'candidate/selected':
      return { ...state, selectedCandidateId: action.candidateId };
    case 'command/pending':
      return state.pendingCommands.includes(action.key)
        ? state
        : { ...state, pendingCommands: [...state.pendingCommands, action.key] };
    case 'command/settled':
      return {
        ...state,
        pendingCommands: state.pendingCommands.filter((key) => key !== action.key),
        notice: action.notice ?? state.notice,
      };
    case 'notice/set':
      return { ...state, notice: action.notice };
    case 'pdf/opened':
      return state.openedKeys.includes(action.key)
        ? state
        : { ...state, openedKeys: [...state.openedKeys, action.key] };
    case 'events/merged':
      return {
        ...state,
        lastSeq: Math.max(state.lastSeq, action.nextSeq),
        seenEventIds: [...new Set([...state.seenEventIds, ...action.eventIds])],
      };
    default: {
      const exhaustive: never = action;
      throw new Error(`unknown action ${JSON.stringify(exhaustive)}`);
    }
  }
}

export interface Store {
  getState(): WorkbenchState;
  dispatch(action: WorkbenchAction): void;
  subscribe(listener: (state: WorkbenchState) => void): () => void;
}

export function createStore(state: WorkbenchState): Store {
  let current = state;
  const listeners = new Set<(state: WorkbenchState) => void>();
  return {
    getState: () => current,
    dispatch(action) {
      current = reduce(current, action);
      for (const listener of [...listeners]) listener(current);
    },
    subscribe(listener) {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
  };
}
