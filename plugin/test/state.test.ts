import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { describeCandidate, describeIssue, describeJob, readyContractViolation, summarizeQuality } from '../src/state/views';
import { FIXTURES, buildScenarioSnapshot } from '../src/fixtures';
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

describe('quality summary', () => {
  test('known keys become one readable line', () => {
    const view = describeJob(FIXTURES.jobs.ready);
    const bilingual = view.artifacts.find((artifact) => artifact.role === 'bilingual_pdf');
    assert.equal(
      bilingual?.qualitySummary,
      '英文完好 8/8 · 图 2 · 表 1 · 公式 4 · 图表说明 3/3 · 校验通过',
    );
  });

  test('a real-shaped quality object is summarised without throwing', () => {
    const summary = summarizeQuality({
      captions: { insertable: 13, inserted: 13, provided: 13, required: 13, translated: true, unsupported: [] },
      counts: true,
      elapsedSeconds: 193.8,
      englishIntact: true,
      pagesBilingual: 30,
      pagesSource: 21,
      sections: [{ path: 'a.tex', translated: 7 }, { path: 'b.tex', translated: 27 }],
      status: 'built',
      translatorUsage: { calls: 0, completionTokens: 0, promptTokens: 0, seconds: 0, totalTokens: 0 },
    });
    assert.equal(summary, '英文完好 · 图表说明 13/13 · 页数 21→30 · 正文 2 节 · 已译 34 段 · 构建完成');
  });

  test('unknown shapes never throw and are counted, not dumped', () => {
    assert.equal(summarizeQuality(null), null);
    assert.equal(summarizeQuality({}), null);
    assert.equal(summarizeQuality({ pagesSource: 21 }), '页数 21');
    assert.equal(summarizeQuality({ sections: 'not-an-array', counts: 3 }), null);
    assert.equal(summarizeQuality({ weird: { nested: [1, 2] }, other: 'x' }), '另有 2 项');
  });
});

describe('issue selection and ratings', () => {
  function twoIssues() {
    const base = buildScenarioSnapshot('candidate');
    const older = structuredClone(base.issues[0]!);
    older.issueId = 'issue-2026-12-09-synthetic';
    older.localDate = '2026-12-09';
    return { ...base, issues: [older, ...base.issues] };
  }

  test('the newest issue is shown by default and a switch survives a reload', () => {
    let state = reduce(initialState('candidate', 'fake'), { type: 'snapshot/loaded', snapshot: twoIssues() });
    assert.equal(state.selectedIssueId, 'issue-2026-12-10-synthetic');
    assert.equal(state.selectedCandidateId, 'arxiv:0000.00001');

    state = reduce(state, { type: 'issue/selected', issueId: 'issue-2026-12-09-synthetic' });
    assert.equal(state.selectedIssueId, 'issue-2026-12-09-synthetic');
    assert.equal(state.selectedCandidateId, 'arxiv:0000.00001');

    state = reduce(state, { type: 'snapshot/loaded', snapshot: twoIssues() });
    assert.equal(state.selectedIssueId, 'issue-2026-12-09-synthetic');

    state = reduce(state, { type: 'issue/selected', issueId: 'does-not-exist' });
    assert.equal(state.selectedIssueId, 'issue-2026-12-09-synthetic');
  });

  test('a rating is echoed locally and a scenario change clears it', () => {
    let state = reduce(initialState('ready', 'fake'), { type: 'job/rated', jobId: 'job-ready-synthetic', rating: 5 });
    assert.equal(state.ratings['job-ready-synthetic'], 5);
    state = reduce(state, { type: 'job/rated', jobId: 'job-ready-synthetic', rating: 1 });
    assert.equal(state.ratings['job-ready-synthetic'], 1);
    const reset = reduce(state, { type: 'scenario/changed', scenario: 'candidate' });
    assert.deepEqual(reset.ratings, {});
  });
});

describe('optimistic reading queue', () => {
  const item = {
    position: 1,
    targetKind: 'candidate',
    targetId: 'arxiv:0000.00001',
    addedAt: '2026-12-17T00:00:00Z',
    note: null,
  };

  test('enqueue adds once, dequeue removes, an unknown target changes nothing', () => {
    let state = reduce(initialState('ready', 'fake'), { type: 'reading/optimistic', op: 'enqueue', item });
    assert.equal(state.queues?.reading.length, 1);

    state = reduce(state, { type: 'reading/optimistic', op: 'enqueue', item });
    assert.equal(state.queues?.reading.length, 1);

    state = reduce(state, { type: 'reading/optimistic', op: 'dequeue', item });
    assert.equal(state.queues?.reading.length, 0);

    const same = reduce(state, { type: 'reading/optimistic', op: 'dequeue', item });
    assert.equal(same, state);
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
