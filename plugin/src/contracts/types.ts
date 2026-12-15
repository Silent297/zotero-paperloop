/**
 * Local TypeScript mirror of the shared PaperLoop contract v0.1.
 *
 * Canonical source: `contracts/v0.1/paperloop.schema.json` (owned by the main agent).
 * This file is a *mapping* only; it must never diverge from the canonical schema.
 * `test/contracts.test.ts` validates every fixture against the embedded schema copy.
 */

export const CONTRACT_VERSION = '0.1' as const;

export type ErrorCode =
  | 'SOURCE_UNAVAILABLE'
  | 'PAPER_MISMATCH'
  | 'ENV_DEPENDENCY_MISSING'
  | 'BASELINE_COMPILE_FAILED'
  | 'TRANSLATION_COUNT_MISMATCH'
  | 'CAPTION_INCOMPLETE'
  | 'VERIFY_COUNTS_FAILED'
  | 'QUALITY_DEGRADED'
  | 'ENGLISH_CHANGED'
  | 'ZOTERO_OFFLINE'
  | 'AUTH_REQUIRED'
  | 'AUTH_DENIED'
  | 'WRITE_LOCKED'
  | 'WRITE_CONFLICT'
  | 'SERVER_CHANGED'
  | 'UPLOAD_INTERRUPTED'
  | 'CONTRACT_MISMATCH'
  | 'BUDGET_EXCEEDED'
  | 'CANCELLED'
  | 'INTERNAL_ERROR';

export type JobState =
  | 'queued'
  | 'running'
  | 'needs_input'
  | 'pending_write'
  | 'writing'
  | 'ready'
  | 'degraded'
  | 'failed'
  | 'cancelled';

export type JobStage =
  | 'selected'
  | 'confirming_paper'
  | 'scaffolding'
  | 'translating_sections'
  | 'translating_captions'
  | 'verifying'
  | 'pending_write'
  | 'writing'
  | 'ready';

export type ArtifactRole =
  | 'original_pdf'
  | 'bilingual_pdf'
  | 'reading_nav_note'
  | 'source_project_zip'
  | 'delivery_note_md'
  | 'log'
  | 'qa_image';

export type ArtifactStatus =
  | 'pending_write'
  | 'ready'
  | 'degraded'
  | 'failed'
  | 'stale'
  | 'missing_in_library';

export type PendingWriteReason =
  | 'zotero_not_running'
  | 'not_authorized'
  | 'library_locked_409'
  | 'version_conflict_412'
  | 'server_id_changed'
  | 'other'
  | null;

export type EvidenceLevel = 'fulltext' | 'abstract' | 'metadata';
export type TexAvailability = 'unknown' | 'probing' | 'available' | 'none' | 'failed';
export type CandidateUserState = 'new' | 'ignored' | 'later' | 'selected' | 'imported' | 'expired';
export type CandidateAction = 'import_original' | 'build_bilingual' | 'ignore' | 'later' | 'open_existing';
export type SourceStatus = 'ok' | 'degraded' | 'failed';
export type AuthState = 'unknown' | 'not_required' | 'required' | 'authorized' | 'denied';

export type CommandName =
  | 'issue.generate'
  | 'select.submit'
  | 'job.cancel'
  | 'job.retry'
  | 'job.flushPendingWrite'
  | 'feedback.submit'
  | 'health.kick'
  | 'reading.enqueue'
  | 'reading.dequeue'
  | 'write.complete';

export type EventName =
  | 'issue.updated'
  | 'job.updated'
  | 'artifact.ready'
  | 'artifact.missing'
  | 'write.pending'
  | 'write.flushed'
  | 'job.failed'
  | 'health.changed';

export interface Identifiers {
  doi: string | null;
  arxivId: string | null;
  arxivVersion: string | null;
  pmid: string | null;
  openalexId: string | null;
}

export interface SourceRef {
  name: string;
  sourceId: string;
  url: string;
  status?: SourceStatus;
  warnings?: string[];
}

export interface ScoreDimensions {
  topic: number;
  method: number;
  source: number;
  network: number;
  application: number;
  archive: number;
}

export interface Score {
  total: number;
  grade: string;
  dimensions: ScoreDimensions;
  weights: ScoreDimensions;
  gatePassed: boolean;
  gateReason?: string | null;
  scorerVersion: string;
  computedAt?: string;
}

export interface LibraryItemRef {
  serverId: string;
  libraryId: number;
  itemId: number | null;
  itemKey: string | null;
  itemType?: string | null;
  title?: string | null;
  version?: number | null;
  exists: boolean;
  deleted: boolean;
}

export interface ArtifactPages {
  original?: number | null;
  bilingual?: number | null;
}

export interface Artifact {
  artifactId: string;
  jobId: string;
  role: ArtifactRole;
  status: ArtifactStatus;
  pathRef: string | null;
  sha256: string | null;
  bytes: number | null;
  pages?: ArtifactPages | null;
  attachmentId: number | null;
  attachmentKey: string | null;
  parentItem?: LibraryItemRef | null;
  quality?: Record<string, unknown> | null;
  provenance?: Record<string, unknown> | null;
}

export interface CandidateWhy {
  oneLine: string;
  method: string;
  result: string;
  comment: string;
  matchedProfile: string[];
  matchedLibraryRefs: string[];
}

export interface CandidateDuplicate {
  status: 'none' | 'same_doi' | 'same_arxiv' | 'same_title' | 'fuzzy';
  matches: LibraryItemRef[];
  confidence: number;
}

export interface CandidateUserStateRef {
  state: CandidateUserState;
  updatedAt: string;
  jobId?: string | null;
}

export interface Candidate {
  candidateId: string;
  issueId: string;
  identifiers: Identifiers;
  source: SourceRef;
  title: string;
  titleZh?: string | null;
  creators: string[];
  creatorsTotal?: number;
  venue?: string | null;
  publishedAt?: string | null;
  abstractSnippet?: string | null;
  evidenceLevel: EvidenceLevel;
  score: Score;
  why: CandidateWhy;
  texAvailability: TexAvailability;
  duplicate: CandidateDuplicate;
  userState: CandidateUserStateRef;
  actions: CandidateAction[];
  costEstimate?: Record<string, unknown> | null;
}

export interface DailyIssue {
  issueId: string;
  localDate: string;
  timeZone: string;
  profileId: string;
  profileVersion: string;
  generatedAt: string | null;
  generator: { name: string; version: string; model?: string | null };
  sources: SourceRef[];
  candidates: Candidate[];
  snapshotHash: string;
  warnings?: string[];
  isStale: boolean;
}

export interface ErrorInfo {
  code: ErrorCode;
  message: string;
  retryable: boolean;
  stage: string | null;
  detail?: string | null;
  correlationId: string;
}

export interface JobProgress {
  overall?: number;
  done?: number;
  total?: number | null;
  unit?: string | null;
}

export interface Job {
  jobId: string;
  candidateId: string;
  issueId?: string | null;
  kind: 'import_original' | 'build_bilingual';
  state: JobState;
  stage: JobStage;
  progress?: JobProgress | null;
  attempt: number;
  idempotencyKey: string;
  error?: ErrorInfo | null;
  pendingWriteReason?: PendingWriteReason;
  artifacts: Artifact[];
  resultItem: LibraryItemRef | null;
  cost?: Record<string, unknown> | null;
  createdAt: string;
  updatedAt: string;
}

export interface Command {
  contractVersion: typeof CONTRACT_VERSION;
  requestId: string;
  correlationId: string;
  producer: string;
  occurredAt: string;
  profileId?: string | null;
  serverId?: string | null;
  name: CommandName;
  idempotencyKey?: string;
  payload: Record<string, unknown>;
}

export interface Event {
  contractVersion: typeof CONTRACT_VERSION;
  eventId: string;
  seq: number;
  producer: string;
  occurredAt: string;
  name: EventName;
  payload: Record<string, unknown>;
}

/** Worker-written ACK for a command (`commands/ack/<requestId>.json`). */
export type AckStatus = 'accepted' | 'rejected' | 'completed' | 'failed';

export interface Ack {
  contractVersion: typeof CONTRACT_VERSION;
  requestId: string;
  correlationId: string;
  producer: string;
  occurredAt: string;
  status: AckStatus;
  duplicate?: boolean;
  payload?: Record<string, unknown> | null;
  error?: ErrorInfo | null;
}

export interface Health {
  workerVersion: string;
  contractVersion: typeof CONTRACT_VERSION;
  zoteroReachable: boolean;
  authState: AuthState;
  serverId: string | null;
}

export interface MachineQueueItem {
  jobId: string;
  state: string;
  stage: string | null;
  kind: string | null;
  candidateId: string | null;
}

export interface ReadingQueueItem {
  position: number;
  targetKind: string;
  targetId: string;
  addedAt: string;
  note: string | null;
}

export interface Queues {
  machine: MachineQueueItem[];
  reading: ReadingQueueItem[];
}

export interface Snapshot {
  contractVersion: typeof CONTRACT_VERSION;
  producer: string;
  occurredAt: string;
  seq: number;
  issues: DailyIssue[];
  jobs: Job[];
  queues?: Queues;
  health: Health;
}

export interface Feedback {
  feedbackId: string;
  target: { kind: 'candidate' | 'item' | 'job' | 'issue'; id: string };
  kind:
    | 'select'
    | 'ignore'
    | 'later'
    | 'open_original'
    | 'open_bilingual'
    | 'read_state'
    | 'rating'
    | 'hide_source'
    | 'boost_topic';
  readState?: 'unread' | 'opened' | 'reading' | 'finished' | 'archived' | null;
  rating?: number | null;
  reason?: string | null;
  clientTime: string;
  idempotencyKey: string;
  appliedToProfile: boolean;
}
