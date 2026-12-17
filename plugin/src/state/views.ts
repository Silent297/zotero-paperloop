/**
 * Pure view models for the workbench. No DOM, no Zotero, no IO — unit-testable in Node.
 */

import { t, tOrRaw } from '../i18n/zh-CN';
import type { StringKey } from '../i18n/zh-CN';
import type { Candidate, DailyIssue, Job, Score } from '../contracts/types';
import type { PdfRole } from '../reader/adapter';

const ACTIVE_JOB_STATES: ReadonlySet<Job['state']> = new Set([
  'queued',
  'running',
  'needs_input',
  'pending_write',
  'writing',
]);

/** Quality keys this digest knows about; anything else is counted as "other". */
const RECOGNIZED_QUALITY_KEYS: ReadonlySet<string> = new Set([
  'englishIntact',
  'counts',
  'captions',
  'pagesSource',
  'pagesBilingual',
  'sections',
  'translatorUsage',
  'status',
  'checkerExitCodes',
  'elapsedSeconds',
]);

function num(value: unknown): number | null {
  return typeof value === 'number' && Number.isFinite(value) ? value : null;
}

function formatInt(value: number): string {
  return Math.round(value).toLocaleString('en-US');
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

/** True while a Job can still change on its own; the UI polls faster for these. */
export function isActiveJobState(state: Job['state']): boolean {
  return ACTIVE_JOB_STATES.has(state);
}

/**
 * Cost is a free-form object in v0.1 and `null` means unknown (never zero).
 * Only known numeric keys are rendered; anything else stays "unknown".
 */
function formatCost(cost: Record<string, unknown> | null | undefined): string {
  if (!isRecord(cost)) return t('candidate.costUnknown');
  const parts: string[] = [];
  const usd = num(cost.usd) ?? num(cost.usdEstimate) ?? num(cost.estimatedUsd);
  if (usd !== null) parts.push(t('cost.usd', { usd: usd.toFixed(2) }));
  const tokens = num(cost.tokens) ?? num(cost.totalTokens);
  if (tokens !== null) parts.push(t('cost.tokens', { tokens: formatInt(tokens) }));
  return parts.length > 0 ? parts.join(' · ') : t('candidate.costUnknown');
}

/**
 * One-line, human-readable digest of an artifact's `quality` object.
 *
 * The detailed quality schema is deferred to contract v0.2, so this only reads
 * keys whose shape it can verify and ignores everything else (counted as
 * "other"). It must never throw on an unknown structure.
 */
export function summarizeQuality(quality: Record<string, unknown> | null | undefined): string | null {
  if (!isRecord(quality)) return null;
  const parts: string[] = [];

  const intact = quality.englishIntact;
  if (typeof intact === 'boolean') {
    parts.push(t(intact ? 'quality.englishIntact' : 'quality.englishMissing'));
  } else if (typeof intact === 'string' && intact.length > 0) {
    parts.push(t('quality.englishIntact.value', { value: intact }));
  }

  const counts = quality.counts;
  if (isRecord(counts)) {
    const entries: string[] = [];
    for (const [key, labelKey] of [
      ['figures', 'quality.count.figures'],
      ['tables', 'quality.count.tables'],
      ['equations', 'quality.count.equations'],
    ] as const) {
      const value = num(counts[key]);
      if (value !== null) entries.push(t(labelKey, { count: value }));
    }
    if (entries.length > 0) parts.push(entries.join(' · '));
  }

  const captions = quality.captions;
  if (isRecord(captions)) {
    const inserted = num(captions.inserted);
    const total = num(captions.total) ?? num(captions.required);
    if (inserted !== null && total !== null) parts.push(t('quality.captions', { inserted, total }));
  }

  const pagesSource = num(quality.pagesSource);
  const pagesBilingual = num(quality.pagesBilingual);
  if (pagesSource !== null && pagesBilingual !== null) {
    parts.push(t('quality.pages', { source: pagesSource, bilingual: pagesBilingual }));
  } else if (pagesSource !== null || pagesBilingual !== null) {
    parts.push(t('quality.pages.single', { pages: pagesSource ?? pagesBilingual ?? 0 }));
  }

  const sections = quality.sections;
  if (Array.isArray(sections)) {
    const translated = sections.map((entry) => (isRecord(entry) ? num(entry.translated) : null));
    const sum = translated.every((value): value is number => value !== null)
      ? translated.reduce((total, value) => total + value, 0)
      : null;
    parts.push(
      sum === null
        ? t('quality.sections', { sections: sections.length })
        : t('quality.sections.translated', { sections: sections.length, translated: sum }),
    );
  }

  const usage = quality.translatorUsage;
  if (isRecord(usage)) {
    const calls = num(usage.calls);
    const tokens = num(usage.totalTokens);
    if (calls !== null && calls > 0) parts.push(t('quality.calls', { calls }));
    if (tokens !== null && tokens > 0) parts.push(t('quality.tokens', { tokens: formatInt(tokens) }));
  }

  if (quality.status === 'built') {
    parts.push(t('quality.built'));
  }

  const checker = quality.checkerExitCodes;
  if (isRecord(checker)) {
    const codes = Object.values(checker);
    const ok = codes.length > 0 && codes.every((code) => code === 0);
    parts.push(t(ok ? 'quality.checkerOk' : 'quality.checkerFailed'));
  }

  const other = Object.keys(quality).filter((key) => !RECOGNIZED_QUALITY_KEYS.has(key)).length;
  if (other > 0) parts.push(t('quality.other', { count: other }));

  return parts.length > 0 ? parts.join(' · ') : null;
}

export interface ScoreDimensionView {
  key: keyof Score['dimensions'];
  labelKey: StringKey;
  score: number;
  weight: number;
}

export interface CandidateView {
  candidateId: string;
  title: string;
  titleZh: string | null;
  creatorsText: string;
  venueText: string;
  publishedText: string;
  evidenceLabel: string;
  scoreTotalText: string;
  grade: string;
  scoreDimensions: ScoreDimensionView[];
  gateFailedText: string | null;
  why: { oneLine: string; method: string; result: string; comment: string };
  matchedProfile: string[];
  texLabel: string;
  duplicateText: string;
  userStateLabel: string;
  userState: Candidate['userState']['state'];
  actions: Candidate['actions'];
  costText: string;
  canSelect: boolean;
  jobId: string | null;
}

export function describeCandidate(candidate: Candidate): CandidateView {
  const creators = candidate.creators;
  const creatorsTotal = candidate.creatorsTotal ?? creators.length;
  const creatorsText =
    creators.length === 0
      ? t('common.none')
      : creatorsTotal > creators.length
        ? `${creators.join('、')} ${t('candidate.creatorsMore', { count: creatorsTotal })}`
        : creators.join('、');

  const dimensions = Object.entries(candidate.score.dimensions).map(([key, score]) => ({
    key: key as keyof Score['dimensions'],
    labelKey: `score.${key}` as StringKey,
    score,
    weight: candidate.score.weights[key as keyof Score['dimensions']],
  }));

  const duplicate = candidate.duplicate;
  const duplicateText =
    duplicate.status === 'none'
      ? t('candidate.duplicateNone')
      : t('candidate.duplicateFound', {
          status: t(`duplicate.${duplicate.status}` as StringKey),
          confidence: duplicate.confidence.toFixed(2),
        });

  return {
    candidateId: candidate.candidateId,
    title: candidate.title,
    titleZh: candidate.titleZh ?? null,
    creatorsText,
    venueText: candidate.venue ?? t('common.unknown'),
    publishedText: candidate.publishedAt ?? t('common.unknown'),
    evidenceLabel: t(`evidence.${candidate.evidenceLevel}` as StringKey),
    scoreTotalText: t('candidate.scoreTotal', { total: candidate.score.total, grade: candidate.score.grade }),
    grade: candidate.score.grade,
    scoreDimensions: dimensions,
    gateFailedText: candidate.score.gatePassed
      ? null
      : t('candidate.gateFailed', { reason: candidate.score.gateReason ?? t('common.unknown') }),
    why: {
      oneLine: candidate.why.oneLine,
      method: candidate.why.method,
      result: candidate.why.result,
      comment: candidate.why.comment,
    },
    matchedProfile: candidate.why.matchedProfile,
    texLabel: t(`tex.${candidate.texAvailability}` as StringKey),
    duplicateText,
    userStateLabel: t(`userState.${candidate.userState.state}` as StringKey),
    userState: candidate.userState.state,
    actions: candidate.actions,
    costText: formatCost(candidate.costEstimate),
    canSelect: candidate.actions.includes('build_bilingual') || candidate.actions.includes('import_original'),
    jobId: candidate.userState.jobId ?? null,
  };
}

export interface IssueView {
  issueId: string;
  metaText: string;
  metaFullText: string;
  isStale: boolean;
  warnings: string[];
  degradedSources: Array<{ name: string; status: string; warnings: string[] }>;
  candidateCount: number;
}

export function describeIssue(issue: DailyIssue): IssueView {
  return {
    issueId: issue.issueId,
    metaText: t('issue.meta', { date: issue.localDate, count: issue.candidates.length }),
    metaFullText: t('issue.metaFull', {
      date: issue.localDate,
      timeZone: issue.timeZone,
      profile: issue.profileId,
      version: issue.profileVersion,
    }),
    isStale: issue.isStale,
    warnings: issue.warnings ?? [],
    degradedSources: issue.sources
      .filter((source) => source.status === 'degraded' || source.status === 'failed')
      .map((source) => ({
        name: source.name,
        status: source.status ?? 'ok',
        warnings: source.warnings ?? [],
      })),
    candidateCount: issue.candidates.length,
  };
}

export interface OpenTargetView {
  role: PdfRole;
  enabled: boolean;
  attachmentId: number | null;
  attachmentKey: string | null;
  labelKey: StringKey;
  disabledReason: 'noArtifact' | 'notReady' | 'missingInLibrary' | 'missing' | null;
  disabledStatus: string | null;
}

export interface ArtifactView {
  artifactId: string;
  role: string;
  roleLabel: string;
  status: string;
  statusLabel: string;
  attachmentId: number | null;
  attachmentKey: string | null;
  text: string;
  qualitySummary: string | null;
  qualityText: string | null;
}

export interface JobView {
  jobId: string;
  candidateId: string;
  kindLabel: string;
  state: Job['state'];
  stage: Job['stage'];
  stateLabel: string;
  stageLabel: string;
  attempt: number;
  attemptText: string;
  isActive: boolean;
  progressText: string;
  percent: number | null;
  errorCode: string | null;
  errorMessage: string | null;
  errorStage: string | null;
  errorStageLabel: string | null;
  errorRetryable: boolean | null;
  errorCorrelationId: string | null;
  pendingReason: string | null;
  pendingReasonText: string | null;
  artifacts: ArtifactView[];
  openOriginal: OpenTargetView;
  openBilingual: OpenTargetView;
  deliverable: boolean;
  contractViolation: string | null;
}

function describeArtifact(artifact: Job['artifacts'][number]): ArtifactView {
  const roleLabel = t(`role.${artifact.role}` as StringKey);
  const statusLabel = t(`artifactStatus.${artifact.status}` as StringKey);
  const quality = artifact.quality as Record<string, unknown> | null | undefined;
  const qualityText = quality
    ? Object.entries(quality)
        .map(([key, value]) => `${key}=${typeof value === 'object' ? JSON.stringify(value) : String(value)}`)
        .join('；')
    : null;
  return {
    artifactId: artifact.artifactId,
    role: artifact.role,
    roleLabel,
    status: artifact.status,
    statusLabel,
    attachmentId: artifact.attachmentId,
    attachmentKey: artifact.attachmentKey,
    text:
      artifact.attachmentId === null
        ? t('job.artifactNoAttachment', { role: roleLabel, status: statusLabel })
        : t('job.artifact', { role: roleLabel, status: statusLabel, attachmentId: artifact.attachmentId }),
    qualitySummary: summarizeQuality(quality),
    qualityText,
  };
}

function openTarget(job: Job, role: PdfRole, labelKey: StringKey): OpenTargetView {
  const artifact = job.artifacts.find((entry) => entry.role === role);
  if (!artifact) {
    return {
      role,
      enabled: false,
      attachmentId: null,
      attachmentKey: null,
      labelKey,
      disabledReason: 'noArtifact',
      disabledStatus: null,
    };
  }
  if (artifact.status === 'missing_in_library') {
    return {
      role,
      enabled: false,
      attachmentId: artifact.attachmentId,
      attachmentKey: artifact.attachmentKey,
      labelKey,
      disabledReason: 'missingInLibrary',
      disabledStatus: artifact.status,
    };
  }
  if (artifact.attachmentId === null || !Number.isInteger(artifact.attachmentId) || artifact.attachmentId <= 0) {
    // Not written back yet: this is the pending_write case and must be distinguishable.
    return {
      role,
      enabled: false,
      attachmentId: null,
      attachmentKey: artifact.attachmentKey,
      labelKey,
      disabledReason: 'missing',
      disabledStatus: artifact.status,
    };
  }
  if (artifact.status !== 'ready') {
    return {
      role,
      enabled: false,
      attachmentId: artifact.attachmentId,
      attachmentKey: artifact.attachmentKey,
      labelKey,
      disabledReason: 'notReady',
      disabledStatus: artifact.status,
    };
  }
  return {
    role,
    enabled: true,
    attachmentId: artifact.attachmentId,
    attachmentKey: artifact.attachmentKey,
    labelKey,
    disabledReason: null,
    disabledStatus: null,
  };
}

/**
 * `ready` may only be shown as a deliverable when the machine evidence and the
 * LibraryItemRef are both present (state-machine v0.1, "迁移纪律").
 */
export function readyContractViolation(job: Job): string | null {
  if (job.state !== 'ready') return null;
  const item = job.resultItem;
  if (!item || !item.exists || item.deleted) return 'READY_WITHOUT_LIBRARY_ITEM';
  const required: PdfRole[] = job.kind === 'import_original' ? ['original_pdf'] : ['original_pdf', 'bilingual_pdf'];
  for (const role of required) {
    const artifact = job.artifacts.find((entry) => entry.role === role);
    if (!artifact || artifact.status !== 'ready') return `READY_WITHOUT_ARTIFACT:${role}`;
    if (artifact.attachmentId === null) return `READY_WITHOUT_ATTACHMENT:${role}`;
    if (role === 'bilingual_pdf' && !artifact.quality) return 'READY_WITHOUT_QUALITY_EVIDENCE';
  }
  return null;
}

export function describeJob(job: Job): JobView {
  const progress = job.progress ?? null;
  const percent =
    progress && typeof progress.overall === 'number' ? Math.round(Math.max(0, Math.min(1, progress.overall)) * 100) : null;
  const progressText =
    percent === null
      ? t('job.progressUnknown')
      : typeof progress?.total === 'number' && typeof progress?.done === 'number'
        ? progress.unit
          ? t('job.progress', {
              percent,
              done: progress.done,
              total: progress.total,
              unit: tOrRaw('progressUnit.', progress.unit),
            })
          : t('job.progressCount', { percent, done: progress.done, total: progress.total })
        : t('job.progressPercent', { percent });

  const error = job.error ?? null;
  const violation = readyContractViolation(job);

  return {
    jobId: job.jobId,
    candidateId: job.candidateId,
    kindLabel: t(`job.kind.${job.kind}` as StringKey),
    state: job.state,
    stage: job.stage,
    stateLabel: t(`state.${job.state}` as StringKey),
    stageLabel: t(`stage.${job.stage}` as StringKey),
    attempt: job.attempt,
    attemptText: t('job.attempt', { attempt: job.attempt }),
    isActive: isActiveJobState(job.state),
    progressText,
    percent,
    errorCode: error?.code ?? null,
    errorMessage: error?.message ?? null,
    errorStage: error?.stage ?? null,
    errorStageLabel: error?.stage ? tOrRaw('stage.', error.stage) : null,
    errorRetryable: error ? error.retryable : null,
    errorCorrelationId: error?.correlationId ?? null,
    pendingReason: job.pendingWriteReason ?? null,
    pendingReasonText: job.pendingWriteReason ? t(`job.pending.${job.pendingWriteReason}` as StringKey) : null,
    artifacts: job.artifacts.map(describeArtifact),
    openOriginal: openTarget(job, 'original_pdf', 'job.openOriginal'),
    openBilingual: openTarget(job, 'bilingual_pdf', 'job.openBilingual'),
    deliverable: violation === null && job.state === 'ready',
    contractViolation: violation,
  };
}
