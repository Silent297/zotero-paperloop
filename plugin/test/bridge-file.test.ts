import assert from 'node:assert/strict';
import { mkdtemp, readdir, readFile, writeFile, mkdir } from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { describe, test } from 'node:test';

import { FileBridge, LATEST_SNAPSHOT_FILE } from '../src/bridge/fileBridge';
import { FIXTURES, buildScenarioSnapshot } from '../src/fixtures';
import { nodeFs } from './helpers/nodeFs';
import type { Command } from '../src/contracts/types';

async function tempRoot(): Promise<string> {
  return mkdtemp(path.join(os.tmpdir(), 'paperloop-bridge-'));
}

function command(overrides: Partial<Command> = {}): Command {
  return { ...structuredClone(FIXTURES.commands.select), ...overrides };
}

describe('FileBridge', () => {
  test('normalizes a Windows root so Zotero never sees mixed separators', async () => {
    const root = await tempRoot();
    await mkdir(path.join(root, 'snapshots'), { recursive: true });
    await writeFile(path.join(root, 'snapshots', LATEST_SNAPSHOT_FILE),
                    JSON.stringify(buildScenarioSnapshot('ready')), 'utf8');
    const seen: string[] = [];
    const inner = nodeFs();
    const bridge = new FileBridge(`${root}\\nested\\..\\`, {
      ...inner,
      readText: async (file: string) => {
        seen.push(file);
        return inner.readText(file);
      },
    });
    const snapshot = await bridge.readSnapshot();
    assert.equal(snapshot.ok, true);
    assert.equal(seen.length, 1);
    // Zotero requires native separators on Windows; a POSIX drive path is rejected.
    assert.ok(!/^[A-Za-z]:\//.test(seen[0]), `path is not native: ${seen[0]}`);
    assert.ok(!/\\\//.test(seen[0]), `path mixes separators: ${seen[0]}`);
    assert.ok(seen[0].endsWith('snapshots\\latest.json') || seen[0].endsWith('snapshots/latest.json'),
              `unexpected snapshot path: ${seen[0]}`);
  });

  test('reads the fixed snapshots/latest.json', async () => {
    const root = await tempRoot();
    await mkdir(path.join(root, 'snapshots'), { recursive: true });
    const snapshot = buildScenarioSnapshot('ready');
    await writeFile(path.join(root, 'snapshots', LATEST_SNAPSHOT_FILE), JSON.stringify(snapshot), 'utf8');

    const bridge = new FileBridge(root, nodeFs());
    const result = await bridge.readSnapshot();
    assert.ok(result.ok, 'latest.json 应通过契约校验');
    if (!result.ok) return;
    assert.equal(result.value.seq, snapshot.seq);
    assert.equal(result.value.jobs[0]?.jobId, 'job-ready-synthetic');
  });

  test('a missing snapshot is a not_found, not a crash', async () => {
    const bridge = new FileBridge(await tempRoot(), nodeFs());
    const result = await bridge.readSnapshot();
    assert.equal(result.ok, false);
    if (result.ok) return;
    assert.equal(result.issues[0]?.code, 'not_found');
  });

  test('malformed JSON and contract mismatches are reported, never rendered', async () => {
    const root = await tempRoot();
    await mkdir(path.join(root, 'snapshots'), { recursive: true });
    await writeFile(path.join(root, 'snapshots', LATEST_SNAPSHOT_FILE), '{ not json', 'utf8');
    const malformed = await new FileBridge(root, nodeFs()).readSnapshot();
    assert.equal(malformed.ok, false);
    if (!malformed.ok) assert.equal(malformed.issues[0]?.code, 'io_error');

    const broken = structuredClone(buildScenarioSnapshot('ready'));
    // @ts-expect-error deliberately corrupting the payload
    delete broken.health;
    await writeFile(path.join(root, 'snapshots', LATEST_SNAPSHOT_FILE), JSON.stringify(broken), 'utf8');
    const mismatch = await new FileBridge(root, nodeFs()).readSnapshot();
    assert.equal(mismatch.ok, false);
    if (!mismatch.ok) {
      assert.ok(mismatch.issues.some((issue) => issue.code === 'missing_required'));
    }
  });

  test('a half-written .tmp snapshot is never read', async () => {
    const root = await tempRoot();
    await mkdir(path.join(root, 'snapshots'), { recursive: true });
    await writeFile(path.join(root, 'snapshots', `${LATEST_SNAPSHOT_FILE}.tmp`), '{ partial', 'utf8');

    const result = await new FileBridge(root, nodeFs()).readSnapshot();
    assert.equal(result.ok, false);
    if (!result.ok) assert.equal(result.issues[0]?.code, 'not_found');
  });

  test('submit writes one immutable outbox file named after the requestId', async () => {
    const root = await tempRoot();
    const bridge = new FileBridge(root, nodeFs(), { now: () => '2026-12-11T09:00:00+00:00' });
    const result = await bridge.submit(command());
    assert.ok(result.ok);
    if (!result.ok) return;
    assert.equal(result.value.status, 'pending');
    assert.equal(result.value.replayed, false);

    const outbox = path.join(root, 'commands', 'outbox');
    const files = await readdir(outbox);
    assert.deepEqual(files, ['req-select-0001.json']);

    const written = JSON.parse(await readFile(path.join(outbox, 'req-select-0001.json'), 'utf8'));
    assert.equal(written.requestId, 'req-select-0001');
    assert.equal(written.name, 'select.submit');
  });

  test('a repeated requestId does not rewrite the outbox file', async () => {
    const root = await tempRoot();
    const bridge = new FileBridge(root, nodeFs());
    await bridge.submit(command());
    const outbox = path.join(root, 'commands', 'outbox', 'req-select-0001.json');
    const before = await readFile(outbox, 'utf8');

    const second = await bridge.submit(command());
    assert.ok(second.ok);
    if (!second.ok) return;
    assert.equal(second.value.replayed, true);

    const after = await readFile(outbox, 'utf8');
    assert.equal(after, before);
  });

  test('an ACK file is validated against $defs/Ack and mapped for the UI', async () => {
    const root = await tempRoot();
    const bridge = new FileBridge(root, nodeFs());
    await bridge.submit(command());

    await mkdir(path.join(root, 'commands', 'ack'), { recursive: true });
    await writeFile(
      path.join(root, 'commands', 'ack', 'req-select-0001.json'),
      JSON.stringify(FIXTURES.acks.selectCompleted),
      'utf8',
    );

    const result = await bridge.submit(command());
    assert.ok(result.ok);
    if (!result.ok) return;
    assert.equal(result.value.status, 'completed');
    assert.equal(result.value.jobId, 'job-ready-synthetic');
    assert.equal(result.value.replayed, true);
    assert.equal(result.value.error, null);
  });

  test('an ACK for another requestId is a contract mismatch', async () => {
    const root = await tempRoot();
    const bridge = new FileBridge(root, nodeFs());
    await bridge.submit(command({ requestId: 'req-other' }));
    await mkdir(path.join(root, 'commands', 'ack'), { recursive: true });
    await writeFile(
      path.join(root, 'commands', 'ack', 'req-other.json'),
      JSON.stringify(FIXTURES.acks.selectCompleted),
      'utf8',
    );

    const result = await bridge.submit(command({ requestId: 'req-other' }));
    assert.equal(result.ok, false);
    if (result.ok) return;
    assert.ok(result.issues.some((issue) => issue.code === 'const_mismatch'));
  });

  test('events after sinceSeq are returned, malformed files are skipped deterministically', async () => {
    const root = await tempRoot();
    await mkdir(path.join(root, 'events'), { recursive: true });
    const event = FIXTURES.events.jobUpdated;
    await writeFile(
      path.join(root, 'events', `${event.seq}-${event.eventId}.json`),
      JSON.stringify(event),
      'utf8',
    );
    await writeFile(path.join(root, 'events', '2-broken.json'), '{ oops', 'utf8');
    await writeFile(
      path.join(root, 'events', '3-wrong-contract.json'),
      JSON.stringify({ ...event, seq: 3, eventId: 'event-3', name: 'not.a.real.event' }),
      'utf8',
    );

    const bridge = new FileBridge(root, nodeFs());
    const poll = await bridge.pollEvents(0);
    assert.ok(poll.ok);
    if (!poll.ok) return;
    assert.equal(poll.value.events.length, 1);
    assert.equal(poll.value.events[0]?.eventId, 'event-job-0001');
    assert.equal(poll.value.skipped.length, 2);
    assert.deepEqual(
      poll.value.skipped.map((entry) => entry.reason).sort(),
      ['contract_mismatch', 'malformed_json'],
    );

    const tail = await bridge.pollEvents(event.seq);
    assert.ok(tail.ok);
    if (!tail.ok) return;
    assert.equal(tail.value.events.length, 0);
  });
});
