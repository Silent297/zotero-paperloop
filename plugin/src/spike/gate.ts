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
}

const ROLES = ['original_pdf', 'bilingual_pdf'] as const;

export async function runGate(options: GateOptions): Promise<Record<string, unknown>> {
  const report: Record<string, unknown> = {
    startedAt: new Date().toISOString(),
    bridgeRoot: options.bridgeRoot,
    expectedJobId: options.jobId,
    roles: [...ROLES],
  };
  const controller = new WorkbenchController({
    bridge: new FileBridge(options.bridgeRoot, new ZoteroFs()),
    reader: new ExplicitAttachmentReader(new ZoteroReaderAdapter(options.zotero)),
  });
  try {
    await controller.start();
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
      await controller.openPdf(options.jobId, role);
      const opened = controller.state.openedKeys.slice(before);
      const notice = controller.state.notice;
      reads[role] = {
        openedKeys: opened,
        notice: notice ? { kind: notice.kind, text: notice.text } : null,
      };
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
