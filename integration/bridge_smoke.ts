import { spawnSync } from 'node:child_process';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { FileBridge } from '../plugin/src/bridge/fileBridge';
import { nodeFs } from '../plugin/test/helpers/nodeFs';
import type { Command } from '../plugin/src/contracts/types';

const projectRoot = path.resolve(process.argv[2] ?? '.');
const bridgeRoot = path.resolve(process.argv[3] ?? 'integration/bridge-smoke-run');
const reportPath = path.resolve(process.argv[4] ?? 'integration/results/bridge-smoke.json');

function runWorker(args: string[]): void {
  const result = spawnSync('python', ['-B', '-m', 'worker.paperloop_worker', ...args], {
    cwd: projectRoot,
    encoding: 'utf8',
    shell: false,
  });
  if (result.status !== 0) {
    throw new Error(`Worker failed (${result.status}): ${result.stdout}\n${result.stderr}`);
  }
}

function assert(condition: unknown, message: string): asserts condition {
  if (!condition) throw new Error(message);
}

async function main(): Promise<void> {
  await mkdir(bridgeRoot, { recursive: true });
  runWorker(['seed-issue', '--root', bridgeRoot, 'fixtures/issues/today.json']);

  const bridge = new FileBridge(bridgeRoot, nodeFs());
  await bridge.start();

  const initial = await bridge.readSnapshot();
  assert(initial.ok, `Initial snapshot invalid: ${JSON.stringify(initial.issues)}`);
  assert(initial.value.issues.length === 1, 'Expected one seeded issue');
  assert(initial.value.issues[0].candidates.length === 1, 'Expected one candidate');

  const command = JSON.parse(
    await readFile(path.join(projectRoot, 'fixtures/commands/select.json'), 'utf8'),
  ) as Command;
  const firstSubmit = await bridge.submit(command);
  assert(firstSubmit.ok, `Submit failed: ${JSON.stringify(firstSubmit.issues)}`);
  assert(firstSubmit.value.status === 'pending', 'Expected pending before Worker poll');

  runWorker(['poll', '--root', bridgeRoot]);
  const firstAck = await bridge.submit(command);
  assert(firstAck.ok, `ACK invalid: ${JSON.stringify(firstAck.issues)}`);
  assert(firstAck.value.status === 'completed', 'Expected completed ACK');
  assert(firstAck.value.replayed === true, 'Plugin should detect an identical request file');
  assert(firstAck.value.duplicate === false, 'First Worker execution must not be duplicate');

  runWorker(['poll', '--root', bridgeRoot]);
  const replayAck = await bridge.submit(command);
  assert(replayAck.ok, `Replay ACK invalid: ${JSON.stringify(replayAck.issues)}`);
  assert(replayAck.value.duplicate === true, 'Second Worker poll must mark the ACK duplicate');
  assert(replayAck.value.jobId === firstAck.value.jobId, 'Replay must keep the original Job ID');

  const finalSnapshot = await bridge.readSnapshot();
  assert(finalSnapshot.ok, `Final snapshot invalid: ${JSON.stringify(finalSnapshot.issues)}`);
  assert(finalSnapshot.value.jobs.length === 1, 'Expected exactly one Job');
  assert(finalSnapshot.value.jobs[0].state === 'queued', 'Expected queued Job');
  assert(finalSnapshot.value.jobs[0].stage === 'selected', 'Expected selected stage');

  const events = await bridge.pollEvents(0);
  assert(events.ok, `Events invalid: ${JSON.stringify(events.issues)}`);
  assert(events.value.events.length === 2, 'Expected issue.updated and job.updated');
  assert(events.value.events.map((event) => event.seq).join(',') === '1,2', 'Expected monotonic seq 1,2');

  const report = {
    status: 'PASS',
    bridgeRoot,
    firstAck: firstAck.value,
    replayAck: replayAck.value,
    snapshotSeq: finalSnapshot.value.seq,
    jobCount: finalSnapshot.value.jobs.length,
    job: finalSnapshot.value.jobs[0],
    eventNames: events.value.events.map((event) => event.name),
    eventSeq: events.value.events.map((event) => event.seq),
  };
  await mkdir(path.dirname(reportPath), { recursive: true });
  await writeFile(reportPath, `${JSON.stringify(report, null, 2)}\n`, 'utf8');
  console.log(JSON.stringify(report, null, 2));
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
