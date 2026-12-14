/**
 * Plugin entry (bundled to `content/paperloop.js`, loaded by `bootstrap.js`).
 *
 * Lifecycle: startup → (register an already-open main window once) →
 * onMainWindowLoad(win) → onMainWindowUnload(win) → shutdown.
 * Everything registered here is unregistered again: menu item, FTL, tab/window host.
 */

import { t } from '../i18n/zh-CN';
import type { ScenarioId } from '../fixtures';
import { runSpike } from '../spike/probe';
import { runGate } from '../spike/gate';
import { parseLifecycleAction } from '../spike/lifecycle';
import { openWorkbench, openWorkbenchTab, openWorkbenchWindow } from './host';
import type { HostHandle, HostOptions, OpenAttempt } from './host';
import { ioUtils, scopeAddonManager, scopeChromeUtils, zotero } from './zotero';
import type { ZoteroWindow } from './zotero';
import { FileBridge } from '../bridge/fileBridge';
import { ExplicitAttachmentReader } from '../reader/adapter';
import { FakeReaderApi, seedReadyAttachments } from '../reader/fakeReader';
import { WorkbenchController } from '../ui/controller';
import { ZoteroFs } from './zoteroFs';
import { appendLine, plog, setLogPath } from './plog';

export interface PluginContext {
  id: string;
  version: string;
  rootURI: string;
}

const MENU_ID = 'paperloop-menu-tools';
const FTL_URL = 'paperloop.ftl';
const WINDOW_URL = 'chrome://paperloop/content/workbench.xhtml';

let context: PluginContext | null = null;
let menuRegistration: { id: string; via: 'MenuManager' } | null = null;
let fallbackMenu: { win: ZoteroWindow; node: Element } | null = null;
let mainWindowLoads = 0;
let spikeStarted = false;
let gateStarted = false;
const hosts = new Map<ZoteroWindow, HostHandle>();
/** Standalone workbench windows are not keyed by a Zotero main window; track them separately. */
const windowHosts = new Set<HostHandle>();
/** Windows already registered, so a late `onMainWindowLoad` can never register twice. */
const registeredWindows = new Set<ZoteroWindow>();
/** Ordered lifecycle log (startup → registration → onMainWindowLoad …), exposed by diagnostics(). */
const lifecycle: string[] = [];

export type RegisterSource = 'startup' | 'onMainWindowLoad';

function pref(name: string): unknown {
  try {
    return zotero().Prefs.get(`paperloop.${name}`);
  } catch {
    return undefined;
  }
}

/** Record the lifecycle order; logging must never break the lifecycle itself. */
function note(event: string): void {
  lifecycle.push(event);
  try {
    zotero().debug(`PaperLoop lifecycle #${lifecycle.length}: ${event}`);
  } catch {
    /* ignore */
  }
}

function hostOptions(): HostOptions {
  if (!context) throw new Error('PaperLoop 未启动');
  const scenario = pref('scenario');
  const bridgeRoot = pref('bridge.root');
  return {
    zotero: zotero(),
    rootURI: context.rootURI,
    scenario: (typeof scenario === 'string' ? scenario : 'ready') as ScenarioId,
    useRealReader: pref('reader.real') === true,
    fileBridgeRoot: typeof bridgeRoot === 'string' && bridgeRoot.length > 0 ? bridgeRoot : null,
    windowURL: WINDOW_URL,
  };
}

function injectFtl(win: ZoteroWindow): void {
  try {
    win.MozXULElement?.insertFTLIfNeeded(FTL_URL);
  } catch (error) {
    zotero().logError(`PaperLoop: FTL 注入失败 ${String(error)}`);
  }
}

/** Menu is registered once per plugin, not once per window. */
function ensureMenu(win: ZoteroWindow): void {
  if (menuRegistration || fallbackMenu) return;
  const z = zotero();
  const manager = z.MenuManager;

  if (manager && typeof manager.registerMenu === 'function') {
    try {
      const id = manager.registerMenu({
        menuID: MENU_ID,
        pluginID: context?.id ?? 'paperloop@local',
        target: 'main/menubar/tools',
        menus: [
          {
            menuType: 'menuitem',
            l10nID: 'paperloop-menu-open',
            onCommand: () => {
              openFromMenu();
            },
          },
        ],
      });
      if (id) {
        menuRegistration = { id, via: 'MenuManager' };
        return;
      }
    } catch (error) {
      z.logError(`PaperLoop: MenuManager 注册失败，改用 XUL 回退 ${String(error)}`);
    }
  }

  const doc = win.document as Document & { createXULElement?: (tag: string) => Element };
  const popup = doc.getElementById('menu_ToolsPopup');
  if (!popup || typeof doc.createXULElement !== 'function') return;
  const item = doc.createXULElement('menuitem');
  item.setAttribute('id', 'paperloop-menu-open');
  item.setAttribute('label', t('app.title'));
  item.addEventListener('command', () => {
    openFromMenu();
  });
  popup.appendChild(item);
  fallbackMenu = { win, node: item };
}

function unregisterMenu(): void {
  const z = zotero();
  if (menuRegistration) {
    try {
      z.MenuManager?.unregisterMenu(menuRegistration.id);
    } catch (error) {
      z.logError(`PaperLoop: 菜单注销失败 ${String(error)}`);
    }
    menuRegistration = null;
  }
  if (fallbackMenu) {
    fallbackMenu.node.remove();
    fallbackMenu = null;
  }
}

/** Open (or focus) the workbench in the current main window. */
export function openFromMenu(): OpenAttempt[] {
  const win = zotero().getMainWindow();
  if (!win) return [{ mode: 'tab', ok: false, error: '没有主窗口' }];

  const existing = hosts.get(win);
  if (existing) {
    if (existing.tabId) {
      try {
        win.Zotero_Tabs?.select(existing.tabId);
      } catch {
        /* tab already gone */
      }
    }
    return [{ mode: existing.mode, ok: true, error: null }];
  }

  const { handle, attempts } = openWorkbench(win, hostOptions());
  if (handle) hosts.set(win, handle);
  return attempts;
}

export function diagnostics(): Record<string, unknown> {
  return {
    menuRegistration,
    fallbackMenu: fallbackMenu ? { id: fallbackMenu.node.getAttribute('id') } : null,
    mainWindowLoads,
    registeredWindows: registeredWindows.size,
    spikeStarted,
    lifecycle: [...lifecycle],
    hosts: [...hosts.values()].map((host) => ({ mode: host.mode, tabId: host.tabId })),
    standaloneWindows: windowHosts.size,
    context: context ? { id: context.id, version: context.version } : null,
  };
}

/**
 * Register everything a main window needs (FTL, menu, spike) **exactly once**.
 *
 * The window is marked before the work runs: a failure is logged and the window stays
 * marked, because retrying from `onMainWindowLoad` would risk a duplicate menu item or
 * a second host.
 */
let autoWriter: WorkbenchController | null = null;
let autoWriterTimer: ReturnType<typeof setInterval> | null = null;

/**
 * Headless writer: with `paperloop.autoWrite` on, a Worker Job that already has its
 * artifacts is written from inside Zotero at startup - no tab, no local-API key and
 * therefore no authorization dialog. Refreshes on a timer so a long-running Zotero
 * picks up write requests the Worker publishes later.
 */
function maybeStartAutoWriter(): void {
  plog(`auto-writer: pref=${String(pref('autoWrite'))} already=${autoWriter ? 'yes' : 'no'}`);
  if (autoWriter) return;
  if (pref('autoWrite') !== true) return;
  const bridgeRoot = pref('bridge.root');
  if (typeof bridgeRoot !== 'string' || !bridgeRoot) {
    plog('auto-writer: no bridge.root, giving up');
    return;
  }
  try {
    const bridge = new FileBridge(bridgeRoot, new ZoteroFs());
    const reader = new ExplicitAttachmentReader(seedReadyAttachments(new FakeReaderApi()));
    const controller = new WorkbenchController({
      bridge,
      reader,
      producer: 'paperloop-plugin/auto-write',
      log: (message: string) => plog(`auto-writer: ${message}`),
      writer: {
        enabled: true,
        host: zotero() as never,
        onError: (error: unknown, request: { jobId: string }) => {
          try {
            zotero().logError(`PaperLoop 自动写入失败（${request.jobId}）：${String(error)}`);
          } catch {
            /* logging must never break the writer */
          }
        },
      },
    });
    autoWriter = controller;
    void controller
      .start()
      .then(() => {
        note('auto-writer started');
        plog('auto-writer: started');
        autoWriterTimer = setInterval(() => {
          void controller.refresh();
        }, 15000);
      })
      .catch((error) => {
        plog(`auto-writer: start failed: ${String(error)}`);
        note(`auto-writer failed to start: ${String(error)}`);
      });
  } catch (error) {
    plog(`auto-writer: unavailable: ${String(error)}`);
    note(`auto-writer unavailable: ${String(error)}`);
  }
}

function registerMainWindow(win: ZoteroWindow, source: RegisterSource): void {
  if (registeredWindows.has(win)) {
    note(`main window already registered, skipping (source=${source})`);
    return;
  }
  registeredWindows.add(win);
  note(`register main window (source=${source})`);
  plog(`registerMainWindow source=${source}`);
  try {
    injectFtl(win);
    ensureMenu(win);
    maybeRunSpike(win);
    maybeRunGate();
    maybeStartAutoWriter();
  } catch (error) {
    note(`main window registration failed (source=${source}): ${String(error)}`);
    try {
      zotero().logError(`PaperLoop: 主窗口注册失败 ${String(error)}`);
    } catch {
      /* ignore */
    }
  }
}

export async function startup(ctx: PluginContext): Promise<void> {
  context = ctx;
  note('startup begin');
  let logTarget: string | null = null;
  let rootSeen: unknown = null;
  try {
    rootSeen = pref('bridge.root');
    if (typeof rootSeen === 'string' && rootSeen) {
      logTarget = `${rootSeen}/plugin.log`;
      setLogPath(logTarget);
    }
  } catch (error) {
    rootSeen = `error:${String(error)}`;
  }
  try {
    const dir = zotero().DataDirectory?.dir;
    if (dir) {
      // Boot marker with no pref dependency: proves the bundle executed, and records
      // what the plugin believes its log target is.
      await appendLine(`${dir}\\paperloop-boot.txt`,
                       `${new Date().toISOString()} startup ${ctx.version}`
                       + ` bridgeRoot=${JSON.stringify(rootSeen)} log=${String(logTarget)}\n`);
    }
  } catch {
    /* the marker is diagnostic only */
  }
  plog(`startup version=${ctx.version}`);
  const z = zotero();
  if (z.initializationPromise) await z.initializationPromise;
  if (z.unlockPromise) await z.unlockPromise;
  z.debug(`PaperLoop ${ctx.version} startup (rootURI=${ctx.rootURI})`);
  note('startup complete');

  // `Zotero.Plugins` adds its window listener only after calling startup(), so a main
  // window that already exists never produces `onMainWindowLoad`. Register it here, once;
  // the standard callback stays idempotent through `registerMainWindow()`.
  let win: ZoteroWindow | null = null;
  try {
    win = z.getMainWindow();
  } catch (error) {
    note(`getMainWindow threw: ${String(error)}`);
  }
  if (win) {
    note('startup found an existing main window');
    registerMainWindow(win, 'startup');
  } else {
    note('startup found no main window; waiting for onMainWindowLoad');
  }
}

export function shutdown(): void {
  if (autoWriterTimer !== null) {
    clearInterval(autoWriterTimer);
    autoWriterTimer = null;
  }
  if (autoWriter) {
    void autoWriter.dispose();
    autoWriter = null;
  }
  note(`standaloneWindows before shutdown=${windowHosts.size}`);
  note('shutdown');
  for (const handle of hosts.values()) {
    try {
      handle.unmount();
    } catch (error) {
      zotero().logError(`PaperLoop: 关闭工作台失败 ${String(error)}`);
    }
  }
  hosts.clear();
  for (const handle of windowHosts) {
    try {
      handle.unmount();
    } catch (error) {
      zotero().logError(`PaperLoop: 关闭独立窗口失败 ${String(error)}`);
    }
  }
  windowHosts.clear();
  unregisterMenu();
  registeredWindows.clear();
  context = null;
}

export function onMainWindowLoad(win: ZoteroWindow): void {
  mainWindowLoads += 1;
  note('onMainWindowLoad');
  if (!context) {
    note('onMainWindowLoad before startup, ignored');
    return;
  }
  registerMainWindow(win, 'onMainWindowLoad');
}

export function onMainWindowUnload(win: ZoteroWindow): void {
  note('onMainWindowUnload');
  registeredWindows.delete(win);
  const handle = hosts.get(win);
  if (handle) {
    handle.unmount();
    hosts.delete(win);
  }
  if (fallbackMenu?.win === win) {
    fallbackMenu.node.remove();
    fallbackMenu = null;
  }
}

/** Opt-in diagnostic; never runs unless `paperloop.spike.enabled` is true. */
function maybeRunSpike(win: ZoteroWindow): void {
  if (spikeStarted) return;
  if (pref('spike.enabled') !== true) return;
  const reportPath = pref('spike.reportPath');
  if (typeof reportPath !== 'string' || reportPath.length === 0) return;
  spikeStarted = true;
  const action = parseLifecycleAction(pref('spike.lifecycleAction'));
  note(`spike armed (reportPath=${reportPath}, lifecycleAction=${action.action})`);
  if (!action.valid) {
    note(`spike lifecycleAction invalid: ${String(action.reason)}`);
  }

  setTimeout(() => {
    void runSpikeSafely(win, reportPath).catch((error) => {
      try {
        zotero().logError(`PaperLoop spike 兜底失败：${String(error)}`);
      } catch {
        /* nothing left to log with */
      }
    });
  }, 4000);
}

/**
 * Opt-in M2 gate probe; runs only with `paperloop.gate.enabled` and a report path.
 *
 * It exercises the real FileBridge snapshot and the real reader, so a failure is
 * reported as a failure instead of silently falling back to the fake bridge.
 */
function maybeRunGate(): void {
  if (gateStarted) return;
  if (pref('gate.enabled') !== true) return;
  const reportPath = pref('gate.reportPath');
  const jobId = pref('gate.jobId');
  const configPath = pref('gate.configPath');
  const bridgeRoot = pref('bridge.root');
  if (typeof reportPath !== 'string' || !reportPath) return;
  if (typeof jobId !== 'string' || !jobId) return;
  if (typeof bridgeRoot !== 'string' || !bridgeRoot) return;
  gateStarted = true;
  const config = typeof configPath === 'string' && configPath ? configPath : undefined;
  note(`M2 gate probe armed (jobId=${jobId}, bridgeRoot=${bridgeRoot})`);
  setTimeout(() => {
    void runGate({ zotero: zotero(), rootURI: context?.rootURI ?? '', bridgeRoot,
                   jobId, reportPath, configPath: config }).catch((error) => {
      try {
        zotero().logError(`PaperLoop M2 gate 兜底失败：${String(error)}`);
      } catch {
        /* nothing left to log with */
      }
    });
  }, 6000);
}

/**
 * Open a second `navigator:browser` window through `Zotero.openMainWindow()` and return it.
 *
 * Read-only use by the spike: it opens the window, records whether the plugin registered
 * it exactly once, and closes it again. Nothing is written to the library.
 */
async function openSecondMainWindow(): Promise<{
  ok: boolean;
  error: string | null;
  window: ZoteroWindow | null;
}> {
  const z = zotero();
  if (typeof z.openMainWindow !== 'function') {
    return { ok: false, error: 'Zotero.openMainWindow 不可用', window: null };
  }
  const before = new Set<ZoteroWindow>(z.getMainWindows?.() ?? []);
  try {
    z.openMainWindow();
  } catch (error) {
    return { ok: false, error: String(error), window: null };
  }

  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) {
    await new Promise<void>((resolve) => {
      setTimeout(resolve, 300);
    });
    const windows = z.getMainWindows?.() ?? [];
    const created = windows.find((candidate) => !before.has(candidate));
    if (created) return { ok: true, error: null, window: created };
  }
  return { ok: false, error: '10 秒内没有观察到第二个主窗口', window: null };
}

/**
 * Run the probe and guarantee a JSON report on disk.
 *
 * `runSpike` guards each of its own sections, but anything that throws before or
 * outside those guards (building the hooks, reading `zotero.version`, an unexpected
 * rejection) used to leave no report at all — which is indistinguishable from "the
 * spike never ran". Sync and async failures both end in a fallback report.
 */
async function runSpikeSafely(win: ZoteroWindow, reportPath: string): Promise<void> {
  const startedAt = new Date().toISOString();
  try {
    const action = parseLifecycleAction(pref('spike.lifecycleAction'));
    await runSpike({
      zotero: zotero(),
      win,
      reportPath,
      allowLibraryWrites: pref('spike.allowLibraryWrites') === true,
      pluginId: context?.id ?? 'paperloop@local',
      lifecycleActionPref: pref('spike.lifecycleAction'),
      multiWindow: pref('spike.multiWindow') === true,
      shutdownPlugin: () => {
        shutdown();
      },
      addonManagerEnv: {
        chromeUtils: scopeChromeUtils(),
        scopeAddonManager: scopeAddonManager(),
      },
      openSecondMainWindow,
      openTab: () => {
        const opened = openWorkbenchTab(win, hostOptions());
        if (opened) hosts.set(win, opened);
        return {
          handle: opened,
          attempts: [{ mode: 'tab', ok: Boolean(opened), error: opened ? null : 'Zotero_Tabs.add 不可用' }],
        };
      },
      openWindow: () => {
        const opened = openWorkbenchWindow(win, hostOptions());
        if (opened) {
          windowHosts.add(opened);
          note(`standalone window host added (count=${windowHosts.size})`);
          try {
            opened.window?.addEventListener(
              'unload',
              () => {
                // The document is already unloading; calling close() again throws
                // NS_ERROR_UNEXPECTED in Gecko. Drop the references instead.
                if (win.PaperLoopHost === opened) delete win.PaperLoopHost;
                opened.window = null;
                windowHosts.delete(opened);
                note(`standalone window unloaded (count=${windowHosts.size})`);
              },
              { once: true },
            );
          } catch {
            /* the set is cleared by shutdown even if the unload hook cannot be attached */
          }
        }
        return {
          handle: opened,
          attempts: [
            { mode: 'window', ok: Boolean(opened), error: opened ? null : 'openDialog 返回 null' },
          ],
        };
      },
      diagnostics,
    });
    note(`spike finished (lifecycleAction=${action.action})`);
  } catch (error) {
    note(`spike threw: ${String(error)}`);
    await writeFallbackReport(reportPath, startedAt, error);
  }
}

/** Last-resort report: written whenever `runSpike` did not get to write its own. */
async function writeFallbackReport(
  reportPath: string,
  startedAt: string,
  error: unknown,
): Promise<void> {
  const report = {
    status: 'failed',
    startedAt,
    finishedAt: new Date().toISOString(),
    reportPath,
    errors: [`runSpike 未捕获异常：${String(error)}`],
    notes: ['此报告由 plugin.ts 兜底写入：runSpike 未完成（同步或异步异常）。'],
  };
  try {
    const io = ioUtils();
    try {
      if (!(await io.exists(`${reportPath}.started`))) {
        await io.writeUTF8(`${reportPath}.started`, startedAt);
      }
    } catch {
      /* the marker is best effort; the report is what matters */
    }
    await io.writeUTF8(reportPath, `${JSON.stringify(report, null, 2)}\n`);
    note('spike fallback report written');
  } catch (writeError) {
    try {
      zotero().logError(`PaperLoop spike 兜底报告写入失败 ${reportPath}: ${String(writeError)}`);
    } catch {
      /* nothing left to log with */
    }
  }
}

// The bundle is emitted by `scripts/build.mjs` with `format: 'iife'` and
// `globalName: 'PaperLoopPlugin'`, so the file's top level is
//
//   "use strict";
//   var PaperLoopPlugin = (() => { ... })();
//
// and `Services.scriptloader.loadSubScript(rootURI + 'content/paperloop.js', scope)`
// puts that top-level `var` on the scope object created by bootstrap.js, which then
// reads `scope.PaperLoopPlugin.startup` / `.shutdown` / `.onMainWindowLoad` /
// `.onMainWindowUnload` from the named exports above. Assigning to the global object
// from inside the IIFE does NOT reach that scope, so it must not come back.
