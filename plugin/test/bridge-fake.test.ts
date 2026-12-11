import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { FakeBridge } from '../src/bridge/fakeBridge';
import { mergeEvents } from '../src/bridge/types';
import { FIXTURES } from '../src/fixtures';
import type { Command, Event } from '../src/contracts/types';

function selectCommand(overrides: Partial<Command> = {}): Command {
  return { ...structuredClone(FIXTURES.commands.select), ...overrides };
}

describe('FakeBridge', () => {
  test('candidate scenario starts with one candidate and no job', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();
    const snapshot = await bridge.readSnapshot();
    assert.ok(snapshot.ok);
    if (!snapshot.ok) return;
    assert.equal(snapshot.value.issues.length, 1);
    assert.equal(snapshot.value.issues[0]?.candidates.length, 1);
    assert.equal(snapshot.value.jobs.length, 0);
  });

  test('a select command creates exactly one job', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();

    const first = await bridge.submit(selectCommand());
    assert.ok(first.ok);
    if (!first.ok) return;
    assert.equal(first.value.status, 'accepted');
    assert.equal(first.value.replayed, false);
    assert.ok(first.value.jobId);

    assert.equal(bridge.peekJobs().length, 1);
  });

  test('the same requestId replays the first ACK and creates no second job', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();

    const command = selectCommand();
    const first = await bridge.submit(command);
    const second = await bridge.submit(command);

    assert.ok(first.ok && second.ok);
    if (!first.ok || !second.ok) return;
    assert.equal(second.value.replayed, true);
    assert.equal(second.value.jobId, first.value.jobId);
    assert.equal(second.value.occurredAt, first.value.occurredAt);
    assert.equal(bridge.peekJobs().length, 1);
  });

  test('a new requestId with the same idempotencyKey still creates no second job', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();

    const first = await bridge.submit(selectCommand());
    const second = await bridge.submit(selectCommand({ requestId: 'req-select-0002' }));

    assert.ok(first.ok && second.ok);
    if (!first.ok || !second.ok) return;
    assert.equal(second.value.replayed, true);
    assert.equal(second.value.jobId, first.value.jobId);
    assert.equal(bridge.peekJobs().length, 1);
  });

  test('a different idempotencyKey is a different command', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();

    await bridge.submit(selectCommand());
    await bridge.submit(selectCommand({ requestId: 'req-select-0003', idempotencyKey: 'other-key' }));

    assert.equal(bridge.peekJobs().length, 2);
  });

  test('an empty issue rejects the select without creating a job', async () => {
    const bridge = new FakeBridge({ scenario: 'empty_issue' });
    await bridge.start();

    const result = await bridge.submit(selectCommand());
    assert.ok(result.ok);
    if (!result.ok) return;
    assert.equal(result.value.status, 'rejected');
    assert.equal(result.value.reason, 'CANDIDATE_NOT_FOUND');
    assert.equal(result.value.jobId, null);
    assert.equal(bridge.peekJobs().length, 0);
  });

  test('the fake drives a job to ready with two distinct attachments', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();
    await bridge.submit(selectCommand());
    bridge.advanceToTerminal();

    const jobs = bridge.peekJobs();
    assert.equal(jobs.length, 1);
    const job = jobs[0]!;
    assert.equal(job.state, 'ready');
    assert.equal(job.stage, 'ready');
    assert.ok(job.resultItem);
    const original = job.artifacts.find((artifact) => artifact.role === 'original_pdf');
    const bilingual = job.artifacts.find((artifact) => artifact.role === 'bilingual_pdf');
    assert.ok(original && bilingual);
    assert.ok(original.attachmentId && bilingual.attachmentId);
    assert.notEqual(original.attachmentId, bilingual.attachmentId);
    assert.ok(bilingual.quality, 'ready 必须带质量证据');
  });

  test('the compile_failed scenario stops at scaffolding with a stable error code', async () => {
    const bridge = new FakeBridge({ scenario: 'compile_failed' });
    await bridge.start();
    await bridge.submit(selectCommand({ idempotencyKey: 'failed-key' }));
    bridge.advanceToTerminal();

    const job = bridge.peekJobs().find((entry) => entry.state === 'failed');
    assert.ok(job);
    assert.equal(job.stage, 'scaffolding');
    assert.equal(job.error?.code, 'BASELINE_COMPILE_FAILED');
    assert.equal(job.error?.stage, 'scaffolding');
  });

  test('the pending_write scenario keeps attachmentId null', async () => {
    const bridge = new FakeBridge({ scenario: 'pending_write' });
    await bridge.start();
    await bridge.submit(selectCommand({ idempotencyKey: 'pending-key' }));
    bridge.advanceToTerminal();

    const job = bridge.peekJobs().find((entry) => entry.state === 'pending_write');
    assert.ok(job);
    assert.equal(job.pendingWriteReason, 'zotero_not_running');
    const artifact = job.artifacts.find((entry) => entry.role === 'bilingual_pdf');
    assert.ok(artifact);
    assert.equal(artifact.attachmentId, null);
    assert.equal(job.resultItem, null);
  });

  test('a seeded terminal job is never advanced again', async () => {
    const bridge = new FakeBridge({ scenario: 'ready' });
    await bridge.start();
    const before = bridge.peekJobs()[0]!;
    bridge.advance(5);
    const after = bridge.peekJobs()[0]!;
    assert.equal(after.state, before.state);
    assert.equal(after.updatedAt, before.updatedAt);
  });

  test('events are monotonic and only returned after sinceSeq', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();
    await bridge.submit(selectCommand());
    bridge.advance(3);

    const all = await bridge.pollEvents(0);
    assert.ok(all.ok);
    if (!all.ok) return;
    const seqs = all.value.events.map((event) => event.seq);
    assert.deepEqual([...seqs].sort((a, b) => a - b), seqs);
    assert.ok(seqs.length >= 3);

    const last = seqs[seqs.length - 1]!;
    const tail = await bridge.pollEvents(last);
    assert.ok(tail.ok);
    if (!tail.ok) return;
    assert.equal(tail.value.events.length, 0);
  });

  test('an invalid command is rejected as a contract mismatch', async () => {
    const bridge = new FakeBridge({ scenario: 'candidate' });
    await bridge.start();
    // @ts-expect-error deliberately invalid
    const result = await bridge.submit({ ...selectCommand(), requestId: undefined });
    assert.equal(result.ok, false);
  });
});

describe('mergeEvents', () => {
  const event = (seq: number, eventId: string): Event => ({
    contractVersion: '0.1',
    eventId,
    seq,
    producer: 'paperloop-worker/0.0.0',
    occurredAt: '2026-12-10T08:00:00+08:00',
    name: 'job.updated',
    payload: {},
  });

  test('duplicates and already-seen events are dropped', () => {
    const seen = new Set(['event-1']);
    const result = mergeEvents(1, seen, [event(1, 'event-1'), event(2, 'event-2'), event(2, 'event-2')]);
    assert.equal(result.accepted.length, 1);
    assert.equal(result.accepted[0]?.eventId, 'event-2');
    assert.equal(result.droppedDuplicates, 2);
    assert.equal(result.droppedStale, 0);
    assert.equal(result.nextSeq, 2);
  });

  test('out-of-order events are sorted, older ones dropped', () => {
    const result = mergeEvents(2, new Set(), [event(4, 'event-4'), event(3, 'event-3'), event(1, 'event-1')]);
    assert.deepEqual(result.accepted.map((entry) => entry.seq), [3, 4]);
    assert.equal(result.droppedStale, 1);
    assert.equal(result.nextSeq, 4);
  });

  test('a gap is reported so the caller re-reads the snapshot', () => {
    const result = mergeEvents(1, new Set(), [event(5, 'event-5')]);
    assert.equal(result.gapDetected, true);
    assert.equal(result.expectedSeq, 6);
  });

  test('a contiguous batch reports no gap', () => {
    const result = mergeEvents(1, new Set(), [event(2, 'event-2'), event(3, 'event-3')]);
    assert.equal(result.gapDetected, false);
    assert.equal(result.nextSeq, 3);
  });
});
