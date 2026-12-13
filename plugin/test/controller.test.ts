import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { FakeBridge } from '../src/bridge/fakeBridge';
import { ExplicitAttachmentReader } from '../src/reader/adapter';
import { FakeReaderApi, seedReadyAttachments } from '../src/reader/fakeReader';
import { WorkbenchController } from '../src/ui/controller';
import { createStore, initialState, reduce } from '../src/store/workbenchStore';
import { t } from '../src/i18n/zh-CN';
import { buildScenarioSnapshot } from '../src/fixtures';
import type { WorkerBridge } from '../src/bridge/types';
import type { Validated } from '../src/contracts/validate';

function makeIdFactory(): (prefix: string) => string {
  let counter = 0;
  return (prefix) => {
    counter += 1;
    return `${prefix}-test-${counter}`;
  };
}

function makeController(scenario: Parameters<typeof buildScenarioSnapshot>[0]) {
  const api = seedReadyAttachments(new FakeReaderApi());
  const bridge = new FakeBridge({ scenario });
  const controller = new WorkbenchController({
    bridge,
    reader: new ExplicitAttachmentReader(api),
    newId: makeIdFactory(),
    now: () => '2026-12-11T09:00:00+00:00',
  });
  return { api, bridge, controller };
}

describe('WorkbenchController', () => {
  test('a ready scenario opens the two PDFs by explicit attachmentId', async () => {
    const { api, controller } = makeController('ready');
    await controller.start();

    assert.equal(controller.state.status, 'ready');
    const job = controller.state.jobs[0]!;
    await controller.openPdf(job.jobId, 'original_pdf');
    await controller.openPdf(job.jobId, 'bilingual_pdf');

    assert.deepEqual(api.opened, [102, 103]);
    assert.equal(controller.state.openedKeys.length, 2);
    assert.equal(api.bestAttachmentCalls, 0);
  });

  test('a rating submits one explicit feedback command', async () => {
    const { bridge, controller } = makeController('ready');
    await controller.start();
    const job = controller.state.jobs[0]!;
    await controller.rateJob(job.jobId, 5);
    const command = bridge.submitted.at(-1);
    assert.equal(command?.name, 'feedback.submit');
    const payload = command?.payload as Record<string, unknown>;
    assert.equal(payload.kind, 'rating');
    assert.equal(payload.rating, 5);
    assert.equal(payload.appliedToProfile, false);
  });

  test('reading enqueue and dequeue submit explicit commands', async () => {
    const { bridge, controller } = makeController('ready');
    await controller.start();
    await controller.enqueueReading('candidate', 'arxiv:0000.00001', 'later');
    const enqueue = bridge.submitted.at(-1);
    assert.equal(enqueue?.name, 'reading.enqueue');
    assert.deepEqual(enqueue?.payload, { kind: 'candidate', target: 'arxiv:0000.00001', note: 'later' });
    await controller.dequeueReading('candidate', 'arxiv:0000.00001');
    const dequeue = bridge.submitted.at(-1);
    assert.equal(dequeue?.name, 'reading.dequeue');
    assert.deepEqual(dequeue?.payload, { kind: 'candidate', target: 'arxiv:0000.00001', note: null });
  });

  test('a double select creates one job and reports the idempotent replay', async () => {
    const { controller } = makeController('candidate');
    await controller.start();

    await controller.select('arxiv:0000.00001', 'build_bilingual');
    assert.equal(controller.state.jobs.length, 1);

    await controller.select('arxiv:0000.00001', 'build_bilingual');
    assert.equal(controller.state.jobs.length, 1);
    assert.equal(controller.state.notice?.text, t('candidate.select.replayed'));
  });

  test('a job that is not written back cannot be opened', async () => {
    const { api, controller } = makeController('pending_write');
    await controller.start();

    const job = controller.state.jobs[0]!;
    await controller.openPdf(job.jobId, 'bilingual_pdf');

    assert.equal(controller.state.notice?.kind, 'error');
    assert.deepEqual(api.opened, []);
    assert.deepEqual(api.probeCalls, []);
  });

  test('the fake can drive a selected job to ready and then open both PDFs', async () => {
    const { api, controller } = makeController('candidate');
    await controller.start();
    await controller.select('arxiv:0000.00001', 'build_bilingual');

    controller.advanceFakeToTerminal();
    await new Promise((resolve) => setTimeout(resolve, 20));

    const job = controller.state.jobs[0]!;
    assert.equal(job.state, 'ready');
    await controller.openPdf(job.jobId, 'original_pdf');
    await controller.openPdf(job.jobId, 'bilingual_pdf');
    assert.equal(api.opened.length, 2);
    assert.notEqual(api.opened[0], api.opened[1]);
  });

  test('switching scenario resets the workbench', async () => {
    const { controller } = makeController('candidate');
    await controller.start();
    assert.equal(controller.state.issues[0]?.candidates.length, 1);

    controller.setScenario('empty_issue');
    await new Promise((resolve) => setTimeout(resolve, 20));

    assert.equal(controller.state.scenario, 'empty_issue');
    assert.equal(controller.state.issues[0]?.candidates.length, 0);
    assert.equal(controller.state.jobs.length, 0);
  });

  test('a contract mismatch from the bridge is shown, not rendered as data', async () => {
    const brokenBridge: WorkerBridge = {
      kind: 'file',
      async start() {},
      async stop() {},
      async readSnapshot(): Promise<Validated<never>> {
        return {
          ok: false,
          issues: [{ path: '$.health', code: 'missing_required', message: '缺少必填字段 health' }],
        };
      },
      async pollEvents() {
        return { ok: true, value: { events: [], skipped: [] } };
      },
      async submit() {
        return { ok: false, issues: [] };
      },
    };

    const controller = new WorkbenchController({
      bridge: brokenBridge,
      reader: new ExplicitAttachmentReader(new FakeReaderApi()),
      newId: makeIdFactory(),
      now: () => '2026-12-11T09:00:00+00:00',
    });
    await controller.start();

    assert.equal(controller.state.status, 'contract_mismatch');
    assert.equal(controller.state.issues.length, 0);
    assert.equal(controller.state.notice?.kind, 'error');
  });
});

describe('workbench store', () => {
  test('state objects are never mutated in place', () => {
    const state = initialState('candidate', 'fake');
    const next = reduce(state, { type: 'snapshot/loading' });
    assert.notEqual(next, state);
    assert.equal(state.status, 'idle');
    assert.equal(next.status, 'loading');
  });

  test('pdf/opened is recorded once per key', () => {
    const store = createStore(initialState('ready', 'fake'));
    store.dispatch({ type: 'pdf/opened', key: 'job:original_pdf:102' });
    store.dispatch({ type: 'pdf/opened', key: 'job:original_pdf:102' });
    assert.equal(store.getState().openedKeys.length, 1);
  });

  test('scenario/changed clears jobs, events and notices', () => {
    let state = initialState('candidate', 'fake');
    state = reduce(state, { type: 'snapshot/loaded', snapshot: buildScenarioSnapshot('candidate') });
    state = reduce(state, { type: 'notice/set', notice: { kind: 'info', text: 'x' } });
    const reset = reduce(state, { type: 'scenario/changed', scenario: 'ready' });
    assert.equal(reset.jobs.length, 0);
    assert.equal(reset.notice, null);
    assert.equal(reset.scenario, 'ready');
  });
});
