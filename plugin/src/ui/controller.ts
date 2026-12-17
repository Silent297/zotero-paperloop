/**
 * Workbench controller: the only place that talks to a Bridge and to the ReaderAdapter.
 *
 * It contains no DOM and no Zotero API, so the whole interaction flow (refresh,
 * idempotent select, job progression, explicit-attachment open) is unit-testable.
 */

import { describeIssues, validateFeedback } from '../contracts/validate';
import type { ValidationIssue } from '../contracts/validate';
import { CONTRACT_VERSION } from '../contracts/types';
import type { Candidate, Command, Feedback, Job, ReadingQueueItem, Snapshot } from '../contracts/types';
import { applyWriteRequest, writeCompletePayload } from '../content/writer';
import type { WriteHost, WriteRequest } from '../content/writer';
import { mergeEvents } from '../bridge/types';
import type { WorkerBridge } from '../bridge/types';
import { FakeBridge } from '../bridge/fakeBridge';
import { ExplicitAttachmentReader } from '../reader/adapter';
import type { PdfRole } from '../reader/adapter';
import { t } from '../i18n/zh-CN';
import { createStore, initialState } from '../store/workbenchStore';
import type { Notice, Store, WorkbenchState } from '../store/workbenchStore';
import type { ScenarioId } from '../fixtures';

export interface ControllerDeps {
  bridge: WorkerBridge;
  reader: ExplicitAttachmentReader;
  store?: Store;
  producer?: string;
  newId?: (prefix: string) => string;
  now?: () => string;
  /** In-plugin write path; disabled unless `paperloop.autoWrite` is on. */
  writer?: { enabled: boolean; host: WriteHost; onError?: (error: unknown, request: WriteRequest) => void };
  /** Optional file log; the headless writer passes one so failures leave a trace. */
  log?: (message: string) => void;
}

const DEFAULT_PRODUCER = 'paperloop-plugin/0.0.0';

let idCounter = 0;
const defaultNewId = (prefix: string): string => {
  idCounter += 1;
  return `${prefix}-${Date.now().toString(36)}-${idCounter.toString(36)}`;
};
const defaultNow = (): string => new Date().toISOString().replace('Z', '+00:00');

export class WorkbenchController {
  readonly store: Store;
  /**
   * Optional observer, called after every reconciliation pass. `ok` is true when a
   * snapshot was read without a contract error (the UI stamps "last updated" from it).
   */
  onReconciled: ((ok: boolean) => void) | null = null;
  private readonly bridge: WorkerBridge;
  private readonly reader: ExplicitAttachmentReader;
  private readonly producer: string;
  private readonly newId: (prefix: string) => string;
  private readonly now: () => string;
  private readonly writer?: ControllerDeps['writer'];
  private readonly log?: (message: string) => void;
  private readonly appliedWrites = new Set<string>();
  private disposed = false;
  private inFlight: Promise<boolean> | null = null;
  private followUp = false;
  /** JSON of the snapshot the store reflects; null whenever the two are out of sync. */
  private loadedSnapshotJson: string | null = null;

  constructor(deps: ControllerDeps) {
    this.bridge = deps.bridge;
    this.reader = deps.reader;
    this.producer = deps.producer ?? DEFAULT_PRODUCER;
    this.newId = deps.newId ?? defaultNewId;
    this.now = deps.now ?? defaultNow;
    this.writer = deps.writer;
    this.log = deps.log;
    this.store =
      deps.store ??
      createStore(
        initialState(
          deps.bridge instanceof FakeBridge ? deps.bridge.scenario : 'candidate',
          deps.bridge.kind,
        ),
      );
  }

  get state(): WorkbenchState {
    return this.store.getState();
  }

  async start(): Promise<void> {
    await this.bridge.start();
    await this.refresh();
  }

  async dispose(): Promise<void> {
    this.disposed = true;
    await this.bridge.stop();
  }

  /**
   * Full reconciliation from the snapshot, then event hints (events never override state).
   *
   * `silent` skips the loading state (background ticks). Overlapping calls never
   * interleave: a call that arrives during a pass queues exactly one more pass,
   * because the running one may have read the snapshot before that call's command.
   * Resolves to true when a snapshot was read without a contract error.
   */
  async refresh(options: { silent?: boolean } = {}): Promise<boolean> {
    if (this.disposed) return false;
    if (this.inFlight) {
      this.followUp = true;
      return this.inFlight;
    }
    const silent = options.silent === true;
    this.inFlight = this.drain(silent).finally(() => {
      this.inFlight = null;
    });
    return this.inFlight;
  }

  private async drain(silent: boolean): Promise<boolean> {
    let ok = await this.reconcile(silent);
    while (this.followUp && !this.disposed) {
      this.followUp = false;
      ok = await this.reconcile(silent);
    }
    this.onReconciled?.(ok);
    return ok;
  }

  private async reconcile(silent: boolean): Promise<boolean> {
    const failedBefore = new Set(this.state.jobs
      .filter((job) => job.state === 'failed')
      .map((job) => job.jobId));
    // A background tick must not flash the loading state; a click or the first load does.
    if (!silent) this.store.dispatch({ type: 'snapshot/loading' });

    const first = await this.bridge.readSnapshot();
    if (!first.ok) {
      this.failSnapshot(describeIssues(first.issues));
      return false;
    }
    this.applySnapshot(first.value);
    const newlyFailed = first.value.jobs
      .find((job) => job.state === 'failed' && !failedBefore.has(job.jobId)) ?? null;

    const poll = await this.bridge.pollEvents(this.state.lastSeq);
    if (!poll.ok) {
      this.failSnapshot(describeIssues(poll.issues));
      return false;
    }

    const merge = mergeEvents(this.state.lastSeq, new Set(this.state.seenEventIds), poll.value.events);
    if (merge.accepted.length > 0) {
      this.store.dispatch({
        type: 'events/merged',
        nextSeq: merge.nextSeq,
        eventIds: merge.accepted.map((event) => event.eventId),
      });
      // Events are hints only: re-read the snapshot instead of patching state locally.
      const second = await this.bridge.readSnapshot();
      if (second.ok) {
        const notice: Notice | null = merge.gapDetected
          ? { kind: 'info', text: t('bridge.eventGap') }
          : null;
        this.applySnapshot(second.value, notice);
      }
    }

    if (poll.value.skipped.length > 0) {
      this.store.dispatch({
        type: 'notice/set',
        notice: {
          kind: 'error',
          text: t('bridge.skippedFiles', { count: poll.value.skipped.length }),
        },
      });
    }

    if (newlyFailed) {
      const title = first.value.issues
        .flatMap((issue) => issue.candidates)
        .find((candidate) => candidate.candidateId === newlyFailed.candidateId)?.title;
      this.store.dispatch({
        type: 'notice/set',
        notice: {
          kind: 'error',
          text: t('job.failedNotice', {
            title: title ?? newlyFailed.candidateId,
            code: newlyFailed.error?.code ?? t('common.unknown'),
          }),
        },
      });
    }

    // After the snapshot is reconciled: if the Worker left a Job waiting for a
    // write, do it here - inside Zotero, so no local-API key and no dialog.
    await this.applyPendingWrites();
    return true;
  }

  /**
   * Load a snapshot into the store unless the store already reflects exactly this
   * snapshot: a background tick that finds nothing new must not re-render the UI.
   */
  private applySnapshot(snapshot: Snapshot, notice?: Notice | null): void {
    const json = JSON.stringify(snapshot);
    if (this.loadedSnapshotJson !== null && json === this.loadedSnapshotJson) {
      if (notice) this.store.dispatch({ type: 'notice/set', notice });
      this.store.dispatch({ type: 'snapshot/settled' });
      return;
    }
    this.loadedSnapshotJson = json;
    this.store.dispatch({ type: 'snapshot/loaded', snapshot, notice });
  }

  private failSnapshot(detail: string): void {
    this.loadedSnapshotJson = null;
    this.store.dispatch({
      type: 'snapshot/failed',
      status: 'contract_mismatch',
      detail: t('bridge.contractMismatch', { detail }),
    });
  }

  /**
   * Apply the Worker's write requests and report the live ids back.
   * Returns how many were written; each Job is attempted at most once per session.
   */
  async applyPendingWrites(): Promise<number> {
    const writer = this.writer;
    if (!writer?.enabled || this.disposed) return 0;
    const listed = await this.bridge.listWriteRequests();
    if (!listed.ok) {
      this.log?.('write requests could not be read');
      return 0;
    }
    this.log?.(`write requests=${listed.value.length} jobs=${this.state.jobs.length}`);
    let applied = 0;
    for (const { request } of listed.value) {
      if (this.appliedWrites.has(request.jobId)) continue;
      const job = this.state.jobs.find((entry) => entry.jobId === request.jobId);
      if (!job || job.state !== 'pending_write') {
        this.log?.(`skip ${request.jobId}: job=${job ? job.state : 'missing'}`);
        continue;
      }
      this.appliedWrites.add(request.jobId);
      try {
        const trace = (message: string) => this.log?.(`${request.jobId}: ${message}`);
        const receipt = await applyWriteRequest(writer.host, request, undefined, trace);
        const command: Command = {
          contractVersion: CONTRACT_VERSION,
          requestId: this.newId('req-write'),
          correlationId: 'write.complete',
          producer: this.producer,
          occurredAt: this.now(),
          name: 'write.complete',
          idempotencyKey: `write.complete:${request.jobId}`,
          payload: writeCompletePayload(receipt),
        };
        await this.bridge.submit(command);
        applied += 1;
        this.log?.(`wrote ${request.jobId} as ${receipt.item.itemKey}`);
      } catch (error) {
        this.log?.(`write failed for ${request.jobId}: ${String(error)}`);
        writer.onError?.(error, request);
      }
    }
    return applied;
  }

  selectCandidate(candidateId: string | null): void {
    this.store.dispatch({ type: 'candidate/selected', candidateId });
  }

  /** Show one issue in the candidate panel (the panel renders exactly one). */
  selectIssue(issueId: string): void {
    this.store.dispatch({ type: 'issue/selected', issueId });
  }

  /** Clear the notice bar (close button, or the info auto-dismiss timer). */
  dismissNotice(): void {
    this.store.dispatch({ type: 'notice/set', notice: null });
  }

  /** Submit a select command. Double submits are collapsed by requestId/idempotencyKey. */
  async select(candidateId: string, action: 'import_original' | 'build_bilingual'): Promise<void> {
    const candidate = this.findCandidate(candidateId);
    if (!candidate) {
      this.store.dispatch({
        type: 'notice/set',
        notice: { kind: 'error', text: t('candidate.select.rejected', { reason: 'CANDIDATE_NOT_FOUND' }) },
      });
      return;
    }

    const command = this.buildSelectCommand(candidate, action);
    // One pending key per candidate and action: only that candidate's buttons wait.
    const key = `select:${candidateId}:${action}`;
    this.store.dispatch({ type: 'command/pending', key });

    const result = await this.bridge.submit(command);
    if (!result.ok) {
      this.store.dispatch({
        type: 'command/settled',
        key,
        notice: {
          kind: 'error',
          text: t('bridge.contractMismatch', { detail: describeIssues(result.issues as ValidationIssue[]) }),
        },
      });
      return;
    }

    const ack = result.value;
    if (ack.replayed) {
      this.store.dispatch({
        type: 'command/settled',
        key,
        notice: { kind: 'info', text: t('candidate.select.replayed') },
      });
      return;
    }
    if (ack.status === 'rejected' || ack.status === 'failed') {
      this.store.dispatch({
        type: 'command/settled',
        key,
        notice: {
          kind: 'error',
          text: t('candidate.select.rejected', { reason: ack.reason ?? t('common.unknown') }),
        },
      });
      return;
    }

    this.store.dispatch({
      type: 'command/settled',
      key,
      notice: { kind: 'info', text: t('candidate.select.sent', { jobId: ack.jobId ?? t('common.unknown') }) },
    });
    await this.refresh();
  }

  /**
   * Open the original or bilingual PDF of a Job.
   * Only the explicit `attachmentId` recorded on the artifact is used.
   */
  async openPdf(jobId: string, role: PdfRole): Promise<void> {
    const job = this.state.jobs.find((entry) => entry.jobId === jobId);
    const artifact = job?.artifacts.find((entry) => entry.role === role);
    if (!job || !artifact) {
      this.store.dispatch({
        type: 'notice/set',
        notice: { kind: 'error', text: t('job.openResult.failed', { reason: t('job.openDisabled.noArtifact') }) },
      });
      return;
    }

    const result = await this.reader.openArtifact(artifact, role);
    if (!result.ok) {
      this.store.dispatch({
        type: 'notice/set',
        notice: {
          kind: 'error',
          text: t('job.openResult.failed', { reason: t(`reader.reason.${result.reason ?? 'open_failed'}`) }),
        },
      });
      return;
    }

    const key = `${jobId}:${role}:${result.attachmentId}`;
    this.store.dispatch({ type: 'pdf/opened', key });
    this.store.dispatch({
      type: 'notice/set',
      notice: { kind: 'info', text: t('job.openResult.ok', { attachmentId: result.attachmentId }) },
    });
    await this.reportOpened(job, role, result.attachmentId ?? 0);
  }

  /** Explicit 1-5 rating for one Job; never applies feedback to the profile. */
  async rateJob(jobId: string, rating: 1 | 5): Promise<void> {
    const feedback: Feedback = {
      feedbackId: this.newId('feedback'),
      target: { kind: 'job', id: jobId },
      kind: 'rating',
      readState: null,
      rating,
      reason: null,
      clientTime: this.now(),
      idempotencyKey: `${jobId}:rating:${rating}:manual`,
      appliedToProfile: false,
    };
    const validated = validateFeedback(feedback);
    if (!validated.ok) return;
    const command: Command = {
      contractVersion: CONTRACT_VERSION,
      requestId: this.newId('req'),
      correlationId: this.newId('corr'),
      producer: this.producer,
      occurredAt: this.now(),
      profileId: this.state.issues[0]?.profileId ?? null,
      serverId: this.state.health?.serverId ?? null,
      name: 'feedback.submit',
      idempotencyKey: feedback.idempotencyKey,
      payload: feedback as unknown as Record<string, unknown>,
    };
    const result = await this.bridge.submit(command);
    if (result.ok) {
      // Local echo only; the Worker owns the feedback and never the profile.
      this.store.dispatch({ type: 'job/rated', jobId, rating });
    }
  }

  /** Add one target to the Worker reading queue (never the machine Job queue). */
  async enqueueReading(kind: 'candidate' | 'item' | 'job' | 'issue', target: string,
                       note: string | null = null): Promise<void> {
    await this.readingCommand('reading.enqueue', kind, target, note);
  }

  /** Remove one target from the Worker reading queue. */
  async dequeueReading(kind: 'candidate' | 'item' | 'job' | 'issue', target: string): Promise<void> {
    await this.readingCommand('reading.dequeue', kind, target, null);
  }

  private async readingCommand(name: 'reading.enqueue' | 'reading.dequeue',
                               kind: 'candidate' | 'item' | 'job' | 'issue', target: string,
                               note: string | null): Promise<void> {
    const command: Command = {
      contractVersion: CONTRACT_VERSION,
      requestId: this.newId('req'),
      correlationId: this.newId('corr'),
      producer: this.producer,
      occurredAt: this.now(),
      profileId: this.state.issues[0]?.profileId ?? null,
      serverId: this.state.health?.serverId ?? null,
      name,
      idempotencyKey: `${name}:${kind}:${target}`,
      payload: { kind, target, note },
    };
    // Optimistic: the row appears (or leaves) at once; the next snapshot reconciles it.
    const existing = this.state.queues?.reading.find(
      (item) => item.targetKind === kind && item.targetId === target,
    ) ?? null;
    const item: ReadingQueueItem = existing ?? {
      position: (this.state.queues?.reading.length ?? 0) + 1,
      targetKind: kind,
      targetId: target,
      addedAt: this.now(),
      note,
    };
    const op = name === 'reading.enqueue' ? 'enqueue' : 'dequeue';
    const changed = op === 'enqueue' ? existing === null : existing !== null;
    this.store.dispatch({ type: 'reading/optimistic', op, item });

    const result = await this.bridge.submit(command);
    if (!result.ok) {
      if (changed) {
        this.store.dispatch({
          type: 'reading/optimistic',
          op: op === 'enqueue' ? 'dequeue' : 'enqueue',
          item,
        });
      }
      this.store.dispatch({
        type: 'notice/set',
        notice: {
          kind: 'error',
          text: t('bridge.contractMismatch', { detail: describeIssues(result.issues as ValidationIssue[]) }),
        },
      });
      return;
    }
    await this.refresh({ silent: true });
  }

  /** Fake-only helper: push the simulated Worker one step forward. */
  advanceFake(steps = 1): void {
    if (!(this.bridge instanceof FakeBridge)) return;
    this.bridge.advance(steps);
    void this.refresh();
  }

  advanceFakeToTerminal(): void {
    if (!(this.bridge instanceof FakeBridge)) return;
    this.bridge.advanceToTerminal();
    void this.refresh();
  }

  setScenario(scenario: ScenarioId): void {
    if (!(this.bridge instanceof FakeBridge)) return;
    this.bridge.setScenario(scenario);
    this.loadedSnapshotJson = null;
    this.store.dispatch({ type: 'scenario/changed', scenario });
    void this.refresh();
  }

  private async reportOpened(job: Job, role: PdfRole, attachmentId: number): Promise<void> {
    const feedback: Feedback = {
      feedbackId: this.newId('feedback'),
      target: { kind: 'job', id: job.jobId },
      kind: role === 'original_pdf' ? 'open_original' : 'open_bilingual',
      readState: 'opened',
      rating: null,
      reason: null,
      clientTime: this.now(),
      idempotencyKey: `${job.jobId}:${role}:${attachmentId}:opened`,
      // Feedback must never silently change the profile.
      appliedToProfile: false,
    };
    const validated = validateFeedback(feedback);
    if (!validated.ok) return;

    const command: Command = {
      contractVersion: CONTRACT_VERSION,
      requestId: this.newId('req'),
      correlationId: this.newId('corr'),
      producer: this.producer,
      occurredAt: this.now(),
      profileId: this.state.issues[0]?.profileId ?? null,
      serverId: this.state.health?.serverId ?? null,
      name: 'feedback.submit',
      idempotencyKey: feedback.idempotencyKey,
      payload: feedback as unknown as Record<string, unknown>,
    };
    await this.bridge.submit(command);
  }

  private buildSelectCommand(candidate: Candidate, action: 'import_original' | 'build_bilingual'): Command {
    const identity =
      candidate.identifiers.arxivId ?? candidate.identifiers.doi ?? candidate.candidateId;
    const version = candidate.identifiers.arxivVersion ?? 'v?';
    return {
      contractVersion: CONTRACT_VERSION,
      requestId: this.newId('req'),
      correlationId: this.newId('corr'),
      producer: this.producer,
      occurredAt: this.now(),
      profileId: this.state.issues[0]?.profileId ?? null,
      serverId: this.state.health?.serverId ?? null,
      name: 'select.submit',
      idempotencyKey: `${identity}:${version}:pipeline-v1`,
      payload: {
        candidateIds: [candidate.candidateId],
        action,
        options: { attachSourceZip: false, langPair: 'en-zh', duplicatePolicy: 'reuse' },
      },
    };
  }

  private findCandidate(candidateId: string): Candidate | null {
    for (const issue of this.state.issues) {
      const found = issue.candidates.find((candidate) => candidate.candidateId === candidateId);
      if (found) return found;
    }
    return null;
  }
}
