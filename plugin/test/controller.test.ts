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
import type { Snapshot } from '../src/contracts/types';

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
      async listWriteRequests() {
        return { ok: true, value: [] };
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

  test('a failed job raises one notice on refresh', async () => {
    const { controller } = makeController('compile_failed');
    await controller.start();
    const job = controller.state.jobs[0]!;
    assert.equal(job.state, 'failed');
    assert.equal(controller.state.notice?.kind, 'error');
    const candidate = controller.state.issues
      .flatMap((issue) => issue.candidates)
      .find((entry) => entry.candidateId === job.candidateId);
    assert.equal(
      controller.state.notice?.text,
      t('job.failedNotice', {
        title: candidate?.title ?? job.candidateId,
        code: job.error?.code ?? t('common.unknown'),
      }),
    );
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

describe('in-plugin write path', () => {
  test('a pending write request is applied inside Zotero and reported once', async () => {
    const base = buildScenarioSnapshot('ready');
    const pending = base.jobs[0];
    assert.ok(pending);
    const snapshot = {
      ...base,
      jobs: [{ ...pending, state: 'pending_write' as const, stage: 'pending_write' as const,
               resultItem: null }],
    };
    const submitted: Array<{ name: string; payload: Record<string, unknown> }> = [];
    const bridge: WorkerBridge = {
      kind: 'file',
      async start() {},
      async stop() {},
      async readSnapshot() {
        return { ok: true as const, value: snapshot };
      },
      async pollEvents() {
        return { ok: true as const, value: { events: [], skipped: [] } };
      },
      async submit(command) {
        submitted.push({ name: command.name, payload: command.payload });
        return { ok: true as const, value: {
          requestId: command.requestId, correlationId: null,
          idempotencyKey: command.idempotencyKey ?? command.requestId,
          status: 'completed' as const, jobId: null, reason: null,
          occurredAt: '2026-12-11T09:00:00+00:00', duplicate: false, replayed: false,
          error: null } };
      },
      async listWriteRequests() {
        return { ok: true as const, value: [{
          path: 'writes/job.json',
          request: { jobId: pending.jobId, title: 'A paper', arxivId: '2612.17336',
                    tags: ['paperloop'], note: null,
                    attachments: [{ role: 'bilingual_pdf', path: 'C:/tmp/build/main.pdf' }] },
        }] };
      },
    };
    const created: string[] = [];
    const host = {
      Item: class {
        id = 0;
        key = '';
        setField(field: string, value: string) { created.push(`${field}=${value}`); }
        async saveTx() { this.id = 42; this.key = 'AAAA2345'; }
      },
      Attachments: {
        async importFromFile({ file }: { file: string }) {
          created.push(file);
          return { id: 43, key: 'BBBB2345' };
        },
      },
    } as never;

    const controller = new WorkbenchController({
      bridge,
      reader: new ExplicitAttachmentReader(new FakeReaderApi()),
      newId: makeIdFactory(),
      now: () => '2026-12-11T09:00:00+00:00',
      writer: { enabled: true, host },
    });
    await controller.start();

    assert.equal(submitted.length, 1);
    assert.equal(submitted[0].name, 'write.complete');
    assert.equal((submitted[0].payload.item as Record<string, unknown>).itemKey, 'AAAA2345');
    assert.deepEqual(created.filter((entry) => entry.includes('title=')), ['title=A paper']);
    assert.equal(created.filter((entry) => entry.includes('/main.pdf')).length, 1);

    await controller.refresh();
    assert.equal(submitted.length, 1, 'the same Job must not be written twice');
  });
});

describe('background refresh and reading queue', () => {
  function stubBridge(snapshot: Snapshot, overrides: Partial<WorkerBridge> = {}): WorkerBridge {
    return {
      kind: 'file',
      async start() {},
      async stop() {},
      async readSnapshot() {
        return { ok: true as const, value: structuredClone(snapshot) };
      },
      async pollEvents() {
        return { ok: true as const, value: { events: [], skipped: [] } };
      },
      async submit() {
        return { ok: false as const, issues: [] };
      },
      async listWriteRequests() {
        return { ok: true as const, value: [] };
      },
      ...overrides,
    };
  }

  function controllerFor(bridge: WorkerBridge): WorkbenchController {
    return new WorkbenchController({
      bridge,
      reader: new ExplicitAttachmentReader(new FakeReaderApi()),
      newId: makeIdFactory(),
      now: () => '2026-12-11T09:00:00+00:00',
    });
  }

  test('a background pass that finds nothing new leaves the store untouched', async () => {
    const controller = controllerFor(stubBridge(buildScenarioSnapshot('ready')));
    let notifications = 0;
    controller.store.subscribe(() => {
      notifications += 1;
    });

    await controller.start();
    const afterLoad = notifications;
    assert.ok(afterLoad > 0);

    assert.equal(await controller.refresh({ silent: true }), true);
    assert.equal(notifications, afterLoad);
    assert.equal(controller.state.status, 'ready');
  });

  test('an overlapping refresh queues exactly one more pass', async () => {
    const snapshot = buildScenarioSnapshot('candidate');
    let reads = 0;
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    const controller = controllerFor(stubBridge(snapshot, {
      async readSnapshot() {
        reads += 1;
        if (reads === 1) await gate;
        return { ok: true as const, value: structuredClone(snapshot) };
      },
    }));

    const first = controller.refresh();
    const second = controller.refresh();
    release();
    await Promise.all([first, second]);
    assert.equal(reads, 2);
  });

  test('a manual refresh that finds nothing new still ends its loading state', async () => {
    const controller = controllerFor(stubBridge(buildScenarioSnapshot('ready')));
    await controller.start();
    assert.equal(controller.state.status, 'ready');

    await controller.refresh();
    assert.equal(controller.state.status, 'ready');
  });

  test('the reading queue changes at once and the fake Worker keeps it', async () => {
    const { controller } = makeController('ready');
    await controller.start();

    await controller.enqueueReading('candidate', 'arxiv:0000.00001', 'later');
    assert.equal(controller.state.queues?.reading.length, 1);
    assert.equal(controller.state.queues?.reading[0]?.note, 'later');

    await controller.dequeueReading('candidate', 'arxiv:0000.00001');
    assert.equal(controller.state.queues?.reading.length, 0);
  });

  test('a refused reading command rolls the optimistic row back', async () => {
    const controller = controllerFor(stubBridge(buildScenarioSnapshot('ready'), {
      async submit() {
        return {
          ok: false as const,
          issues: [{ path: '$.name', code: 'missing_required' as const, message: 'bad' }],
        };
      },
    }));
    await controller.start();

    await controller.enqueueReading('candidate', 'arxiv:0000.00001');
    assert.equal(controller.state.queues?.reading.length, 0);
    assert.equal(controller.state.notice?.kind, 'error');
  });
});
