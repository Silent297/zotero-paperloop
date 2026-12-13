/**
 * One Bridge interface for every transport (M0: fake + file).
 *
 * Rules enforced here (from `contracts/README.md` and the plan §2.1):
 *  - the plugin only writes `commands/outbox`; snapshots/events/ack are Worker-owned;
 *  - every command carries `requestId` + `idempotencyKey`;
 *  - a replayed requestId / idempotencyKey returns the first ACK and never creates a second Job;
 *  - malformed input is reported as a contract mismatch, never guessed at.
 */

import type { Validated, ValidationIssue } from '../contracts/validate';
import type { AckStatus, Command, ErrorInfo, Event, Snapshot } from '../contracts/types';

export type CommandAckStatus = AckStatus | 'pending';

export interface CommandAck {
  requestId: string;
  correlationId: string | null;
  idempotencyKey: string;
  status: CommandAckStatus;
  /** null when the command does not create or address a Job. */
  jobId: string | null;
  /** Stable machine reason: `error.code` when present, otherwise `payload.reason`. */
  reason: string | null;
  occurredAt: string;
  /** Contract field written by the Worker. */
  duplicate: boolean;
  /** Plugin-side: this ACK was replayed for an identical earlier submission. */
  replayed: boolean;
  error: ErrorInfo | null;
}

export interface SkippedFile {
  file: string;
  reason: 'malformed_json' | 'contract_mismatch' | 'unreadable';
  issues?: ValidationIssue[];
}

export interface EventPoll {
  events: Event[];
  skipped: SkippedFile[];
}

export interface WorkerBridge {
  readonly kind: 'fake' | 'file';
  start(): Promise<void>;
  stop(): Promise<void>;
  /** Full reconciliation source; events are only change hints. */
  readSnapshot(): Promise<Validated<Snapshot>>;
  /** Events strictly after `sinceSeq`; duplicates/older events are filtered by the transport. */
  pollEvents(sinceSeq: number): Promise<Validated<EventPoll>>;
  submit(command: Command): Promise<Validated<CommandAck>>;
  /** Write requests the Worker handed to the plugin (one file per pending Job). */
  listWriteRequests(): Promise<Validated<WriteRequestFile[]>>;
}

export interface WriteRequestFile {
  request: import('../content/writer').WriteRequest;
  /** Absolute path of the request file, for diagnostics only. */
  path: string;
}

/** Deterministic event reconciliation: monotonic seq, duplicates and older events dropped. */
export interface EventMerge {
  accepted: Event[];
  nextSeq: number;
  droppedDuplicates: number;
  droppedStale: number;
  /** true when the batch skipped at least one seq; caller must re-read the snapshot. */
  gapDetected: boolean;
  expectedSeq: number;
}

export function mergeEvents(
  lastSeq: number,
  seenEventIds: ReadonlySet<string>,
  incoming: readonly Event[],
): EventMerge {
  const sorted = [...incoming].sort((a, b) => a.seq - b.seq);
  const accepted: Event[] = [];
  const seen = new Set(seenEventIds);
  let nextSeq = lastSeq;
  let droppedDuplicates = 0;
  let droppedStale = 0;
  let gapDetected = false;
  let expectedSeq = lastSeq + 1;

  for (const event of sorted) {
    if (seen.has(event.eventId)) {
      droppedDuplicates += 1;
      continue;
    }
    if (event.seq <= lastSeq) {
      droppedStale += 1;
      continue;
    }
    if (event.seq !== expectedSeq) {
      gapDetected = true;
    }
    expectedSeq = event.seq + 1;
    seen.add(event.eventId);
    accepted.push(event);
    nextSeq = Math.max(nextSeq, event.seq);
  }

  return { accepted, nextSeq, droppedDuplicates, droppedStale, gapDetected, expectedSeq };
}
