import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { describe, test } from 'node:test';

import {
  describeIssues,
  validateAck,
  validateArtifact,
  validateCandidate,
  validateCommand,
  validateDailyIssue,
  validateEvent,
  validateJob,
  validateSnapshot,
} from '../src/contracts/validate';
import { FIXTURES, FIXTURE_MANIFEST, buildScenarioSnapshot, SCENARIO_IDS } from '../src/fixtures';
import { canonicalSchemaPath, pluginSchemaPath } from './helpers/paths';

describe('contract v0.1 validation', () => {
  test('embedded schema copy is identical to contracts/v0.1', async () => {
    const [canonical, embedded] = await Promise.all([
      readFile(canonicalSchemaPath, 'utf8'),
      readFile(pluginSchemaPath, 'utf8'),
    ]);
    assert.equal(embedded, canonical, 'plugin/src/contracts/paperloop.schema.json 已与 canonical schema 不一致');
  });

  test('every manifest fixture validates against its definition', () => {
    const validators: Record<string, (value: unknown) => { ok: boolean }> = {
      DailyIssue: validateDailyIssue,
      Candidate: validateCandidate,
      Job: validateJob,
      Artifact: validateArtifact,
      Command: validateCommand,
      Event: validateEvent,
      Ack: validateAck,
      Snapshot: validateSnapshot,
    };

    const available: Record<string, unknown> = {
      'issues/empty.json': FIXTURES.issues.empty,
      'issues/today.json': FIXTURES.issues.today,
      'jobs/compile_failed.json': FIXTURES.jobs.compileFailed,
      'jobs/budget_exceeded.json': FIXTURES.jobs.budgetExceeded,
      'jobs/pending_write.json': FIXTURES.jobs.pendingWrite,
      'jobs/ready.json': FIXTURES.jobs.ready,
      'commands/select.json': FIXTURES.commands.select,
      'acks/select_completed.json': FIXTURES.acks.selectCompleted,
      'events/job_updated.json': FIXTURES.events.jobUpdated,
      'snapshots/ready.json': FIXTURES.snapshots.ready,
    };

    assert.equal(FIXTURE_MANIFEST.fixtures.length, 10);
    for (const entry of FIXTURE_MANIFEST.fixtures) {
      const value = available[entry.path];
      assert.ok(value, `缺少 fixture ${entry.path}`);
      const validator = validators[entry.definition];
      assert.ok(validator, `没有 ${entry.definition} 的校验器`);
      const result = validator(value);
      assert.ok(result.ok, `${entry.path} 未通过 ${entry.definition} 校验`);
    }
  });

  test('every fake scenario snapshot is contract valid', () => {
    for (const id of SCENARIO_IDS) {
      const result = validateSnapshot(buildScenarioSnapshot(id));
      assert.ok(result.ok, `场景 ${id} 快照不合规：${result.ok ? '' : describeIssues(result.issues)}`);
    }
  });

  test('a contract mismatch is reported, never thrown and never guessed', () => {
    const broken = structuredClone(FIXTURES.jobs.ready);
    // @ts-expect-error deliberately corrupting the payload
    delete broken.resultItem;
    // @ts-expect-error deliberately corrupting the payload
    broken.unknownField = 1;

    const result = validateJob(broken);
    assert.equal(result.ok, false);
    if (result.ok) return;
    const codes = result.issues.map((issue) => issue.code);
    assert.ok(codes.includes('missing_required'));
    assert.ok(codes.includes('unknown_property'));
    assert.match(describeIssues(result.issues), /missing_required/);
  });

  test('non-object input does not throw', () => {
    for (const value of [null, undefined, 42, 'x', [], true]) {
      const result = validateSnapshot(value);
      assert.equal(result.ok, false);
    }
  });

  test('a wrong contractVersion is rejected', () => {
    const snapshot = structuredClone(FIXTURES.snapshots.ready);
    // @ts-expect-error deliberately corrupting the payload
    snapshot.contractVersion = '0.2';
    const result = validateSnapshot(snapshot);
    assert.equal(result.ok, false);
    if (result.ok) return;
    assert.ok(result.issues.some((issue) => issue.code === 'const_mismatch'));
  });

  test('a timestamp without offset is rejected', () => {
    const job = structuredClone(FIXTURES.jobs.ready);
    job.updatedAt = '2026-12-10T08:30:00';
    const result = validateJob(job);
    assert.equal(result.ok, false);
    if (result.ok) return;
    assert.ok(result.issues.some((issue) => issue.code === 'format_mismatch'));
  });
});
