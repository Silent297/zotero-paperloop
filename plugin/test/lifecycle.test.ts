import assert from 'node:assert/strict';
import path from 'node:path';
import { describe, test } from 'node:test';
import vm from 'node:vm';
import { build } from 'esbuild';

import { pluginRoot } from './helpers/paths';

/**
 * Lifecycle behaviour of the shipped plugin bundle, exercised the way bootstrap.js does:
 * the IIFE is evaluated in a plain scope object (top-level `var` lands on it) and driven
 * through `scope.PaperLoopPlugin` with fake Zotero / IOUtils globals.
 */

const REPORT = '/tmp/paperloop-spike-report.json';
const CONTEXT = { id: 'paperloop@local', version: '0.0.0', rootURI: 'jar:file:///plugin.xpi!/' };

interface PluginApi {
  startup(ctx: unknown): Promise<void>;
  onMainWindowLoad(win: unknown): void;
  onMainWindowUnload(win: unknown): void;
  shutdown(): void;
  diagnostics(): Record<string, unknown>;
}

interface HarnessOptions {
  /** `zotero.version` throws, which makes `runSpike` fail before it writes anything. */
  versionThrows?: boolean;
  /** `getMainWindow()` returns null while startup runs. */
  mainWindowAtStartup?: boolean;
  /** Extra `paperloop.*` prefs (lifecycle action, multi-window …). */
  extraPrefs?: Record<string, unknown>;
}

interface Harness {
  api: PluginApi;
  mainWindow: Record<string, unknown>;
  writes: Map<string, string>;
  debugLines: string[];
  menuRegistrations: string[];
}

let cachedBundle: string | null = null;

async function emitPluginBundle(): Promise<string> {
  if (cachedBundle !== null) return cachedBundle;
  const result = await build({
    bundle: true,
    format: 'iife',
    globalName: 'PaperLoopPlugin',
    target: ['firefox140'],
    platform: 'browser',
    loader: { '.css': 'text', '.json': 'json' },
    legalComments: 'none',
    charset: 'utf8',
    logLevel: 'silent',
    write: false,
    entryPoints: [path.join(pluginRoot, 'src', 'content', 'plugin.ts')],
  });
  cachedBundle = result.outputFiles[0].text;
  return cachedBundle;
}

function createHarness(code: string, options: HarnessOptions = {}): Harness {
  const writes = new Map<string, string>();
  const debugLines: string[] = [];
  const menuRegistrations: string[] = [];
  let menuCounter = 0;

  const mainWindow: Record<string, unknown> = {
    document: {
      querySelector: () => null,
      querySelectorAll: () => [],
      getElementById: () => null,
      defaultView: null,
    },
    MozXULElement: {
      insertFTLIfNeeded: (url: string) => {
        debugLines.push(`ftl:${url}`);
      },
    },
    openDialog: () => null,
    closed: false,
  };

  const prefs: Record<string, unknown> = {
    'paperloop.spike.enabled': true,
    'paperloop.spike.reportPath': REPORT,
    'paperloop.spike.allowLibraryWrites': false,
    ...(options.extraPrefs ?? {}),
  };

  const Zotero: Record<string, unknown> = {
    version: '10.0.10',
    initializationPromise: Promise.resolve(),
    unlockPromise: Promise.resolve(),
    getMainWindow: () => (options.mainWindowAtStartup === false ? null : mainWindow),
    debug: (message: string) => {
      debugLines.push(String(message));
    },
    logError: (error: unknown) => {
      debugLines.push(`logError:${String(error)}`);
    },
    Prefs: {
      get: (name: string) => prefs[name],
      set: (name: string, value: unknown) => {
        prefs[name] = value;
      },
      clear: (name: string) => {
        delete prefs[name];
      },
    },
    Items: { get: () => null },
    Reader: { open: async () => undefined },
    MenuManager: {
      registerMenu: () => {
        menuCounter += 1;
        const id = `paperloop-menu-${menuCounter}`;
        menuRegistrations.push(id);
        return id;
      },
      unregisterMenu: () => true,
    },
    Utilities: { randomString: () => 'abcdefgh' },
  };
  if (options.versionThrows) {
    Object.defineProperty(Zotero, 'version', {
      get() {
        throw new Error('synthetic version failure');
      },
    });
  }

  const scope: Record<string, unknown> = {
    Zotero,
    IOUtils: {
      writeUTF8: async (target: string, data: string) => {
        writes.set(target, data);
      },
      readUTF8: async () => '',
      exists: async (target: string) => writes.has(target),
      getChildren: async () => [],
      makeDirectory: async () => undefined,
      move: async () => undefined,
    },
    PathUtils: {
      join: (...parts: string[]) => parts.join('/'),
      filename: (target: string) => target.split('/').pop() ?? target,
    },
    // Run every timer callback immediately so the 4s spike delay is deterministic.
    setTimeout: (fn: () => void) => {
      fn();
      return 0;
    },
    clearTimeout: () => undefined,
    setInterval: () => 0,
    clearInterval: () => undefined,
  };

  vm.createContext(scope);
  vm.runInContext(code, scope);

  return {
    api: scope.PaperLoopPlugin as unknown as PluginApi,
    mainWindow,
    writes,
    debugLines,
    menuRegistrations,
  };
}

/** Let the vm's promise chains settle (all vm timers already fired synchronously). */
async function flush(): Promise<void> {
  for (let index = 0; index < 30; index += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

describe('plugin lifecycle (startup / main window registration / spike report)', () => {
  test('startup registers an already-open main window exactly once and the spike writes its report', async () => {
    const code = await emitPluginBundle();
    const harness = createHarness(code);

    await harness.api.startup(CONTEXT);
    await flush();

    const lifecycle = harness.api.diagnostics().lifecycle as string[];
    assert.equal(lifecycle[0], 'startup begin');
    assert.ok(lifecycle.includes('startup complete'));
    assert.ok(lifecycle.includes('startup found an existing main window'));
    assert.ok(lifecycle.includes('register main window (source=startup)'));

    assert.equal(harness.menuRegistrations.length, 1);
    assert.ok(harness.debugLines.some((line) => line.includes('PaperLoop 0.0.0 startup')));

    assert.ok(harness.writes.has(`${REPORT}.started`), 'missing .started marker');
    assert.ok(harness.writes.has(REPORT), 'missing spike report');
    const report = JSON.parse(harness.writes.get(REPORT) as string) as Record<string, unknown>;
    assert.ok(Array.isArray(report.errors));
    assert.equal(report.reportPath, REPORT);

    // A late standard callback must not register the same window again.
    const reportBefore = harness.writes.get(REPORT);
    harness.api.onMainWindowLoad(harness.mainWindow);
    await flush();

    const after = harness.api.diagnostics();
    assert.equal(after.mainWindowLoads, 1);
    assert.equal(after.registeredWindows, 1);
    assert.equal(harness.menuRegistrations.length, 1);
    assert.ok(
      (after.lifecycle as string[]).includes(
        'main window already registered, skipping (source=onMainWindowLoad)',
      ),
    );
    assert.equal(harness.writes.get(REPORT), reportBefore, 'the spike must not run twice');
  });

  test('without a main window at startup the standard onMainWindowLoad registers it', async () => {
    const code = await emitPluginBundle();
    const harness = createHarness(code, { mainWindowAtStartup: false });

    await harness.api.startup(CONTEXT);
    await flush();

    assert.equal(harness.menuRegistrations.length, 0);
    assert.ok(
      (harness.api.diagnostics().lifecycle as string[]).includes(
        'startup found no main window; waiting for onMainWindowLoad',
      ),
    );

    harness.api.onMainWindowLoad(harness.mainWindow);
    await flush();

    assert.equal(harness.menuRegistrations.length, 1);
    assert.ok(
      (harness.api.diagnostics().lifecycle as string[]).includes(
        'register main window (source=onMainWindowLoad)',
      ),
    );
    assert.ok(harness.writes.has(REPORT), 'missing spike report');
  });

  test('a runSpike failure still leaves a JSON report and a started marker', async () => {
    const code = await emitPluginBundle();
    const harness = createHarness(code, { versionThrows: true });

    await harness.api.startup(CONTEXT);
    await flush();

    assert.ok(harness.writes.has(REPORT), 'fallback report missing');
    const report = JSON.parse(harness.writes.get(REPORT) as string) as Record<string, unknown>;
    assert.equal(report.status, 'failed');
    assert.match(String((report.errors as string[])[0]), /synthetic version failure/);
    assert.ok(harness.writes.has(`${REPORT}.started`), 'fallback .started marker missing');
  });

  test('shutdown clears the registration so a later enable registers again', async () => {
    const code = await emitPluginBundle();
    const harness = createHarness(code);

    await harness.api.startup(CONTEXT);
    await flush();
    harness.api.shutdown();

    assert.equal(harness.api.diagnostics().registeredWindows, 0);
    assert.equal(harness.api.diagnostics().context, null);
  });

  test('paperloop.spike.lifecycleAction=self_shutdown runs the plugin shutdown inside the spike', async () => {
    const code = await emitPluginBundle();
    const harness = createHarness(code, {
      extraPrefs: { 'paperloop.spike.lifecycleAction': 'self_shutdown' },
    });

    await harness.api.startup(CONTEXT);
    await flush();

    const report = JSON.parse(harness.writes.get(REPORT) as string) as Record<string, unknown>;
    const lifecycle = report.lifecycle as Record<string, unknown>;
    assert.equal(lifecycle.action, 'self_shutdown');
    const execution = lifecycle.execution as Record<string, unknown>;
    assert.equal(execution.status, 'executed');
    assert.equal(execution.method, 'shutdown');

    // The shutdown really ran: the bundle's own context is gone and the menu is released.
    const after = harness.api.diagnostics();
    assert.equal(after.context, null);
    assert.equal(after.menuRegistration, null);
    assert.ok((after.lifecycle as string[]).includes('shutdown'));
  });

  test('a lifecycle action without AddonManager in scope is unsupported, never a bypass', async () => {
    const code = await emitPluginBundle();
    const harness = createHarness(code, {
      extraPrefs: { 'paperloop.spike.lifecycleAction': 'disable' },
    });

    await harness.api.startup(CONTEXT);
    await flush();

    const report = JSON.parse(harness.writes.get(REPORT) as string) as Record<string, unknown>;
    const lifecycle = report.lifecycle as Record<string, unknown>;
    assert.equal(lifecycle.action, 'disable');
    const plan = lifecycle.plan as Record<string, unknown>;
    assert.equal(plan.willExecute, false);
    assert.equal(plan.status, 'unsupported');
    assert.equal((lifecycle.execution as Record<string, unknown>).status, 'unsupported');
    // Nothing was removed: the plugin is still registered.
    assert.notEqual(harness.api.diagnostics().context, null);
  });
});
