/**
 * M0 spike probe (opt-in, pref-gated).
 *
 * It answers, against a **throwaway Zotero profile**, the questions M0 has to settle:
 *  - can a plugin create a real PaperLoop tab in Zotero 10.0.10?
 *  - does the standalone-window fallback work?
 *  - does the ReaderAdapter open two explicit attachmentIds into two different PDFs?
 *  - does enable/disable leave no tab / menu residue?
 *
 * It writes a JSON report to `paperloop.spike.reportPath`. It never runs unless
 * `paperloop.spike.enabled` is true, and it only writes library data when
 * `paperloop.spike.allowLibraryWrites` is also true (used with an isolated profile).
 */

import { ExplicitAttachmentReader } from '../reader/adapter';
import type { Artifact } from '../contracts/types';
import { ZoteroReaderAdapter } from '../content/zoteroReaderApi';
import type { HostHandle, OpenAttempt } from '../content/host';
import type { ZoteroGlobal, ZoteroItem, ZoteroWindow } from '../content/zotero';
import { ioUtils, pathUtils } from '../content/zotero';
import type { AddonManagerEnv, PreparedLifecycleAction } from './lifecycle';
import { executeLifecycleAction, parseLifecycleAction, prepareLifecycleAction } from './lifecycle';

export interface SpikeHooks {
  zotero: ZoteroGlobal;
  win: ZoteroWindow;
  reportPath: string;
  allowLibraryWrites: boolean;
  openTab: () => { handle: HostHandle | null; attempts: OpenAttempt[] };
  openWindow: () => { handle: HostHandle | null; attempts: OpenAttempt[] };
  diagnostics: () => Record<string, unknown>;
  /** `applications.zotero.id` of this plugin; needed by the disable/uninstall probe. */
  pluginId?: string;
  /** Raw value of `paperloop.spike.lifecycleAction` (parsed here, reported verbatim). */
  lifecycleActionPref?: unknown;
  /** Opt-in: open a second main window, record registration, close it again. */
  multiWindow?: boolean;
  /** The plugin's own `shutdown()`; used by `lifecycleAction=self_shutdown` only. */
  shutdownPlugin?: () => void;
  /** Public-API handles of the plugin scope (`ChromeUtils`, bare `AddonManager`). */
  addonManagerEnv?: AddonManagerEnv;
  openSecondMainWindow?: () => Promise<{ ok: boolean; error: string | null; window: ZoteroWindow | null }>;
}

interface DomFacts {
  found: boolean;
  panels: number;
  candidateCards: number;
  jobCards: number;
  rootOverflowX: number;
  longestTitleOverflow: number;
  backgroundColor: string | null;
  color: string | null;
  darkTheme: boolean;
  titleSample: string | null;
}

const delay = (ms: number): Promise<void> => new Promise((resolve) => setTimeout(resolve, ms));

function domFacts(doc: Document): DomFacts {
  const root = doc.querySelector('.pl-root') as HTMLElement | null;
  if (!root) {
    return {
      found: false,
      panels: 0,
      candidateCards: 0,
      jobCards: 0,
      rootOverflowX: -1,
      longestTitleOverflow: -1,
      backgroundColor: null,
      color: null,
      darkTheme: false,
      titleSample: null,
    };
  }
  const view = doc.defaultView;
  const computed = view ? view.getComputedStyle(root) : null;
  const titles = Array.from(doc.querySelectorAll('.pl-title-text')) as HTMLElement[];
  const longestTitleOverflow = titles.reduce(
    (max, node) => Math.max(max, node.scrollWidth - node.clientWidth),
    0,
  );
  const firstTitle = titles[0]?.textContent ?? null;
  return {
    found: true,
    panels: doc.querySelectorAll('.pl-panel').length,
    candidateCards: doc.querySelectorAll('.pl-card-button').length,
    jobCards: doc.querySelectorAll('[data-job-id]').length,
    rootOverflowX: root.scrollWidth - root.clientWidth,
    longestTitleOverflow,
    backgroundColor: computed?.backgroundColor ?? null,
    color: computed?.color ?? null,
    darkTheme: root.getAttribute('data-pl-theme') === 'dark',
    titleSample: firstTitle,
  };
}

function buildMinimalPdf(label: string): string {
  const content = `BT /F1 14 Tf 20 120 Td (${label}) Tj ET`;
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 200] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>',
    `<< /Length ${content.length} >>\nstream\n${content}\nendstream`,
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
  ];

  let body = '%PDF-1.4\n';
  const offsets: number[] = [];
  objects.forEach((object, index) => {
    offsets.push(body.length);
    body += `${index + 1} 0 obj\n${object}\nendobj\n`;
  });

  const xrefOffset = body.length;
  body += `xref\n0 ${objects.length + 1}\n`;
  body += '0000000000 65535 f \n';
  for (const offset of offsets) {
    body += `${offset.toString().padStart(10, '0')} 00000 n \n`;
  }
  body += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xrefOffset}\n%%EOF\n`;
  return body;
}

function countLifecycleEvents(diagnostics: Record<string, unknown>, prefix: string): number {
  const lifecycle = diagnostics.lifecycle;
  if (!Array.isArray(lifecycle)) return -1;
  return lifecycle.filter((event) => String(event).startsWith(prefix)).length;
}

function mainWindowCount(zotero: ZoteroGlobal): number {
  try {
    const windows = zotero.getMainWindows?.();
    return Array.isArray(windows) ? windows.length : -1;
  } catch {
    return -1;
  }
}

/**
 * Facts that decide "is there residue?".
 *
 * `menuNodesInDom` is **not** conclusive on its own: `Zotero.MenuManager` builds the
 * menuitem lazily on `popupshowing`, so a DOM count of 0 can mean "never rendered" as
 * well as "removed". The conclusive evidence is the plugin's own `diagnostics()`
 * (`menuRegistration === null`) plus the `MenuManager.unregisterMenu()` return value.
 */
function residueFacts(
  hooks: SpikeHooks,
  handles: { tab: HostHandle | null; window: HostHandle | null },
): Record<string, unknown> {
  const { win } = hooks;
  const doc = win.document as Document | undefined;
  let menuNodesInDom = -1;
  try {
    menuNodesInDom = doc
      ? doc.querySelectorAll('[data-l10n-id="paperloop-menu-open"], #paperloop-menu-open').length
      : -1;
  } catch {
    menuNodesInDom = -1;
  }

  let mainWindowAlive = false;
  try {
    mainWindowAlive = win.closed !== true && typeof doc?.querySelectorAll === 'function';
  } catch {
    mainWindowAlive = false;
  }

  let tabs: Array<{ type: string }> = [];
  try {
    tabs = win.Zotero_Tabs?._tabs ?? [];
  } catch {
    tabs = [];
  }

  let menuUnregisterResult: boolean | string | null = null;
  try {
    const manager = hooks.zotero.MenuManager;
    const registration = (hooks.diagnostics().menuRegistration as { id?: string } | null) ?? null;
    if (manager && typeof manager.unregisterMenu === 'function') {
      // Idempotent read-back: `false` means the menu is no longer registered.
      menuUnregisterResult = manager.unregisterMenu(registration?.id ?? 'paperloop-menu-tools');
    }
  } catch (error) {
    menuUnregisterResult = String(error);
  }

  return {
    mainWindowAlive,
    mainWindowClosed: win.closed === true,
    paperloopTabs: tabs.filter((tab) => String(tab.type).startsWith('paperloop')).length,
    totalTabs: tabs.length,
    menuNodesInDom,
    menuDomCheckConclusive: false,
    menuUnregisterResult,
    hostOnWindow: (win.PaperLoopHost as { mode?: string } | undefined)?.mode ?? null,
    windowHostClosed: handles.window
      ? (handles.window.window ? handles.window.window.closed === true : true)
      : null,
  };
}

async function runMultiWindowSpike(hooks: SpikeHooks): Promise<Record<string, unknown>> {
  const { zotero, win } = hooks;
  const supported =
    typeof zotero.openMainWindow === 'function' && typeof zotero.getMainWindows === 'function';

  if (!supported) {
    return {
      supported: false,
      attempted: false,
      verified: false,
      reason:
        'Zotero 10 没有可安全调用的第二主窗口 API（Zotero.openMainWindow / Zotero.getMainWindows 缺失）；' +
        '多窗口未验证，不猜。',
    };
  }
  if (hooks.multiWindow !== true) {
    return {
      supported: true,
      attempted: false,
      verified: false,
      reason: 'paperloop.spike.multiWindow 不为 true；多窗口未验证。',
    };
  }
  if (typeof hooks.openSecondMainWindow !== 'function') {
    return { supported: true, attempted: false, verified: false, reason: '宿主未提供 openSecondMainWindow。' };
  }

  const before = {
    windows: mainWindowCount(zotero),
    diagnostics: hooks.diagnostics(),
  };

  let opened: { ok: boolean; error: string | null; window: ZoteroWindow | null } = {
    ok: false,
    error: null,
    window: null,
  };
  try {
    opened = await hooks.openSecondMainWindow();
  } catch (error) {
    opened = { ok: false, error: String(error), window: null };
  }

  if (!opened.ok || !opened.window) {
    return {
      supported: true,
      attempted: true,
      verified: false,
      openedOk: false,
      error: opened.error,
      before,
      reason: '第二个主窗口没有打开，多窗口注册是否重复未验证。',
    };
  }

  // Give Zotero.Plugins time to fire onMainWindowLoad for the new window.
  await delay(3000);
  const afterOpen = { windows: mainWindowCount(zotero), diagnostics: hooks.diagnostics() };

  let closeError: string | null = null;
  let closed = false;
  try {
    if (opened.window !== win && opened.window.closed !== true && typeof opened.window.close === 'function') {
      opened.window.close();
      closed = true;
    }
  } catch (error) {
    closeError = String(error);
  }
  await delay(1500);
  const afterClose = { windows: mainWindowCount(zotero), diagnostics: hooks.diagnostics() };

  const registersBefore = countLifecycleEvents(before.diagnostics, 'register main window');
  const registersAfterOpen = countLifecycleEvents(afterOpen.diagnostics, 'register main window');
  const registersAfterClose = countLifecycleEvents(afterClose.diagnostics, 'register main window');

  return {
    supported: true,
    attempted: true,
    verified: true,
    openedOk: true,
    closed,
    closeError,
    windowsBefore: before.windows,
    windowsAfterOpen: afterOpen.windows,
    windowsAfterClose: afterClose.windows,
    mainWindowLoadsBefore: before.diagnostics.mainWindowLoads ?? null,
    mainWindowLoadsAfterOpen: afterOpen.diagnostics.mainWindowLoads ?? null,
    mainWindowLoadsAfterClose: afterClose.diagnostics.mainWindowLoads ?? null,
    registeredWindowsBefore: before.diagnostics.registeredWindows ?? null,
    registeredWindowsAfterOpen: afterOpen.diagnostics.registeredWindows ?? null,
    registeredWindowsAfterClose: afterClose.diagnostics.registeredWindows ?? null,
    registerMainWindowCountBefore: registersBefore,
    registerMainWindowCountAfterOpen: registersAfterOpen,
    registerMainWindowCountAfterClose: registersAfterClose,
    /** The second window must add exactly one registration; more than one is a duplicate. */
    duplicateRegistration:
      registersBefore >= 0 && registersAfterOpen >= 0 ? registersAfterOpen - registersBefore > 1 : null,
    menuRegistrationBefore: before.diagnostics.menuRegistration ?? null,
    menuRegistrationAfterOpen: afterOpen.diagnostics.menuRegistration ?? null,
    skippedRegistrationEvents: countLifecycleEvents(
      afterOpen.diagnostics,
      'main window already registered, skipping',
    ),
    note:
      '第二个主窗口只做了「打开 → 读取注册事实 → 关闭」，没有写入任何文库数据；' +
      '关闭后 registeredWindows 必须回到打开前的值。',
  };
}

export async function runSpike(hooks: SpikeHooks): Promise<void> {
  const { zotero, win, reportPath } = hooks;
  const errors: string[] = [];
  const notes: string[] = [];
  const startedAt = new Date().toISOString();

  const report: Record<string, unknown> = {
    startedAt,
    zoteroVersion: zotero.version,
    reportPath,
    allowLibraryWrites: hooks.allowLibraryWrites,
  };

  try {
    await ioUtils().writeUTF8(`${reportPath}.started`, startedAt);
  } catch (error) {
    errors.push(`无法写入 started 标记：${String(error)}`);
  }

  // ---- API surface ---------------------------------------------------------
  try {
    const tabs = win.Zotero_Tabs;
    report.api = {
      zoteroTabs: typeof tabs,
      zoteroTabsAdd: typeof tabs?.add,
      menuManager: typeof zotero.MenuManager?.registerMenu,
      itemPaneManager: typeof (zotero as unknown as Record<string, unknown>).ItemPaneManager,
      readerOpen: typeof zotero.Reader?.open,
      attachmentsGetBestAttachment: typeof zotero.Attachments?.getBestAttachment,
      ioUtils: typeof ioUtils,
      hasUiReadyPromise: Boolean(zotero.uiReadyPromise),
    };
  } catch (error) {
    errors.push(`API 探测失败：${String(error)}`);
  }

  // ---- tab spike -----------------------------------------------------------
  let tabHandle: HostHandle | null = null;
  try {
    const opened = hooks.openTab();
    report.tab = { attempts: opened.attempts, mode: opened.handle?.mode ?? null, tabId: opened.handle?.tabId ?? null };
    tabHandle = opened.handle;
    await delay(1500);
    report.tabDom = domFacts(win.document);
    const tabsAfter = win.Zotero_Tabs?._tabs ?? [];
    report.tabBar = {
      totalTabs: tabsAfter.length,
      paperloopTabs: tabsAfter.filter((tab) => tab.type.startsWith('paperloop')).length,
      tabBarNodes: win.document.querySelectorAll('#tab-bar-container .tab').length,
    };
  } catch (error) {
    errors.push(`tab spike 失败：${String(error)}`);
  }

  // ---- standalone window fallback -----------------------------------------
  let windowHandle: HostHandle | null = null;
  try {
    const opened = hooks.openWindow();
    windowHandle = opened.handle;
    report.window = {
      attempts: opened.attempts,
      mode: opened.handle?.mode ?? null,
      windowOpened: Boolean(opened.handle?.window && !opened.handle.window.closed),
    };
    if (opened.handle?.window) {
      const dialog = opened.handle.window;
      await delay(2500);
      try {
        report.windowFacts = {
          closed: dialog.closed === true,
          innerWidth: (dialog as Window & { innerWidth?: number }).innerWidth ?? null,
          dom: domFacts(dialog.document),
        };
      } catch (error) {
        // A chrome dialog can unload while the probe is sampling it; that is a
        // closed window, not a probe failure.
        report.windowFacts = {
          closed: dialog.closed === true,
          unavailable: true,
          error: String(error),
        };
      }
    }
  } catch (error) {
    errors.push(`独立窗口 fallback 失败：${String(error)}`);
  }

  // ---- ReaderAdapter on synthetic attachments ------------------------------
  if (hooks.allowLibraryWrites) {
    try {
      report.reader = await runReaderSpike(hooks);
    } catch (error) {
      errors.push(`ReaderAdapter spike 失败：${String(error)}`);
    }
  } else {
    notes.push('未允许写库（paperloop.spike.allowLibraryWrites=false），跳过 ReaderAdapter 实测。');
  }

  // ---- second main window (opt-in) ----------------------------------------
  try {
    report.multiWindow = await runMultiWindowSpike(hooks);
  } catch (error) {
    errors.push(`多窗口 spike 失败：${String(error)}`);
    report.multiWindow = { attempted: false, verified: false, error: String(error) };
  }

  // ---- lifecycle action planning (read-only) -------------------------------
  const parsedAction = parseLifecycleAction(hooks.lifecycleActionPref);
  const pluginId = hooks.pluginId ?? 'paperloop@local';
  const lifecycle: Record<string, unknown> = {
    action: parsedAction.action,
    rawPref: parsedAction.raw,
    prefValid: parsedAction.valid,
    prefReason: parsedAction.reason,
    pluginId,
  };
  if (!parsedAction.valid) {
    notes.push(String(parsedAction.reason));
  }
  report.lifecycle = lifecycle;

  const lifecycleDeps = {
    pluginId,
    action: parsedAction.action,
    addonManagerEnv: hooks.addonManagerEnv ?? {},
    shutdownPlugin: hooks.shutdownPlugin,
    diagnostics: hooks.diagnostics,
    inspectResidue: () => residueFacts(hooks, { tab: tabHandle, window: windowHandle }),
  };

  let prepared: PreparedLifecycleAction | null = null;
  try {
    prepared = await prepareLifecycleAction(lifecycleDeps);
    lifecycle.plan = {
      status: prepared.status,
      willExecute: prepared.willExecute,
      reason: prepared.reason,
      method: prepared.method,
      addonManager: prepared.addonManager,
      addon: prepared.addon,
    };
  } catch (error) {
    errors.push(`生命周期计划失败：${String(error)}`);
    lifecycle.plan = { status: 'unsupported', willExecute: false, reason: String(error) };
  }

  const willShutdown = prepared?.willExecute === true;

  // ---- cleanup -------------------------------------------------------------
  if (willShutdown) {
    // The hosts stay mounted on purpose: the shutdown that follows (our own, or the one
    // Zotero triggers for disable/uninstall) is what has to prove it removes them.
    try {
      report.diagnosticsBeforeCleanup = hooks.diagnostics();
      report.cleanup = {
        skipped: true,
        reason: 'lifecycleAction 将由 shutdown 负责清理；此处不手动卸载，否则无法证明 shutdown 的清理能力。',
        residueBeforeShutdown: residueFacts(hooks, { tab: tabHandle, window: windowHandle }),
      };
    } catch (error) {
      errors.push(`清理前快照失败：${String(error)}`);
    }
  } else {
    try {
      report.diagnosticsBeforeCleanup = hooks.diagnostics();
      tabHandle?.unmount();
      windowHandle?.unmount();
      await delay(800);
      const tabsAfter = win.Zotero_Tabs?._tabs ?? [];
      report.cleanup = {
        paperloopTabsAfter: tabsAfter.filter((tab) => tab.type.startsWith('paperloop')).length,
        totalTabs: tabsAfter.length,
        windowClosed: windowHandle?.window ? windowHandle.window.closed === true : null,
        diagnosticsAfterCleanup: hooks.diagnostics(),
        residue: residueFacts(hooks, { tab: tabHandle, window: windowHandle }),
      };
    } catch (error) {
      errors.push(`清理检查失败：${String(error)}`);
    }
  }

  // ---- lifecycle action ----------------------------------------------------
  if (parsedAction.action !== 'none') {
    if (prepared?.willExecute) {
      lifecycle.preAction = {
        at: new Date().toISOString(),
        diagnostics: hooks.diagnostics(),
        residue: residueFacts(hooks, { tab: tabHandle, window: windowHandle }),
        preReportPath: `${reportPath}.pre`,
      };
      // Keep the pre-action copy self-contained: it must carry the errors/notes collected
      // so far, because it may be the only file that survives an uninstall.
      report.errors = errors;
      report.notes = notes;
      // The report MUST be on disk before anything can remove the plugin.
      const preWritten = await writeReport(hooks, report, `${reportPath}.pre`);
      const mainWritten = await writeReport(hooks, report, reportPath);
      lifecycle.reportFlushedBeforeAction = { pre: preWritten, main: mainWritten };
      if (!preWritten && !mainWritten) {
        errors.push('动作前报告写入失败，已放弃执行生命周期动作（不拿报告冒险）。');
        lifecycle.execution = { status: 'skipped', reason: '动作前报告无法落盘' };
      } else {
        try {
          lifecycle.execution = await executeLifecycleAction(lifecycleDeps, prepared);
        } catch (error) {
          errors.push(`生命周期动作失败：${String(error)}`);
          lifecycle.execution = { status: 'failed', error: String(error) };
        }
      }
      // Best effort: whatever is still mounted after the action is removed here, so a
      // failed action never leaves the isolated profile with a stray tab or window.
      try {
        tabHandle?.unmount();
        windowHandle?.unmount();
      } catch (error) {
        errors.push(`动作后兜底卸载失败：${String(error)}`);
      }
    } else {
      lifecycle.execution = {
        status: prepared?.status ?? 'unsupported',
        method: prepared?.method ?? null,
        reason: prepared?.reason ?? '未计划',
        calledAt: new Date().toISOString(),
        note: '未执行任何移除动作：公共 API 不可用或未计划成功（unsupported，不 monkey-patch、不绕过）。',
      };
      notes.push(`lifecycleAction=${parsedAction.action} 未执行：${String(prepared?.reason ?? 'unknown')}`);
    }
  }

  report.errors = errors;
  report.notes = notes;
  report.finishedAt = new Date().toISOString();

  const written = await writeReport(hooks, report, reportPath);
  if (!written) {
    try {
      zotero.logError(`PaperLoop spike 无法写入报告 ${reportPath}`);
    } catch {
      /* nothing left to log with */
    }
  }
}

/** Write the JSON report; never throws — a failed write is reported, not propagated. */
async function writeReport(hooks: SpikeHooks, report: unknown, target: string): Promise<boolean> {
  try {
    await ioUtils().writeUTF8(target, `${JSON.stringify(report, null, 2)}\n`);
    return true;
  } catch (error) {
    try {
      hooks.zotero.logError(`PaperLoop spike 无法写入报告 ${target}: ${String(error)}`);
    } catch {
      /* nothing left to log with */
    }
    return false;
  }
}

async function runReaderSpike(hooks: SpikeHooks): Promise<Record<string, unknown>> {
  const { zotero, win, reportPath } = hooks;
  const io = ioUtils();
  const paths = pathUtils();

  const ItemCtor = zotero.Item;
  if (!ItemCtor) throw new Error('Zotero.Item 不可用');

  const parent = new ItemCtor('preprint');
  parent.setField('title', 'PaperLoop spike synthetic item (temp profile)');
  await parent.saveTx();
  const parentId = parent.id;

  const dir = reportPath.replace(/[\\/][^\\/]*$/, '');
  const originalPath = paths.join(dir, 'paperloop-spike-original.pdf');
  const bilingualPath = paths.join(dir, 'paperloop-spike-bilingual.pdf');
  await io.writeUTF8(originalPath, buildMinimalPdf('PaperLoop spike original'));
  await io.writeUTF8(bilingualPath, buildMinimalPdf('PaperLoop spike bilingual'));

  const attachments = zotero.Attachments;
  if (!attachments) throw new Error('Zotero.Attachments 不可用');
  const original = await attachments.importFromFile({ file: originalPath, parentItemID: parentId });
  const bilingual = await attachments.importFromFile({ file: bilingualPath, parentItemID: parentId });

  const adapter = new ExplicitAttachmentReader(new ZoteroReaderAdapter(zotero));
  const resultOriginal = await adapter.open('original_pdf', {
    attachmentId: original.id,
    attachmentKey: original.key,
  });
  const resultBilingual = await adapter.open('bilingual_pdf', {
    attachmentId: bilingual.id,
    attachmentKey: bilingual.key,
  });
  await delay(1500);

  const readerTabs = (win.Zotero_Tabs?._tabs ?? []).filter((tab) => tab.type.startsWith('reader'));
  const readerItemIds = readerTabs.map((tab) => (tab.data as { itemID?: number } | undefined)?.itemID ?? null);

  const wrongRoleArtifact = {
    artifactId: 'spike-artifact',
    jobId: 'spike-job',
    role: 'original_pdf',
    status: 'ready',
    pathRef: null,
    sha256: null,
    bytes: null,
    attachmentId: original.id,
    attachmentKey: original.key,
  } as unknown as Artifact;

  return {
    parentItemId: parentId,
    original: { id: original.id, key: original.key, isPDF: original.isPDFAttachment() },
    bilingual: { id: bilingual.id, key: bilingual.key, isPDF: bilingual.isPDFAttachment() },
    openOriginal: resultOriginal,
    openBilingual: resultBilingual,
    readerTabItemIds: readerItemIds,
    distinctAttachments: original.id !== bilingual.id,
    bothOpened: resultOriginal.ok && resultBilingual.ok,
    negative: {
      parentItemId: await adapter.open('original_pdf', { attachmentId: parentId, attachmentKey: null }),
      missingId: await adapter.open('original_pdf', { attachmentId: 99999999, attachmentKey: null }),
      nullId: await adapter.open('original_pdf', { attachmentId: null, attachmentKey: null }),
      roleMismatch: await adapter.openArtifact(wrongRoleArtifact, 'bilingual_pdf'),
    },
    adapterHasBestAttachmentMethod: false,
    zoteroExposesBestAttachment: typeof attachments.getBestAttachment === 'function',
  };
}

export type { ZoteroItem };
