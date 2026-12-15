/**
 * Embedded **copies** of the shared fixtures (root `fixtures/`).
 *
 * The copies exist so the XPI is self-contained and the fake workbench can run
 * without a repo checkout. They are never modified: `test/fixtures-parity.test.ts`
 * fails if a copy drifts from the canonical file.
 */

import manifestJson from './manifest.json';
import emptyIssueJson from './issues/empty.json';
import todayIssueJson from './issues/today.json';
import compileFailedJobJson from './jobs/compile_failed.json';
import budgetExceededJobJson from './jobs/budget_exceeded.json';
import pendingWriteJobJson from './jobs/pending_write.json';
import readyJobJson from './jobs/ready.json';
import selectCommandJson from './commands/select.json';
import selectCompletedAckJson from './acks/select_completed.json';
import jobUpdatedEventJson from './events/job_updated.json';
import readySnapshotJson from './snapshots/ready.json';

import { CONTRACT_VERSION } from '../contracts/types';
import { deepClone } from '../util/clone';
import type {
  Ack,
  Command,
  DailyIssue,
  Event,
  Health,
  Job,
  Snapshot,
} from '../contracts/types';

export const FIXTURE_MANIFEST = manifestJson as unknown as {
  contractVersion: string;
  description: string;
  fixtures: Array<{ path: string; definition: string; scenario: string }>;
};

export const FIXTURES = {
  issues: {
    empty: emptyIssueJson as unknown as DailyIssue,
    today: todayIssueJson as unknown as DailyIssue,
  },
  jobs: {
    compileFailed: compileFailedJobJson as unknown as Job,
    budgetExceeded: budgetExceededJobJson as unknown as Job,
    pendingWrite: pendingWriteJobJson as unknown as Job,
    ready: readyJobJson as unknown as Job,
  },
  commands: {
    select: selectCommandJson as unknown as Command,
  },
  acks: {
    selectCompleted: selectCompletedAckJson as unknown as Ack,
  },
  events: {
    jobUpdated: jobUpdatedEventJson as unknown as Event,
  },
  snapshots: {
    ready: readySnapshotJson as unknown as Snapshot,
  },
} as const;

/** Scenarios the fake workbench can demonstrate with one click (M0-F03). */
export type ScenarioId =
  | 'empty_issue'
  | 'candidate'
  | 'compile_failed'
  | 'pending_write'
  | 'ready';

export const SCENARIO_IDS: readonly ScenarioId[] = [
  'empty_issue',
  'candidate',
  'compile_failed',
  'pending_write',
  'ready',
] as const;

/** How a `select.submit` command ends in a given fake scenario. */
export type SelectOutcome = 'none' | 'ready' | 'failed' | 'pending_write';

export interface FakeScenario {
  id: ScenarioId;
  /** zh-CN label used by the demo scenario switcher. */
  label: string;
  snapshot: Snapshot;
  selectOutcome: SelectOutcome;
}

const FAKE_HEALTH: Health = {
  workerVersion: '0.0.0-fake',
  contractVersion: CONTRACT_VERSION,
  zoteroReachable: true,
  authState: 'authorized',
  serverId: 'synthetic-zotero-instance',
};

function envelope(
  issues: DailyIssue[],
  jobs: Job[],
  seq: number,
  occurredAt: string,
): Snapshot {
  return {
    contractVersion: CONTRACT_VERSION,
    producer: 'paperloop-fake/0.0.0',
    occurredAt,
    seq,
    issues,
    jobs,
    health: { ...FAKE_HEALTH },
  };
}

/**
 * Build the initial snapshot for a scenario.
 *
 * `ready` reuses the canonical `snapshots/ready.json` fixture verbatim; the other
 * scenarios are assembled from the canonical issue/job fixtures inside a v0.1
 * envelope (no fixture file is rewritten).
 */
export function buildScenarioSnapshot(id: ScenarioId): Snapshot {
  switch (id) {
    case 'empty_issue':
      return envelope([deepClone(FIXTURES.issues.empty)], [], 0, '2026-12-10T08:00:00+08:00');
    case 'candidate':
      return envelope([deepClone(FIXTURES.issues.today)], [], 0, '2026-12-10T08:00:00+08:00');
    case 'compile_failed':
      return envelope(
        [deepClone(FIXTURES.issues.today)],
        [deepClone(FIXTURES.jobs.compileFailed)],
        1,
        '2026-12-10T08:06:00+08:00',
      );
    case 'pending_write':
      return envelope(
        [deepClone(FIXTURES.issues.today)],
        [deepClone(FIXTURES.jobs.pendingWrite)],
        1,
        '2026-12-10T08:20:00+08:00',
      );
    case 'ready':
      return deepClone(FIXTURES.snapshots.ready);
    default: {
      const exhaustive: never = id;
      throw new Error(`unknown scenario ${String(exhaustive)}`);
    }
  }
}

export const FAKE_SCENARIOS: Record<ScenarioId, FakeScenario> = {
  empty_issue: {
    id: 'empty_issue',
    label: '空日报',
    snapshot: buildScenarioSnapshot('empty_issue'),
    selectOutcome: 'none',
  },
  candidate: {
    id: 'candidate',
    label: '1 个候选（源降级）',
    snapshot: buildScenarioSnapshot('candidate'),
    selectOutcome: 'ready',
  },
  compile_failed: {
    id: 'compile_failed',
    label: '编译失败',
    snapshot: buildScenarioSnapshot('compile_failed'),
    selectOutcome: 'failed',
  },
  pending_write: {
    id: 'pending_write',
    label: 'pending_write',
    snapshot: buildScenarioSnapshot('pending_write'),
    selectOutcome: 'pending_write',
  },
  ready: {
    id: 'ready',
    label: '双 PDF ready',
    snapshot: buildScenarioSnapshot('ready'),
    selectOutcome: 'ready',
  },
};
