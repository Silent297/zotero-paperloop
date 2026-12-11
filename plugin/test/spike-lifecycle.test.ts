import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import {
  ADDON_MANAGER_MODULE,
  describeAddon,
  executeLifecycleAction,
  loadAddonManager,
  parseLifecycleAction,
  prepareLifecycleAction,
} from '../src/spike/lifecycle';
import type { LifecycleDeps } from '../src/spike/lifecycle';

/**
 * M1 lifecycle probe, driven with a fake Zotero / AddonManager.
 *
 * The point of these tests is not "the code runs" but the two safety rules:
 *  - only the public API path (`ChromeUtils.importESModule` → `getAddonByID` →
 *    `addon.disable()` / `addon.uninstall()`) is ever used;
 *  - anything missing becomes `unsupported`, never a fallback.
 */

interface FakeAddon {
  id: string;
  version: string;
  type: string;
  isActive: boolean;
  isEnabled: boolean;
  userDisabled: boolean;
  appDisabled: boolean;
  disable?: () => Promise<boolean>;
  uninstall?: () => Promise<void>;
  enable?: () => Promise<boolean>;
}

function fakeAddon(overrides: Partial<FakeAddon> = {}): FakeAddon {
  return {
    id: 'paperloop@local',
    version: '0.0.0',
    type: 'extension',
    isActive: true,
    isEnabled: true,
    userDisabled: false,
    appDisabled: false,
    ...overrides,
  };
}

interface Harness {
  calls: string[];
  deps: LifecycleDeps;
  addon: FakeAddon | null;
  diagnosticsState: Record<string, unknown>;
  residueState: Record<string, unknown>;
  shutdownCount: number;
}

function harness(options: {
  action: 'none' | 'self_shutdown' | 'disable' | 'uninstall';
  addonManagerEnv?: Record<string, unknown>;
  addon?: FakeAddon | null;
  getAddonByIDThrows?: boolean;
  disableThrows?: boolean;
  noShutdownPlugin?: boolean;
}): Harness {
  const calls: string[] = [];
  const addon = options.addon === undefined ? fakeAddon() : options.addon;
  const addonManager = {
    getAddonByID: async (id: string) => {
      calls.push(`getAddonByID:${id}`);
      if (options.getAddonByIDThrows) throw new Error('synthetic getAddonByID failure');
      return addon;
    },
  };
  const chromeUtils = {
    importESModule: (uri: string) => {
      calls.push(`importESModule:${uri}`);
      return { AddonManager: addonManager };
    },
  };

  if (addon && !options.disableThrows) {
    const target = addon;
    target.disable = async () => {
      calls.push('addon.disable');
      target.isActive = false;
      target.isEnabled = false;
      target.userDisabled = true;
      return true;
    };
    target.uninstall = async () => {
      calls.push('addon.uninstall');
      target.isActive = false;
      target.isEnabled = false;
      return undefined;
    };
  } else if (addon && options.disableThrows) {
    addon.disable = async () => {
      calls.push('addon.disable');
      throw new Error('synthetic disable failure');
    };
  }

  const harnessState: Harness = {
    calls,
    addon,
    diagnosticsState: { lifecycle: ['startup begin', 'startup complete'], menuRegistration: { id: 'menu-1' } },
    residueState: { paperloopTabs: 1, mainWindowAlive: true },
    shutdownCount: 0,
    deps: {
      pluginId: 'paperloop@local',
      action: options.action,
      addonManagerEnv: options.addonManagerEnv ?? { chromeUtils },
      diagnostics: () => harnessState.diagnosticsState,
      inspectResidue: () => harnessState.residueState,
      shutdownPlugin: options.noShutdownPlugin
        ? undefined
        : () => {
            harnessState.calls.push('shutdownPlugin');
            harnessState.shutdownCount += 1;
            harnessState.diagnosticsState = {
              lifecycle: ['startup begin', 'startup complete', 'shutdown'],
              menuRegistration: null,
            };
            harnessState.residueState = { paperloopTabs: 0, mainWindowAlive: true };
          },
    },
  };
  return harnessState;
}

describe('lifecycleAction pref parsing', () => {
  test('an unset pref means none', () => {
    for (const value of [undefined, null]) {
      const parsed = parseLifecycleAction(value);
      assert.equal(parsed.action, 'none');
      assert.equal(parsed.valid, true);
      assert.equal(parsed.raw, null);
    }
  });

  test('the four documented values are accepted, case and space insensitive', () => {
    assert.equal(parseLifecycleAction('none').action, 'none');
    assert.equal(parseLifecycleAction('self_shutdown').action, 'self_shutdown');
    assert.equal(parseLifecycleAction('disable').action, 'disable');
    assert.equal(parseLifecycleAction('uninstall').action, 'uninstall');
    assert.equal(parseLifecycleAction('  DISABLE  ').action, 'disable');
  });

  test('an unknown value never runs anything', () => {
    const parsed = parseLifecycleAction('drop-database');
    assert.equal(parsed.action, 'none');
    assert.equal(parsed.valid, false);
    assert.match(String(parsed.reason), /drop-database/);
  });
});

describe('AddonManager discovery (public API only)', () => {
  test('a bare global is used when the scope has one', () => {
    const scopeAddonManager = { getAddonByID: async () => null };
    const probe = loadAddonManager({ scopeAddonManager, chromeUtils: null });
    assert.equal(probe.available, true);
    assert.equal(probe.via, 'scope-global');
    assert.equal(probe.addonManager, scopeAddonManager);
  });

  test('ChromeUtils.importESModule of the Gecko module is the supported path', () => {
    const manager = { getAddonByID: async () => null };
    const probe = loadAddonManager({ chromeUtils: { importESModule: () => ({ AddonManager: manager }) } });
    assert.equal(probe.available, true);
    assert.equal(probe.via, 'chromeutils.importESModule');
    assert.equal(probe.moduleURI, ADDON_MANAGER_MODULE);
    assert.equal(probe.addonManager, manager);
  });

  test('no ChromeUtils and no global is unsupported, not a bypass', () => {
    const probe = loadAddonManager({ chromeUtils: null, scopeAddonManager: null });
    assert.equal(probe.available, false);
    assert.equal(probe.addonManager, null);
    assert.match(String(probe.reason), /unsupported/);
  });

  test('a ChromeUtils without importESModule is unsupported (the removed import() is never used)', () => {
    const probe = loadAddonManager({ chromeUtils: { import: () => ({ AddonManager: {} }) } });
    assert.equal(probe.available, false);
    assert.match(String(probe.reason), /importESModule/);
  });

  test('a throwing import is unsupported and keeps the error', () => {
    const probe = loadAddonManager({
      chromeUtils: {
        importESModule: () => {
          throw new Error('synthetic import failure');
        },
      },
    });
    assert.equal(probe.available, false);
    assert.match(String(probe.error), /synthetic import failure/);
  });

  test('a module without AddonManager.getAddonByID is unsupported', () => {
    const probe = loadAddonManager({ chromeUtils: { importESModule: () => ({ AddonManager: {} }) } });
    assert.equal(probe.available, false);
    assert.equal(probe.getAddonByID, 'missing');
  });
});

describe('describeAddon', () => {
  test('a missing addon is reported as not found, never as a default object', () => {
    assert.equal(describeAddon(null).found, false);
    assert.equal(describeAddon(undefined).found, false);
    assert.equal(describeAddon(false).found, false);
  });

  test('only public members are described, and no method is called', () => {
    let called = false;
    const facts = describeAddon({
      id: 'paperloop@local',
      version: '0.0.0',
      type: 'extension',
      isActive: true,
      isEnabled: true,
      userDisabled: false,
      appDisabled: false,
      disable() {
        called = true;
      },
    });
    assert.equal(facts.found, true);
    assert.equal(facts.id, 'paperloop@local');
    assert.equal(facts.isActive, true);
    assert.equal(facts.methods.disable, 'function');
    assert.equal(facts.methods.uninstall, 'undefined');
    assert.equal(called, false);
  });
});

describe('planning and executing a lifecycle action', () => {
  test('self_shutdown calls the plugin shutdown and reports the post state', async () => {
    const h = harness({ action: 'self_shutdown' });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, true);
    assert.equal(prepared.method, 'shutdown');

    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'executed');
    assert.equal(h.shutdownCount, 1);
    assert.ok(h.calls.includes('shutdownPlugin'));
    assert.equal(execution.postAction?.pluginShutdownObserved, true);
    assert.deepEqual((execution.postAction?.residue as Record<string, unknown>).paperloopTabs, 0);
  });

  test('self_shutdown without a shutdown hook is unsupported', async () => {
    const h = harness({ action: 'self_shutdown', noShutdownPlugin: true });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, false);
    assert.equal(prepared.status, 'unsupported');
    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'unsupported');
    assert.equal(h.shutdownCount, 0);
  });

  test('disable goes through AddonManager and never calls the plugin shutdown itself', async () => {
    const h = harness({ action: 'disable' });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, true);
    assert.equal(prepared.method, 'addon.disable');
    assert.equal(prepared.addonManager.available, true);

    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'executed');
    assert.deepEqual(h.calls, [
      'importESModule:resource://gre/modules/AddonManager.sys.mjs',
      'getAddonByID:paperloop@local',
      'addon.disable',
      'getAddonByID:paperloop@local',
    ]);
    assert.equal(h.shutdownCount, 0, 'Zotero calls the bootstrap shutdown, not the probe');
    assert.equal(execution.callResult.ok, true);
    const addonAfter = execution.postAction?.addon as { isActive?: boolean; userDisabled?: boolean };
    assert.equal(addonAfter.isActive, false);
    assert.equal(addonAfter.userDisabled, true);
  });

  test('uninstall calls addon.uninstall() with no argument (immediate uninstall)', async () => {
    const h = harness({ action: 'uninstall' });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.method, 'addon.uninstall');
    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'executed');
    assert.ok(h.calls.includes('addon.uninstall'));
    assert.equal(h.calls.includes('addon.disable'), false);
  });

  test('no AddonManager at all means unsupported and nothing is executed', async () => {
    const h = harness({ action: 'disable', addonManagerEnv: { chromeUtils: null } });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, false);
    assert.equal(prepared.status, 'unsupported');
    assert.match(String(prepared.reason), /unsupported/);

    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'unsupported');
    assert.deepEqual(h.calls, []);
  });

  test('an addon that cannot be found is unsupported', async () => {
    const h = harness({ action: 'uninstall', addon: null });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, false);
    assert.equal(prepared.status, 'unsupported');
    assert.match(String(prepared.reason), /getAddonByID/);
  });

  test('an addon without the method is unsupported instead of being patched', async () => {
    const h = harness({ action: 'uninstall', addon: fakeAddon() });
    delete h.addon?.uninstall;
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, false);
    assert.equal(prepared.status, 'unsupported');
    assert.match(String(prepared.reason), /addon\.uninstall/);
    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'unsupported');
  });

  test('a throwing getAddonByID is reported, never guessed', async () => {
    const h = harness({ action: 'disable', getAddonByIDThrows: true });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, false);
    assert.match(String(prepared.addon?.error), /synthetic getAddonByID failure/);
  });

  test('a failing disable is failed, with the error kept', async () => {
    const h = harness({ action: 'disable', disableThrows: true });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, true);
    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'failed');
    assert.match(String(execution.error), /synthetic disable failure/);
    assert.equal(execution.postAction !== null, true, 'the post state is still collected');
  });

  test('action none never executes anything', async () => {
    const h = harness({ action: 'none' });
    const prepared = await prepareLifecycleAction(h.deps);
    assert.equal(prepared.willExecute, false);
    assert.equal(prepared.status, 'skipped');
    const execution = await executeLifecycleAction(h.deps, prepared);
    assert.equal(execution.status, 'skipped');
    assert.deepEqual(h.calls, ['importESModule:resource://gre/modules/AddonManager.sys.mjs', 'getAddonByID:paperloop@local']);
  });
});
