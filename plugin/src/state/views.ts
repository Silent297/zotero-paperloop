/**
 * Pure view models for the workbench. No DOM, no Zotero, no IO — unit-testable in Node.
 */

import { t } from '../i18n/zh-CN';
import type { StringKey } from '../i18n/zh-CN';
import type { Candidate, DailyIssue, Job, Score } from '../contracts/types';
import type { PdfRole } from '../reader/adapter';

export interface ScoreDimensionView {
  key: keyof Score['dimensions'];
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
  scoreDimensions: ScoreDimensionView[];
  gateFailedText: string | null;
  why: { oneLine: string; method: string; result: string; comment: string };
  matchedProfile: string[];
  texLabel: string;
  duplicateText: string;
  userStateLabel: string;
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
    score,
    weight: candidate.score.weights[key as keyof Score['dimensions']],
  }));

  const duplicate = candidate.duplicate;
  const duplicateText =
    duplicate.status === 'none'
      ? t('candidate.duplicateNone')
      : t('candidate.duplicateFound', {
          status: duplicate.status,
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
    actions: candidate.actions,
    costText: candidate.costEstimate ? JSON.stringify(candidate.costEstimate) : t('candidate.costUnknown'),
    canSelect: candidate.actions.includes('build_bilingual') || candidate.actions.includes('import_original'),
    jobId: candidate.userState.jobId ?? null,
  };
}

export interface IssueView {
  issueId: string;
  metaText: string;
  isStale: boolean;
  warnings: string[];
  degradedSources: Array<{ name: string; status: string; warnings: string[] }>;
  candidateCount: number;
}

export function describeIssue(issue: DailyIssue): IssueView {
  return {
    issueId: issue.issueId,
    metaText: t('issue.meta', {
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
  attemptText: string;
  progressText: string;
  percent: number | null;
  errorCode: string | null;
  errorMessage: string | null;
  errorStage: string | null;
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
      : t('job.progress', {
          percent,
          done: progress?.done ?? 0,
          total: progress?.total ?? t('common.unknown'),
          unit: progress?.unit ?? t('common.unknown'),
        });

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
    attemptText: t('job.attempt', { attempt: job.attempt }),
    progressText,
    percent,
    errorCode: error?.code ?? null,
    errorMessage: error?.message ?? null,
    errorStage: error?.stage ?? null,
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
