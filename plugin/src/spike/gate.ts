/**
 * Opt-in M2 gate probe.
 *
 * It drives the **real** plugin controller: a FileBridge rooted at the Worker's
 * published bridge directory, and the real Zotero reader. It then opens the
 * original and bilingual PDFs of one ready Job strictly by the `attachmentId`
 * recorded on each artifact, and writes a JSON report.
 *
 * Nothing here fakes a bridge: if the snapshot is missing or the artifacts are
 * not ready, the report says so.
 */
import { FileBridge } from '../bridge/fileBridge';
import { ExplicitAttachmentReader } from '../reader/adapter';
import { WorkbenchController } from '../ui/controller';
import { ZoteroFs } from '../content/zoteroFs';
import { ZoteroReaderAdapter } from '../content/zoteroReaderApi';
import { ioUtils } from '../content/zotero';
import type { ZoteroGlobal } from '../content/zotero';

export interface GateOptions {
  zotero: ZoteroGlobal;
  rootURI: string;
  bridgeRoot: string;
  jobId: string;
  reportPath: string;
  configPath?: string;
}

const ROLES = ['original_pdf', 'bilingual_pdf'] as const;

export async function runGate(options: GateOptions): Promise<Record<string, unknown>> {
  const report: Record<string, unknown> = {
    startedAt: new Date().toISOString(),
    bridgeRoot: options.bridgeRoot,
    expectedJobId: options.jobId,
    roles: [...ROLES],
  };
  let bridgeRoot = options.bridgeRoot;
  if (options.configPath) {
    // Read the bridge root from a small JSON file: a pref edited while Zotero is
    // shutting down can be overwritten by its own prefs.js flush.
    try {
      const raw = await ioUtils().readUTF8(options.configPath);
      const config = JSON.parse(raw) as { bridgeRoot?: string; jobId?: string };
      if (typeof config.bridgeRoot === 'string' && config.bridgeRoot) bridgeRoot = config.bridgeRoot;
      if (typeof config.jobId === 'string' && config.jobId) options = { ...options, jobId: config.jobId };
      report.configPath = options.configPath;
    } catch (error) {
      report.configError = String(error);
    }
  }
  report.bridgeRoot = bridgeRoot;
  const bridge = new FileBridge(bridgeRoot, new ZoteroFs());
  let mark = async (suffix: string, text: string): Promise<void> => {
    try {
      await ioUtils().writeUTF8(`${options.reportPath}${suffix}`, text);
    } catch {
      /* markers are best effort */
    }
  };
  await mark('.started', new Date().toISOString());
  const controller = new WorkbenchController({
    bridge,
    reader: new ExplicitAttachmentReader(new ZoteroReaderAdapter(options.zotero)),
  });
  try {
    // Record the raw bridge verdict first: the controller folds "missing file",
    // "io error" and "schema mismatch" into one status, which is useless alone.
    const snapshot = await bridge.readSnapshot();
    const events = await bridge.pollEvents(0);
    report.bridgeSnapshot = snapshot.ok
      ? { ok: true, jobs: snapshot.value.jobs.length }
      : { ok: false, issues: snapshot.issues };
    report.bridgeEvents = events.ok
      ? { ok: true, events: events.value.events.length, skipped: events.value.skipped }
      : { ok: false, issues: events.issues };
    await controller.start();
    report.contractDetail = controller.state.contractDetail;
    await mark('.snapshot', JSON.stringify({ status: controller.state.status,
      bridgeKind: controller.state.bridgeKind, jobs: controller.state.jobs.length }));
    const state = controller.state;
    const job = state.jobs.find((entry) => entry.jobId === options.jobId) ?? null;
    report.bridgeKind = state.bridgeKind;
    report.status = state.status;
    report.issueIds = state.issues.map((issue) => issue.issueId);
    report.jobs = state.jobs.map((entry) => ({ jobId: entry.jobId, state: entry.state, stage: entry.stage }));
    report.jobFound = Boolean(job);
    report.jobState = job?.state ?? null;
    report.jobStage = job?.stage ?? null;
    report.resultItem = job?.resultItem ?? null;
    report.artifacts = (job?.artifacts ?? []).map((artifact) => ({
      role: artifact.role,
      status: artifact.status,
      attachmentId: artifact.attachmentId ?? null,
      attachmentKey: artifact.attachmentKey ?? null,
      pathRef: artifact.pathRef,
    }));

    const reads: Record<string, unknown> = {};
    for (const role of ROLES) {
      const before = controller.state.openedKeys.length;
      await mark(`.open-${role}`, new Date().toISOString());
      // `Zotero.Reader.open` can wait on a reader UI that never settles; a timeout
      // keeps the report honest ("opened" vs "timed out") instead of hanging.
      const timeout = new Promise<'timeout'>((resolve) => setTimeout(() => resolve('timeout'), 20000));
      const opened = await Promise.race([controller.openPdf(options.jobId, role).then(() => 'ok' as const), timeout]);
      const keys = controller.state.openedKeys.slice(before);
      const notice = controller.state.notice;
      reads[role] = {
        settled: opened,
        openedKeys: keys,
        notice: notice ? { kind: notice.kind, text: notice.text } : null,
      };
      await mark(`.done-${role}`, JSON.stringify(reads[role]));
    }
    report.reads = reads;
    report.readerTabs = await readerTabItemIds(options.zotero);
  } catch (error) {
    report.error = String(error);
  }
  report.finishedAt = new Date().toISOString();
  try {
    await ioUtils().writeUTF8(options.reportPath, `${JSON.stringify(report, null, 2)}\n`);
    report.reportWritten = true;
  } catch (error) {
    report.reportWritten = false;
    report.writeError = String(error);
  }
  await controller.dispose().catch(() => undefined);
  return report;
}

export async function readerTabItemIds(zotero: ZoteroGlobal): Promise<number[]> {
  try {
    const tabs = (zotero as unknown as { Zotero_Tabs?: { _tabs?: Array<{ type?: string; data?: { itemID?: number } }> } })
      .Zotero_Tabs;
    const list = tabs?._tabs ?? [];
    return list
      .filter((tab) => typeof tab.type === 'string' && tab.type.startsWith('reader'))
      .map((tab) => tab.data?.itemID ?? -1);
  } catch {
    return [];
  }
}
