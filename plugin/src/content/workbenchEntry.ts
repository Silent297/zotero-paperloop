/**
 * Entry for the standalone window fallback (`content/workbench.xhtml`) and for the
 * plain-browser demo page. It mounts the same workbench as the Zotero tab does.
 *
 * In a chrome window the opener passes `{ zotero, rootURI, scenario, ... }` through
 * `window.arguments[0]`; in a browser page there are no arguments and everything is fake.
 */

import { FakeBridge } from '../bridge/fakeBridge';
import { FileBridge } from '../bridge/fileBridge';
import type { WorkerBridge } from '../bridge/types';
import { ExplicitAttachmentReader } from '../reader/adapter';
import { FakeReaderApi, seedReadyAttachments } from '../reader/fakeReader';
import { WorkbenchController } from '../ui/controller';
import { mountWorkbench } from '../ui/workbench';
import type { MountedWorkbench } from '../ui/workbench';
import type { ScenarioId } from '../fixtures';
import { ZoteroFs } from './zoteroFs';
import { ZoteroReaderAdapter } from './zoteroReaderApi';
import type { ZoteroGlobal } from './zotero';

interface EntryArguments {
  zotero?: ZoteroGlobal;
  rootURI?: string;
  scenario?: ScenarioId;
  useRealReader?: boolean;
  fileBridgeRoot?: string | null;
}

export function startStandaloneWorkbench(win: Window): {
  controller: WorkbenchController;
  mounted: MountedWorkbench;
} | null {
  const args = ((win as unknown as { arguments?: unknown[] }).arguments?.[0] ?? {}) as EntryArguments;
  const doc = win.document;
  const container = doc.getElementById('paperloop-root') ?? doc.body;
  if (!container) return null;

  const bridge: WorkerBridge = args.fileBridgeRoot
    ? new FileBridge(args.fileBridgeRoot, new ZoteroFs())
    : new FakeBridge({ scenario: args.scenario ?? 'ready' });

  const reader = args.useRealReader && args.zotero
    ? new ExplicitAttachmentReader(new ZoteroReaderAdapter(args.zotero))
    : new ExplicitAttachmentReader(seedReadyAttachments(new FakeReaderApi()));

  const controller = new WorkbenchController({ bridge, reader });
  const mounted = mountWorkbench({
    doc,
    container,
    controller,
    allowScenarioSwitch: true,
    allowFakeAdvance: true,
  });
  void controller.start();
  (win as unknown as Record<string, unknown>).PaperLoopWorkbench = { controller, mounted };
  return { controller, mounted };
}

function boot(): void {
  const win = window;
  const holder = win as unknown as Record<string, unknown>;
  if (holder.PaperLoopWorkbench) return; // never mount twice
  if (!win.document.getElementById('paperloop-root')) return;
  startStandaloneWorkbench(win);
}

if (typeof document !== 'undefined') {
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot, { once: true });
  } else {
    boot();
  }
}
