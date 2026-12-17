/**
 * FakeBridge — deterministic in-memory Worker used by the M0 workbench.
 *
 * It implements the same `WorkerBridge` interface as `FileBridge`, validates every
 * payload against the contract copy, and drives Job state transitions so the UI can
 * demonstrate selection / progress / failure / pending_write / dual-PDF without a
 * real Worker. It never touches Zotero and never writes to a real library.
 */

import { validateCommand, validateSnapshot } from '../contracts/validate';
import type { Validated } from '../contracts/validate';
import { CONTRACT_VERSION } from '../contracts/types';
import type {
  Ack,
  Artifact,
  Command,
  DailyIssue,
  Event,
  Job,
  JobStage,
  JobState,
  LibraryItemRef,
  ReadingQueueItem,
  Snapshot,
} from '../contracts/types';
import { FAKE_SCENARIOS, buildScenarioSnapshot } from '../fixtures';
import type { WriteRequestFile } from './types';
import { deepClone } from '../util/clone';
import type { ScenarioId, SelectOutcome } from '../fixtures';
import { buildAck, toCommandAck } from './ack';
import type { CommandAck, EventPoll, WorkerBridge } from './types';

const FAKE_PRODUCER = 'paperloop-fake/0.0.0';

interface Step {
  state: JobState;
  stage: JobStage;
}

const FULL_PATH: readonly Step[] = [
  { state: 'queued', stage: 'selected' },
  { state: 'running', stage: 'confirming_paper' },
  { state: 'running', stage: 'scaffolding' },
  { state: 'running', stage: 'translating_sections' },
  { state: 'running', stage: 'translating_captions' },
  { state: 'running', stage: 'verifying' },
  { state: 'pending_write', stage: 'pending_write' },
  { state: 'writing', stage: 'writing' },
  { state: 'ready', stage: 'ready' },
];

const SYNTHETIC_ITEM: LibraryItemRef = {
  serverId: 'synthetic-zotero-instance',
  libraryId: 1,
  itemId: 101,
  itemKey: 'ABCDEFGH',
  itemType: 'preprint',
  title: 'Synthetic Paper',
  version: 7,
  exists: true,
  deleted: false,
};

export interface FakeBridgeOptions {
  scenario?: ScenarioId;
  /** When > 0 the fake advances the Job automatically on a timer (workbench demo). */
  autoAdvanceMs?: number;
}

interface ActiveJob {
  job: Job;
  path: readonly Step[];
  cursor: number;
  outcome: SelectOutcome;
}

export class FakeBridge implements WorkerBridge {
  readonly kind = 'fake' as const;
  /** Test/debug trail of accepted commands; not part of the WorkerBridge interface. */
  readonly submitted: Command[] = [];

  private scenarioId: ScenarioId;
  private snapshot: Snapshot;
  private started = false;
  private autoAdvanceMs: number;
  private timer: ReturnType<typeof setInterval> | null = null;
  private clockMs: number;
  private eventSeq: number;
  private readonly acksByRequest = new Map<string, { ack: Ack; idempotencyKey: string }>();
  private readonly acksByIdempotency = new Map<string, { ack: Ack; idempotencyKey: string }>();
  private readonly activeJobs = new Map<string, ActiveJob>();
  private readonly events: Event[] = [];

  constructor(options: FakeBridgeOptions = {}) {
    this.scenarioId = options.scenario ?? 'candidate';
    this.snapshot = buildScenarioSnapshot(this.scenarioId);
    this.autoAdvanceMs = options.autoAdvanceMs ?? 0;
    this.eventSeq = this.snapshot.seq;
    this.clockMs = Date.parse(this.snapshot.occurredAt);
    this.seedExistingJobs();
  }

  get scenario(): ScenarioId {
    return this.scenarioId;
  }

  get isStarted(): boolean {
    return this.started;
  }

  /** Switch the demonstrated scenario; resets jobs, events and idempotency tables. */
  setScenario(id: ScenarioId): void {
    this.stopTimer();
    this.scenarioId = id;
    this.snapshot = buildScenarioSnapshot(id);
    this.eventSeq = this.snapshot.seq;
    this.clockMs = Date.parse(this.snapshot.occurredAt);
    this.acksByRequest.clear();
    this.acksByIdempotency.clear();
    this.activeJobs.clear();
    this.events.length = 0;
    this.seedExistingJobs();
  }

  async start(): Promise<void> {
    this.started = true;
    if (this.autoAdvanceMs > 0) this.startTimer();
  }

  async stop(): Promise<void> {
    this.started = false;
    this.stopTimer();
  }

  async readSnapshot(): Promise<Validated<Snapshot>> {
    return validateSnapshot(deepClone(this.snapshot));
  }

  async pollEvents(sinceSeq: number): Promise<Validated<EventPoll>> {
    const events = this.events.filter((event) => event.seq > sinceSeq);
    return { ok: true, value: { events: deepClone(events), skipped: [] } };
  }

  async listWriteRequests(): Promise<Validated<WriteRequestFile[]>> {
    // The fake bridge never hands out write requests; the file transport does.
    return { ok: true, value: [] };
  }

  async submit(command: Command): Promise<Validated<CommandAck>> {
    const validated = validateCommand(command);
    if (!validated.ok) return validated;
    this.submitted.push(command);

    const idempotencyKey = command.idempotencyKey ?? `${command.name}:${command.requestId}`;
    const scopeKey = `${command.name}::${idempotencyKey}`;

    const byRequest = this.acksByRequest.get(command.requestId);
    if (byRequest) {
      return { ok: true, value: toCommandAck(byRequest.ack, byRequest.idempotencyKey, true) };
    }

    const byKey = this.acksByIdempotency.get(scopeKey);
    if (byKey) {
      // Same logical command, new requestId: replay the first ACK, create no second Job.
      this.acksByRequest.set(command.requestId, byKey);
      return { ok: true, value: toCommandAck(byKey.ack, byKey.idempotencyKey, true) };
    }

    const ack = this.execute(command, idempotencyKey);
    const record = { ack, idempotencyKey };
    this.acksByRequest.set(command.requestId, record);
    if (ack.status !== 'rejected') this.acksByIdempotency.set(scopeKey, record);
    return { ok: true, value: toCommandAck(ack, idempotencyKey, false) };
  }

  /** Advance every active Job by one step (deterministic; no timers involved). */
  advance(steps = 1): void {
    for (let index = 0; index < steps; index += 1) {
      for (const active of this.activeJobs.values()) {
        this.advanceJob(active);
      }
    }
  }

  /** Advance until no active Job is left to move (used by tests and the demo). */
  advanceToTerminal(maxSteps = 32): void {
    let guard = 0;
    while (guard < maxSteps && this.hasMovableJob()) {
      this.advance(1);
      guard += 1;
    }
  }

  private hasMovableJob(): boolean {
    for (const active of this.activeJobs.values()) {
      if (this.isMovable(active)) return true;
    }
    return false;
  }

  private isMovable(active: ActiveJob): boolean {
    const terminalStates: readonly JobState[] = ['failed', 'cancelled', 'ready', 'degraded', 'needs_input'];
    if (terminalStates.includes(active.job.state)) return false;
    return active.cursor < this.terminalIndex(active.outcome);
  }

  /** Index in FULL_PATH where the scenario stops. */
  private terminalIndex(outcome: SelectOutcome): number {
    switch (outcome) {
      case 'failed':
        return 2; // scaffolding -> BASELINE_COMPILE_FAILED
      case 'pending_write':
        return 6; // pending_write, waiting for Zotero
      case 'ready':
        return FULL_PATH.length - 1;
      default:
        return 0;
    }
  }

  private seedExistingJobs(): void {
    for (const job of this.snapshot.jobs) {
      const outcome: SelectOutcome =
        job.state === 'failed' ? 'failed' : job.state === 'pending_write' ? 'pending_write' : 'ready';
      this.activeJobs.set(job.jobId, {
        job,
        path: FULL_PATH,
        cursor: this.cursorFor(job),
        outcome,
      });
    }
  }

  private cursorFor(job: Job): number {
    const index = FULL_PATH.findIndex((step) => step.stage === job.stage);
    return index === -1 ? 0 : index;
  }

  private execute(command: Command, idempotencyKey: string): Ack {
    const occurredAt = this.tick();
    const base = {
      requestId: command.requestId,
      correlationId: command.correlationId,
      producer: FAKE_PRODUCER,
      occurredAt,
    };

    if (command.name === 'reading.enqueue' || command.name === 'reading.dequeue') {
      const payload = command.payload as { kind?: unknown; target?: unknown; note?: unknown };
      const targetKind = typeof payload.kind === 'string' ? payload.kind : '';
      const targetId = typeof payload.target === 'string' ? payload.target : '';
      const note = typeof payload.note === 'string' ? payload.note : null;
      const reading: ReadingQueueItem[] = (this.snapshot.queues?.reading ?? []).map((item) => ({ ...item }));
      const index = reading.findIndex(
        (item) => item.targetKind === targetKind && item.targetId === targetId,
      );
      let changed = false;
      if (command.name === 'reading.enqueue') {
        if (index === -1 && targetKind && targetId) {
          reading.push({ position: reading.length + 1, targetKind, targetId, addedAt: occurredAt, note });
          changed = true;
        }
      } else if (index !== -1) {
        reading.splice(index, 1);
        reading.forEach((item, position) => {
          item.position = position + 1;
        });
        changed = true;
      }
      if (changed) {
        this.snapshot = {
          ...this.snapshot,
          queues: { machine: this.snapshot.queues?.machine ?? [], reading },
        };
      }
      return buildAck({
        ...base,
        status: 'accepted',
        payload: { added: command.name === 'reading.enqueue' && changed, removed: command.name === 'reading.dequeue' && changed },
      });
    }

    if (command.name !== 'select.submit') {
      const jobId = this.jobIdForCommand(command);
      return buildAck({ ...base, status: 'accepted', payload: jobId ? { jobId } : null });
    }

    const outcome = FAKE_SCENARIOS[this.scenarioId].selectOutcome;
    const payload = command.payload as {
      candidateIds?: unknown;
      action?: unknown;
    };
    const candidateIds = Array.isArray(payload.candidateIds) ? payload.candidateIds.map(String) : [];
    const candidate = this.findCandidate(candidateIds[0]);

    if (outcome === 'none' || !candidate) {
      // Fake-bridge-only reason; carried in `payload.reason`, not invented as an errorCode.
      return buildAck({ ...base, status: 'rejected', payload: { reason: 'CANDIDATE_NOT_FOUND' } });
    }

    const action = payload.action === 'import_original' ? 'import_original' : 'build_bilingual';
    const jobId = `job-fake-${this.eventSeq + 1}-${candidate.candidateId.replace(/[^a-z0-9]+/gi, '-')}`;
    const now = occurredAt;
    const job: Job = {
      jobId,
      candidateId: candidate.candidateId,
      issueId: candidate.issueId,
      kind: action,
      state: 'queued',
      stage: 'selected',
      progress: { overall: 0, done: 0, total: null, unit: 'sections' },
      attempt: 1,
      idempotencyKey,
      error: null,
      pendingWriteReason: null,
      artifacts: [],
      resultItem: null,
      cost: null,
      createdAt: now,
      updatedAt: now,
    };

    this.snapshot = {
      ...this.snapshot,
      jobs: [...this.snapshot.jobs, job],
    };
    this.activeJobs.set(jobId, { job, path: FULL_PATH, cursor: 0, outcome });
    this.markCandidateSelected(candidate.candidateId, jobId);
    this.pushEvent('job.updated', { jobId, state: job.state, stage: job.stage });

    return buildAck({ ...base, status: 'accepted', payload: { jobId, state: 'queued' } });
  }

  private jobIdForCommand(command: Command): string | null {
    const payload = command.payload as { jobId?: unknown };
    return typeof payload?.jobId === 'string' ? payload.jobId : null;
  }

  private findCandidate(candidateId: string | undefined) {
    if (!candidateId) return null;
    for (const issue of this.snapshot.issues) {
      const found = issue.candidates.find((candidate) => candidate.candidateId === candidateId);
      if (found) return found;
    }
    return null;
  }

  private markCandidateSelected(candidateId: string, jobId: string): void {
    this.snapshot = {
      ...this.snapshot,
      issues: this.snapshot.issues.map((issue): DailyIssue => ({
        ...issue,
        candidates: issue.candidates.map((candidate) =>
          candidate.candidateId === candidateId
            ? {
                ...candidate,
                userState: {
                  state: 'selected',
                  updatedAt: this.isoNow(),
                  jobId,
                },
              }
            : candidate,
        ),
      })),
    };
  }

  private advanceJob(active: ActiveJob): void {
    if (!this.isMovable(active)) return;
    const nextIndex = active.cursor + 1;
    const step = active.path[nextIndex];
    if (!step) return;
    active.cursor = nextIndex;

    const now = this.tick();
    let job: Job = {
      ...active.job,
      state: step.state,
      stage: step.stage,
      updatedAt: now,
    };
    job = this.decorate(job, active);

    active.job = job;
    this.replaceJob(job);
    this.pushEvent('job.updated', { jobId: job.jobId, state: job.state, stage: job.stage });
  }

  private decorate(job: Job, active: ActiveJob): Job {
    const total = 8;
    const doneByStage: Record<JobStage, number> = {
      selected: 0,
      confirming_paper: 0,
      scaffolding: 0,
      translating_sections: 4,
      translating_captions: 6,
      verifying: 8,
      pending_write: 8,
      writing: 8,
      ready: 8,
    };
    const done = doneByStage[job.stage];
    const progress = {
      overall: Math.min(1, done / total),
      done,
      total,
      unit: 'sections',
    };

    if (job.stage === 'scaffolding' && active.outcome === 'failed') {
      return {
        ...job,
        progress: { overall: 0.15, done: 0, total: null, unit: 'sections' },
        error: {
          code: 'BASELINE_COMPILE_FAILED',
          message: '合成基线编译失败（fake 场景）。',
          retryable: true,
          stage: 'scaffolding',
          detail: '! Synthetic compilation error',
          correlationId: `corr-${job.jobId}`,
        },
      };
    }

    if (job.stage === 'pending_write') {
      const artifact = this.buildArtifact(job, 'bilingual_pdf', 'pending_write', null, null);
      const artifacts = job.kind === 'import_original' ? [] : [artifact];
      return {
        ...job,
        progress,
        pendingWriteReason: 'zotero_not_running',
        artifacts,
      };
    }

    if (job.stage === 'writing' || job.stage === 'ready') {
      const written = job.stage === 'ready';
      const artifacts: Artifact[] =
        job.kind === 'import_original'
          ? [this.buildArtifact(job, 'original_pdf', written ? 'ready' : 'pending_write', written ? 102 : null, written ? 'BBBBBBBB' : null)]
          : [
              this.buildArtifact(job, 'original_pdf', written ? 'ready' : 'pending_write', written ? 102 : null, written ? 'BBBBBBBB' : null),
              this.buildArtifact(job, 'bilingual_pdf', written ? 'ready' : 'pending_write', written ? 103 : null, written ? 'CCCCCCCC' : null),
            ];
      return {
        ...job,
        progress: written ? { overall: 1, done: total, total, unit: 'sections' } : progress,
        pendingWriteReason: written ? null : job.pendingWriteReason ?? 'zotero_not_running',
        artifacts,
        resultItem: written ? { ...SYNTHETIC_ITEM } : null,
      };
    }

    return { ...job, progress };
  }

  private buildArtifact(
    job: Job,
    role: 'original_pdf' | 'bilingual_pdf',
    status: Artifact['status'],
    attachmentId: number | null,
    attachmentKey: string | null,
  ): Artifact {
    const isBilingual = role === 'bilingual_pdf';
    return {
      artifactId: `artifact-${job.jobId}-${role}`,
      jobId: job.jobId,
      role,
      status,
      pathRef: isBilingual ? 'Synthetic/Synthetic_中英对照.pdf' : 'Synthetic/src/main.pdf',
      sha256: isBilingual
        ? 'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'
        : 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
      bytes: isBilingual ? 2048 : 1024,
      pages: { original: 8, bilingual: isBilingual ? 12 : null },
      attachmentId,
      attachmentKey,
      parentItem: attachmentId ? { ...SYNTHETIC_ITEM } : null,
      quality: isBilingual
        ? {
            englishIntact: '8/8',
            counts: { figures: 2, tables: 1, equations: 4 },
            captions: { inserted: 3, total: 3 },
            checkerExitCodes: { verify_counts: 0, check_english_intact: 0 },
          }
        : null,
      provenance: { arxivId: '0000.00001', version: 'v1', pipelineVersion: 'paper-bilingual-tex-v1' },
    };
  }

  private replaceJob(job: Job): void {
    this.snapshot = {
      ...this.snapshot,
      jobs: this.snapshot.jobs.map((existing) => (existing.jobId === job.jobId ? job : existing)),
    };
  }

  private pushEvent(name: Event['name'], payload: Record<string, unknown>): void {
    this.eventSeq += 1;
    const event: Event = {
      contractVersion: CONTRACT_VERSION,
      eventId: `event-fake-${this.eventSeq}`,
      seq: this.eventSeq,
      producer: 'paperloop-fake/0.0.0',
      occurredAt: this.isoNow(),
      name,
      payload,
    };
    this.events.push(event);
    this.snapshot = { ...this.snapshot, seq: this.eventSeq, occurredAt: event.occurredAt };
  }

  private tick(): string {
    this.clockMs += 30_000;
    return new Date(this.clockMs).toISOString().replace('Z', '+00:00');
  }

  private isoNow(): string {
    return new Date(this.clockMs).toISOString().replace('Z', '+00:00');
  }

  private startTimer(): void {
    this.stopTimer();
    this.timer = setInterval(() => {
      if (this.hasMovableJob()) this.advance(1);
      else this.stopTimer();
    }, this.autoAdvanceMs);
    if (typeof (this.timer as { unref?: () => void }).unref === 'function') {
      (this.timer as { unref: () => void }).unref();
    }
  }

  private stopTimer(): void {
    if (this.timer) {
      clearInterval(this.timer);
      this.timer = null;
    }
  }

  /** Test helper: current jobs without waiting for a snapshot round-trip. */
  peekJobs(): Job[] {
    return deepClone(this.snapshot.jobs);
  }
}
