import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { runSpike } from '../src/spike/probe';
import type { SpikeHooks } from '../src/spike/probe';
import type { HostHandle } from '../src/content/host';
import type { ZoteroGlobal, ZoteroWindow } from '../src/content/zotero';

/**
 * `runSpike` end to end with a fake Zotero, fake IOUtils and a fake AddonManager.
 *
 * The invariants pinned here are the ones a wrong implementation would silently break
 * in the isolated profile:
 *  - the report is on disk **before** any action that can remove the plugin;
 *  - an unavailable AddonManager produces `unsupported` and the normal cleanup still runs;
 *  - `self_shutdown` really calls the plugin shutdown and reports the residue afterwards.
 */

const REPORT = '/tmp/paperloop-lifecycle-report.json';
const PRE_REPORT = `${REPORT}.pre`;

interface FakeAddon {
  id: string;
  version: string;
  type: string;
  isActive: boolean;
  isEnabled: boolean;
  userDisabled: boolean;
  appDisabled: boolean;
  disable(): Promise<boolean>;
  uninstall(): Promise<void>;
}

interface Host {
  writes: Map<string, string>;
  /** Every write and every lifecycle call, in the order they happened. */
  order: string[];
}

interface ProbeHarness {
  hooks: SpikeHooks;
  host: Host;
  calls: string[];
  addon: FakeAddon;
  shutdownCount: () => number;
  tabUnmounted: () => number;
  windowUnmounted: () => number;
}

function emptyDocument(): Record<string, unknown> {
  return {
    querySelector: () => null,
    querySelectorAll: () => [],
    getElementById: () => null,
    defaultView: null,
  };
}

function createHarness(
  options: {
    lifecycleActionPref?: unknown;
    multiWindow?: boolean;
    withAddonManager?: boolean;
    addonManagerThrows?: boolean;
  } = {},
): ProbeHarness {
  const host: Host = { writes: new Map(), order: [] };
  const calls: string[] = [];
  let shutdownCount = 0;
  let tabUnmounted = 0;
  let windowUnmounted = 0;

  const addon: FakeAddon = {
    id: 'paperloop@local',
    version: '0.0.0',
    type: 'extension',
    isActive: true,
    isEnabled: true,
    userDisabled: false,
    appDisabled: false,
    async disable() {
      calls.push('addon.disable');
      host.order.push('addon.disable');
      addon.isActive = false;
      addon.isEnabled = false;
      addon.userDisabled = true;
      return true;
    },
    async uninstall() {
      calls.push('addon.uninstall');
      host.order.push('addon.uninstall');
      addon.isActive = false;
      addon.isEnabled = false;
      return undefined;
    },
  };

  const addonManager = {
    getAddonByID: async (id: string) => {
      calls.push(`getAddonByID:${id}`);
      return addon;
    },
  };

  const chromeUtils = options.addonManagerThrows
    ? {
        importESModule: () => {
          throw new Error('synthetic import failure');
        },
      }
    : {
        importESModule: (uri: string) => {
          calls.push(`importESModule:${uri}`);
          return { AddonManager: addonManager };
        },
      };

  const mainWindow: Record<string, unknown> = {
    document: emptyDocument(),
    Zotero_Tabs: { _tabs: [] as Array<{ id: string; type: string }> },
    closed: false,
  };

  const dialog = {
    document: emptyDocument(),
    closed: false,
    innerWidth: 1180,
    close() {
      dialog.closed = true;
    },
  };

  const zotero = {
    version: '10.0.10',
    getMainWindow: () => mainWindow as unknown as ZoteroWindow,
    getMainWindows: () => [mainWindow as unknown as ZoteroWindow],
    openMainWindow: () => undefined,
    debug: () => undefined,
    logError: (error: unknown) => {
      calls.push(`logError:${String(error)}`);
    },
    Prefs: { get: () => undefined, set: () => undefined, clear: () => undefined },
    Items: { get: () => null },
    Reader: { open: async () => undefined },
    MenuManager: {
      registerMenu: () => 'menu-1',
      unregisterMenu: () => {
        calls.push('unregisterMenu');
        return false;
      },
    },
  } as unknown as ZoteroGlobal;

  const diagnosticsState: Record<string, unknown> = {
    lifecycle: ['startup begin', 'startup complete', 'register main window (source=startup)'],
    menuRegistration: { id: 'menu-1', via: 'MenuManager' },
    hosts: [{ mode: 'tab', tabId: 'tab-1' }],
    context: { id: 'paperloop@local', version: '0.0.0' },
    mainWindowLoads: 1,
    registeredWindows: 1,
  };

  const tabHandle: HostHandle = {
    mode: 'tab',
    tabId: 'tab-1',
    window: null,
    controller: null,
    unmount() {
      tabUnmounted += 1;
      calls.push('tab.unmount');
    },
  };
  const windowHandle: HostHandle = {
    mode: 'window',
    tabId: null,
    window: dialog as unknown as Window,
    controller: null,
    unmount() {
      windowUnmounted += 1;
      calls.push('window.unmount');
      dialog.closed = true;
    },
  };

  const hooks: SpikeHooks = {
    zotero,
    win: mainWindow as unknown as ZoteroWindow,
    reportPath: REPORT,
    allowLibraryWrites: false,
    pluginId: 'paperloop@local',
    lifecycleActionPref: options.lifecycleActionPref,
    multiWindow: options.multiWindow === true,
    addonManagerEnv: options.withAddonManager === false ? { chromeUtils: null } : { chromeUtils },
    shutdownPlugin: () => {
      shutdownCount += 1;
      calls.push('shutdownPlugin');
      host.order.push('shutdownPlugin');
      diagnosticsState.lifecycle = [
        'startup begin',
        'startup complete',
        'register main window (source=startup)',
        'shutdown',
      ];
      diagnosticsState.menuRegistration = null;
      diagnosticsState.hosts = [];
      diagnosticsState.context = null;
      mainWindow.Zotero_Tabs = { _tabs: [] as Array<{ id: string; type: string }> };
      dialog.closed = true;
    },
    openTab: () => ({ handle: tabHandle, attempts: [{ mode: 'tab', ok: true, error: null }] }),
    openWindow: () => ({
      handle: windowHandle,
      attempts: [{ mode: 'window', ok: true, error: null }],
    }),
    diagnostics: () => ({ ...diagnosticsState }),
    openSecondMainWindow: async () => ({ ok: false, error: 'not used in this test', window: null }),
  };

  return {
    hooks,
    host,
    calls,
    addon,
    shutdownCount: () => shutdownCount,
    tabUnmounted: () => tabUnmounted,
    windowUnmounted: () => windowUnmounted,
  };
}

/**
 * Install the fake Gecko file globals for `host` and make every timer fire immediately,
 * so the probe's real delays do not slow the suite down.
 */
async function runSpikeWithFakeHost(harness: ProbeHarness): Promise<void> {
  const globals = globalThis as unknown as Record<string, unknown>;
  const previousIO = globals.IOUtils;
  const previousPath = globals.PathUtils;
  const previousSetTimeout = globals.setTimeout;

  globals.IOUtils = {
    writeUTF8: async (target: string, data: string) => {
      harness.host.order.push(`write:${target}`);
      harness.host.writes.set(target, data);
      return data.length;
    },
    readUTF8: async () => '',
    exists: async () => false,
    getChildren: async () => [],
    makeDirectory: async () => undefined,
    move: async () => undefined,
  };
  globals.PathUtils = {
    join: (...parts: string[]) => parts.join('/'),
    filename: (target: string) => target.split('/').pop() ?? target,
  };
  globals.setTimeout = (fn: () => void) => {
    fn();
    return 0;
  };

  try {
    await runSpike(harness.hooks);
  } finally {
    globals.IOUtils = previousIO;
    globals.PathUtils = previousPath;
    globals.setTimeout = previousSetTimeout;
  }
}

function report(harness: ProbeHarness, path = REPORT): Record<string, unknown> {
  const raw = harness.host.writes.get(path);
  assert.ok(raw, `missing report at ${path}`);
  return JSON.parse(raw) as Record<string, unknown>;
}

function lifecycleOf(harness: ProbeHarness): Record<string, unknown> {
  return report(harness).lifecycle as Record<string, unknown>;
}

describe('runSpike with a lifecycle action', () => {
  test('action none keeps the M0 behaviour: manual cleanup, no lifecycle execution', async () => {
    const harness = createHarness({ lifecycleActionPref: 'none' });
    await runSpikeWithFakeHost(harness);

    const lifecycle = lifecycleOf(harness);
    assert.equal(lifecycle.action, 'none');
    assert.equal(lifecycle.execution, undefined);
    assert.equal(harness.shutdownCount(), 0);
    assert.equal(harness.tabUnmounted(), 1);
    assert.equal(harness.windowUnmounted(), 1);
    assert.deepEqual(report(harness).errors, []);
    assert.ok(typeof report(harness).finishedAt === 'string');
  });

  test('an unknown lifecycleAction is reported as invalid and nothing is executed', async () => {
    const harness = createHarness({ lifecycleActionPref: 'rm -rf' });
    await runSpikeWithFakeHost(harness);

    const lifecycle = lifecycleOf(harness);
    assert.equal(lifecycle.action, 'none');
    assert.equal(lifecycle.prefValid, false);
    assert.match(String(lifecycle.prefReason), /rm -rf/);
    assert.equal(harness.shutdownCount(), 0);
  });

  test('self_shutdown calls the plugin shutdown after the spike and reports the residue', async () => {
    const harness = createHarness({ lifecycleActionPref: 'self_shutdown' });
    await runSpikeWithFakeHost(harness);

    const lifecycle = lifecycleOf(harness);
    assert.equal(lifecycle.action, 'self_shutdown');
    const execution = lifecycle.execution as Record<string, unknown>;
    assert.equal(execution.status, 'executed');
    assert.equal(execution.method, 'shutdown');
    assert.equal(harness.shutdownCount(), 1);

    const post = execution.postAction as Record<string, unknown>;
    assert.equal(post.pluginShutdownObserved, true);
    const postDiagnostics = post.diagnostics as Record<string, unknown>;
    assert.equal(postDiagnostics.menuRegistration, null);
    assert.deepEqual(postDiagnostics.hosts, []);
    assert.equal(postDiagnostics.context, null);
    const postResidue = post.residue as Record<string, unknown>;
    assert.equal(postResidue.paperloopTabs, 0);
    assert.equal(postResidue.mainWindowAlive, true, 'the main window must survive the shutdown');

    const cleanup = report(harness).cleanup as Record<string, unknown>;
    assert.equal(cleanup.skipped, true, 'the probe must not unmount before the shutdown it measures');
  });

  test('disable writes the report before it calls addon.disable()', async () => {
    const harness = createHarness({ lifecycleActionPref: 'disable' });
    await runSpikeWithFakeHost(harness);

    const order = harness.host.order;
    const disableIndex = order.indexOf('addon.disable');
    assert.ok(disableIndex >= 0, 'addon.disable was never called');
    const preIndex = order.indexOf(`write:${PRE_REPORT}`);
    const mainIndex = order.indexOf(`write:${REPORT}`);
    assert.ok(preIndex >= 0, 'the .pre report was never written');
    assert.ok(mainIndex >= 0, 'the main report was never written');
    assert.ok(preIndex < disableIndex, 'the .pre report must land before addon.disable()');
    assert.ok(mainIndex < disableIndex, 'the main report must land before addon.disable()');

    const lifecycle = lifecycleOf(harness);
    assert.deepEqual(lifecycle.reportFlushedBeforeAction, { pre: true, main: true });
    const execution = lifecycle.execution as Record<string, unknown>;
    assert.equal(execution.status, 'executed');
    assert.equal(execution.method, 'addon.disable');
    assert.equal(harness.shutdownCount(), 0, 'disable is delegated to Zotero, not to the probe');
  });

  test('uninstall is only planned when the public AddonManager API resolves the addon', async () => {
    const harness = createHarness({ lifecycleActionPref: 'uninstall' });
    await runSpikeWithFakeHost(harness);

    const plan = lifecycleOf(harness).plan as Record<string, unknown>;
    const addonManagerFacts = plan.addonManager as Record<string, unknown>;
    assert.equal(addonManagerFacts.available, true);
    assert.equal(addonManagerFacts.via, 'chromeutils.importESModule');
    assert.equal(addonManagerFacts.moduleURI, 'resource://gre/modules/AddonManager.sys.mjs');
    const execution = lifecycleOf(harness).execution as Record<string, unknown>;
    assert.equal(execution.status, 'executed');
    assert.equal(execution.method, 'addon.uninstall');
    assert.ok(harness.calls.includes('addon.uninstall'));
  });

  test('without AddonManager the action is unsupported and the normal cleanup still runs', async () => {
    const harness = createHarness({ lifecycleActionPref: 'disable', withAddonManager: false });
    await runSpikeWithFakeHost(harness);

    const lifecycle = lifecycleOf(harness);
    const plan = lifecycle.plan as Record<string, unknown>;
    assert.equal(plan.willExecute, false);
    assert.equal(plan.status, 'unsupported');
    const execution = lifecycle.execution as Record<string, unknown>;
    assert.equal(execution.status, 'unsupported');
    assert.match(String(execution.reason), /unsupported/);
    assert.equal(harness.calls.includes('addon.disable'), false);
    // Nothing may be left mounted when the action cannot run.
    assert.equal(harness.tabUnmounted(), 1);
    assert.equal(harness.windowUnmounted(), 1);
  });

  test('a throwing AddonManager import is unsupported, never a bypass', async () => {
    const harness = createHarness({ lifecycleActionPref: 'disable', addonManagerThrows: true });
    await runSpikeWithFakeHost(harness);

    const plan = lifecycleOf(harness).plan as Record<string, unknown>;
    const addonManagerFacts = plan.addonManager as Record<string, unknown>;
    assert.equal(addonManagerFacts.available, false);
    assert.match(String(addonManagerFacts.error), /synthetic import failure/);
    assert.equal((lifecycleOf(harness).execution as Record<string, unknown>).status, 'unsupported');
  });

  test('the multi-window probe is not attempted unless the pref is on', async () => {
    const harness = createHarness({ lifecycleActionPref: 'none' });
    await runSpikeWithFakeHost(harness);

    const multiWindow = report(harness).multiWindow as Record<string, unknown>;
    assert.equal(multiWindow.supported, true);
    assert.equal(multiWindow.attempted, false);
    assert.equal(multiWindow.verified, false);
    assert.match(String(multiWindow.reason), /multiWindow/);
  });
});
