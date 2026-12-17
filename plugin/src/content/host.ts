/**
 * Workbench host: mounts the UI into a Zotero tab when possible and falls back to a
 * standalone window otherwise. Both paths are recorded so the spike can report which
 * one actually ran — nothing here claims an untested capability.
 */

import { FakeBridge } from '../bridge/fakeBridge';
import { FileBridge } from '../bridge/fileBridge';
import type { WorkerBridge } from '../bridge/types';
import { ExplicitAttachmentReader } from '../reader/adapter';
import { FakeReaderApi, seedReadyAttachments } from '../reader/fakeReader';
import { WorkbenchController } from '../ui/controller';
import type { WriteHost } from './writer';
import { mountWorkbench } from '../ui/workbench';
import type { MountedWorkbench } from '../ui/workbench';
import type { ScenarioId } from '../fixtures';
import { ZoteroFs } from './zoteroFs';
import { ZoteroReaderAdapter } from './zoteroReaderApi';
import type { ZoteroGlobal, ZoteroWindow } from './zotero';

const XHTML_NS = 'http://www.w3.org/1999/xhtml';
export const TAB_TYPE = 'paperloop';

export interface HostOptions {
  zotero: ZoteroGlobal;
  rootURI: string;
  scenario?: ScenarioId;
  /** Real reader adapter is opt-in (M0 default is the fake one). */
  useRealReader?: boolean;
  /** When set, the workbench reads a real file Bridge root instead of the fake Worker. */
  fileBridgeRoot?: string | null;
  /** chrome URL of the standalone window document. */
  windowURL?: string;
  allowDemoControls?: boolean;
}

export interface HostHandle {
  mode: 'tab' | 'window';
  tabId: string | null;
  window: Window | null;
  /** null for the standalone window: it builds its own controller in its own scope. */
  controller: WorkbenchController | null;
  unmount(): void;
}

export interface OpenAttempt {
  mode: 'tab' | 'window';
  ok: boolean;
  error: string | null;
}

export function createController(options: HostOptions): WorkbenchController {
  const bridge: WorkerBridge = options.fileBridgeRoot
    ? new FileBridge(options.fileBridgeRoot, new ZoteroFs())
    : new FakeBridge({ scenario: options.scenario ?? 'ready' });

  const reader = options.useRealReader
    ? new ExplicitAttachmentReader(new ZoteroReaderAdapter(options.zotero))
    : new ExplicitAttachmentReader(seedReadyAttachments(new FakeReaderApi()));

  // The in-plugin write path is opt-in: it creates real library items, so it only
  // runs when `paperloop.autoWrite` is on for this profile.
  let autoWrite = false;
  try {
    autoWrite = options.zotero.Prefs.get('paperloop.autoWrite') === true;
  } catch {
    autoWrite = false;
  }
  const writer = {
    enabled: autoWrite,
    host: options.zotero as unknown as WriteHost,    onError: (error: unknown, request: { jobId: string }) => {
      try {
        options.zotero.logError(`PaperLoop 写入失败（${request.jobId}）：${String(error)}`);
      } catch {
        /* logging must never break the workbench */
      }
    },
  };

  return new WorkbenchController({ bridge, reader, writer });
}

function existingTabId(win: ZoteroWindow): string | null {
  const tabs = win.Zotero_Tabs;
  const list = tabs?._tabs;
  if (!Array.isArray(list)) return null;
  const found = list.find((tab) => tab.type === TAB_TYPE || tab.type.startsWith(`${TAB_TYPE}-`));
  return found?.id ?? null;
}

export function openWorkbenchTab(win: ZoteroWindow, options: HostOptions): HostHandle | null {
  const tabs = win.Zotero_Tabs;
  if (!tabs || typeof tabs.add !== 'function') return null;

  const existing = existingTabId(win);
  if (existing) {
    // Re-opening must never create a second tab.
    tabs.select(existing);
    const host = win.PaperLoopHost as HostHandle | undefined;
    if (host && host.mode === 'tab') return host;
  }

  const controller = createController(options);
  let mounted: MountedWorkbench | null = null;

  const handle: HostHandle = {
    mode: 'tab',
    tabId: null,
    window: null,
    controller,
    unmount() {
      mounted?.unmount();
      mounted = null;
      void controller.dispose();
      if (handle.tabId) {
        try {
          win.Zotero_Tabs?.close(handle.tabId);
        } catch {
          /* tab already closed */
        }
      }
      if (win.PaperLoopHost === handle) delete win.PaperLoopHost;
    },
  };

  const added = tabs.add({
    id: `paperloop-${options.zotero.Utilities?.randomString?.(8) ?? String(Date.now())}`,
    type: TAB_TYPE,
    // `data` must be an object: Zotero_Tabs._update() reads `tab.data.icon`, which the
    // tab bar renders as an item-type icon name (a plugin SVG URL is not accepted).
    data: { icon: 'preprint' },
    title: 'PaperLoop',
    select: true,
    onClose: () => {
      mounted?.unmount();
      mounted = null;
      void controller.dispose();
      if (win.PaperLoopHost === handle) delete win.PaperLoopHost;
    },
  });

  handle.tabId = added.id;
  const doc = win.document;
  const mountPoint = doc.createElementNS(XHTML_NS, 'div') as HTMLElement;
  mountPoint.setAttribute('class', 'paperloop-tab-root');
  mountPoint.setAttribute('style', 'height:100%;min-height:0;display:flex;flex-direction:column;');
  added.container.appendChild(mountPoint);

  mounted = mountWorkbench({
    doc,
    container: mountPoint,
    controller,
    allowScenarioSwitch: options.allowDemoControls !== false,
    allowFakeAdvance: options.allowDemoControls !== false,
    isActive: () => {
      const tabs = win.Zotero_Tabs as { selectedID?: unknown } | undefined;
      const selected = tabs?.selectedID;
      // Unknown API shape: treat the tab as visible rather than freezing the workbench.
      return typeof selected !== 'string' || selected === handle.tabId;
    },
  });
  win.PaperLoopHost = handle;
  return handle;
}

export function openWorkbenchWindow(win: ZoteroWindow, options: HostOptions): HostHandle | null {
  const url = options.windowURL ?? `${options.rootURI}content/workbench.xhtml`;
  const dialog = win.openDialog(
    url,
    'paperloop-workbench',
    'chrome,centerscreen,resizable,dialog=no,width=1180,height=780',
    {
      zotero: options.zotero,
      rootURI: options.rootURI,
      scenario: options.scenario ?? 'ready',
      useRealReader: options.useRealReader === true,
      fileBridgeRoot: options.fileBridgeRoot ?? null,
    },
  );
  if (!dialog) return null;

  const handle: HostHandle = {
    mode: 'window',
    tabId: null,
    window: dialog,
    controller: null,
    unmount() {
      try {
        dialog.close();
      } catch {
        /* already closed */
      }
      if (win.PaperLoopHost === handle) delete win.PaperLoopHost;
    },
  };
  win.PaperLoopHost = handle;
  return handle;
}

/** Try the tab first, then the standalone window; the attempts are returned verbatim. */
export function openWorkbench(
  win: ZoteroWindow,
  options: HostOptions,
): { handle: HostHandle | null; attempts: OpenAttempt[] } {
  const attempts: OpenAttempt[] = [];

  try {
    const tabHandle = openWorkbenchTab(win, options);
    if (tabHandle) {
      attempts.push({ mode: 'tab', ok: true, error: null });
      return { handle: tabHandle, attempts };
    }
    attempts.push({ mode: 'tab', ok: false, error: 'Zotero_Tabs.add 不可用' });
  } catch (error) {
    attempts.push({ mode: 'tab', ok: false, error: String(error) });
  }

  try {
    const windowHandle = openWorkbenchWindow(win, options);
    if (windowHandle) {
      attempts.push({ mode: 'window', ok: true, error: null });
      return { handle: windowHandle, attempts };
    }
    attempts.push({ mode: 'window', ok: false, error: 'openDialog 返回 null' });
  } catch (error) {
    attempts.push({ mode: 'window', ok: false, error: String(error) });
  }

  return { handle: null, attempts };
}
