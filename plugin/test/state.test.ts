import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { describeCandidate, describeIssue, describeJob, readyContractViolation } from '../src/state/views';
import { FIXTURES } from '../src/fixtures';
import { initialState, reduce } from '../src/store/workbenchStore';
import { missingKeys, t } from '../src/i18n/zh-CN';
import type { Job } from '../src/contracts/types';

describe('job view', () => {
  test('compile failure shows the stable code, the stage and the retry hint', () => {
    const view = describeJob(FIXTURES.jobs.compileFailed);
    assert.equal(view.state, 'failed');
    assert.equal(view.stateLabel, '失败');
    assert.equal(view.errorCode, 'BASELINE_COMPILE_FAILED');
    assert.equal(view.errorStage, 'scaffolding');
    assert.equal(view.errorRetryable, true);
    assert.equal(view.errorCorrelationId, 'corr-compile-failed');
    assert.equal(view.deliverable, false);
    assert.equal(view.openOriginal.enabled, false);
    assert.equal(view.openBilingual.enabled, false);
    assert.equal(view.openBilingual.disabledReason, 'noArtifact');
  });

  test('pending_write shows the distinguishable reason and no attachmentId', () => {
    const view = describeJob(FIXTURES.jobs.pendingWrite);
    assert.equal(view.state, 'pending_write');
    assert.equal(view.pendingReason, 'zotero_not_running');
    assert.match(view.pendingReasonText ?? '', /Zotero 未运行/);
    assert.equal(view.openBilingual.enabled, false);
    assert.equal(view.openBilingual.disabledReason, 'missing');
    assert.equal(view.openBilingual.attachmentId, null);
    assert.equal(view.artifacts[0]?.status, 'pending_write');
  });

  test('a ready job exposes two distinct attachmentIds and is deliverable', () => {
    const view = describeJob(FIXTURES.jobs.ready);
    assert.equal(view.deliverable, true);
    assert.equal(view.contractViolation, null);
    assert.equal(view.openOriginal.enabled, true);
    assert.equal(view.openOriginal.attachmentId, 102);
    assert.equal(view.openBilingual.enabled, true);
    assert.equal(view.openBilingual.attachmentId, 103);
    assert.notEqual(view.openOriginal.attachmentId, view.openBilingual.attachmentId);
    assert.ok(view.artifacts.some((artifact) => artifact.qualityText));
  });

  test('ready without quality evidence is a contract violation, not a success', () => {
    const job = structuredClone(FIXTURES.jobs.ready) as Job;
    const bilingual = job.artifacts.find((artifact) => artifact.role === 'bilingual_pdf');
    assert.ok(bilingual);
    bilingual.quality = null;

    assert.equal(readyContractViolation(job), 'READY_WITHOUT_QUALITY_EVIDENCE');
    const view = describeJob(job);
    assert.equal(view.deliverable, false);
    assert.match(view.contractViolation ?? '', /READY_WITHOUT_QUALITY_EVIDENCE/);
  });

  test('ready without a LibraryItemRef is a contract violation', () => {
    const job = structuredClone(FIXTURES.jobs.ready) as Job;
    job.resultItem = null;
    assert.equal(readyContractViolation(job), 'READY_WITHOUT_LIBRARY_ITEM');
    assert.equal(describeJob(job).deliverable, false);
  });

  test('ready with an attachmentId that was never written back is a violation', () => {
    const job = structuredClone(FIXTURES.jobs.ready) as Job;
    const original = job.artifacts.find((artifact) => artifact.role === 'original_pdf');
    assert.ok(original);
    original.attachmentId = null;
    assert.equal(readyContractViolation(job), 'READY_WITHOUT_ATTACHMENT:original_pdf');
  });

  test('a missing attachment in the library disables the button with a reason', () => {
    const job = structuredClone(FIXTURES.jobs.ready) as Job;
    const bilingual = job.artifacts.find((artifact) => artifact.role === 'bilingual_pdf');
    assert.ok(bilingual);
    bilingual.status = 'missing_in_library';
    const view = describeJob(job);
    assert.equal(view.openBilingual.enabled, false);
    assert.equal(view.openBilingual.disabledReason, 'missingInLibrary');
  });

  test('progress is never invented when it is null', () => {
    const job = structuredClone(FIXTURES.jobs.ready) as Job;
    job.progress = null;
    const view = describeJob(job);
    assert.equal(view.percent, null);
    assert.equal(view.progressText, t('job.progressUnknown'));
  });
});

describe('candidate and issue views', () => {
  test('the candidate keeps unknown cost as unknown, never zero', () => {
    const view = describeCandidate(FIXTURES.issues.today.candidates[0]!);
    assert.equal(view.costText, t('candidate.costUnknown'));
    assert.equal(view.texLabel, t('tex.unknown'));
    assert.equal(view.canSelect, true);
    assert.equal(view.scoreDimensions.length, 6);
    assert.equal(view.evidenceLabel, t('evidence.abstract'));
  });

  test('a degraded source is surfaced, not hidden', () => {
    const view = describeIssue(FIXTURES.issues.today);
    assert.equal(view.degradedSources.length, 1);
    assert.equal(view.degradedSources[0]?.status, 'degraded');
    assert.equal(view.candidateCount, 1);
  });

  test('an empty issue has no candidates and no fake warning', () => {
    const view = describeIssue(FIXTURES.issues.empty);
    assert.equal(view.candidateCount, 0);
    assert.equal(view.degradedSources.length, 0);
    assert.equal(view.warnings.length, 0);
  });
});

describe('activity queues', () => {
  test('snapshot queues are kept for the activity panel', () => {
    const snapshot = {
      ...FIXTURES.snapshots.ready,
      queues: {
        machine: [],
        reading: [{ position: 1, targetKind: 'job', targetId: 'job-ready-synthetic',
                    addedAt: '2026-12-12T00:00:00Z', note: 'review' }],
      },
    };
    const state = reduce(initialState('candidate', 'fake'), { type: 'snapshot/loaded', snapshot });
    assert.equal(state.queues?.reading[0]?.targetId, 'job-ready-synthetic');
    assert.equal(state.queues?.reading[0]?.note, 'review');
  });
});

describe('zh-CN strings', () => {
  test('no key used by the views is missing', () => {
    describeCandidate(FIXTURES.issues.today.candidates[0]!);
    describeJob(FIXTURES.jobs.ready);
    describeJob(FIXTURES.jobs.pendingWrite);
    describeJob(FIXTURES.jobs.compileFailed);
    describeIssue(FIXTURES.issues.today);
    assert.deepEqual([...missingKeys], []);
  });

  test('a missing key falls back to the key itself', () => {
    assert.equal(t('does.not.exist'), 'does.not.exist');
  });

  test('placeholders are filled and null renders as a dash', () => {
    assert.equal(t('candidate.scoreTotal', { total: 82, grade: 'A' }), '总分 82（A）');
    assert.equal(t('job.errorStage', { stage: null }), '出错阶段：—');
  });
});
