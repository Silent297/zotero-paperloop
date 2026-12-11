/**
 * M1 lifecycle probe (opt-in, pref-gated).
 *
 * It answers, against a **throwaway Zotero profile**, the questions M0 left open:
 *  - does the plugin's own `shutdown()` leave no menu / tab / window / host / context residue?
 *  - can `disable` / `uninstall` be driven through Zotero 10's **public** AddonManager API?
 *  - what does the plugin look like *after* such an action?
 *
 * Rules this module keeps, because a wrong assumption here would destroy the very
 * profile the main agent is testing in:
 *  - only public APIs are used: `ChromeUtils.importESModule("resource://gre/modules/AddonManager.sys.mjs")`
 *    → `AddonManager.getAddonByID(id)` → `addon.disable()` / `addon.uninstall()`.
 *    Nothing is monkey-patched, nothing is bypassed, no private `_` member is called;
 *  - when the API (or the addon object, or the method) is missing the result is
 *    `unsupported` with the concrete reason — never a fallback that "makes it work";
 *  - the caller **must** have flushed the report to disk before calling
 *    {@link executeLifecycleAction}; this module never performs a removal action on
 *    its own.
 *
 * Static facts this was written against (read-only inspection of the installed
 * Zotero 10.0.10 `omni.ja`, Zotero was never started by this module):
 *  - the plugin scope gets `ChromeUtils` (with an `import` → `importESModule` shim), `Zotero`,
 *    `IOUtils`, `Services`, … but **no** `AddonManager` global;
 *  - `Zotero.Plugins` exposes `init / getRootURI / resolveURI / getName / getPluginFromError /
 *    getAllPluginIDs / getIconURI / addObserver / removeObserver` — no disable/uninstall;
 *  - `AddonManager.getAddonByID(id)` resolves to the public `AddonWrapper`
 *    (`modules/addons/XPIDatabase.sys.mjs`), which has `disable(options)`,
 *    `enable(options)`, `uninstall(alwaysAllowUndo)` and `isActive` — exactly what
 *    `about:addons` calls;
 *  - Zotero's own plugin observer (`xpcom/plugins.js`) turns `onDisabled` into the plugin's
 *    bootstrap `shutdown`, and `onUninstalling` into `shutdown` + `uninstall`.
 */

export type LifecycleAction = 'none' | 'self_shutdown' | 'disable' | 'uninstall';

export const LIFECYCLE_ACTIONS: readonly LifecycleAction[] = [
  'none',
  'self_shutdown',
  'disable',
  'uninstall',
];

export interface ParsedLifecycleAction {
  action: LifecycleAction;
  raw: string | null;
  valid: boolean;
  reason: string | null;
}

/** Unknown / malformed pref values never run anything; they are reported as invalid. */
export function parseLifecycleAction(value: unknown): ParsedLifecycleAction {
  if (value === undefined || value === null) {
    return { action: 'none', raw: null, valid: true, reason: null };
  }
  const raw = typeof value === 'string' ? value : String(value);
  const normalized = raw.trim().toLowerCase();
  if ((LIFECYCLE_ACTIONS as readonly string[]).includes(normalized)) {
    return { action: normalized as LifecycleAction, raw, valid: true, reason: null };
  }
  return {
    action: 'none',
    raw,
    valid: false,
    reason: `未知的 paperloop.spike.lifecycleAction=${raw}，按 none 处理（不执行任何动作）`,
  };
}

export const ADDON_MANAGER_MODULE = 'resource://gre/modules/AddonManager.sys.mjs';

/** Only the public surface is described; private members are never read or called. */
export interface AddonLike {
  id?: unknown;
  version?: unknown;
  type?: unknown;
  isActive?: unknown;
  isEnabled?: unknown;
  userDisabled?: unknown;
  appDisabled?: unknown;
  disable?: unknown;
  enable?: unknown;
  uninstall?: unknown;
}

export interface AddonManagerLike {
  getAddonByID(id: string): Promise<unknown>;
}

export interface AddonManagerEnv {
  /** `ChromeUtils` of the plugin scope, or null when the scope has none. */
  chromeUtils?: unknown;
  /** A bare `AddonManager` global, if some future Zotero exposes one. */
  scopeAddonManager?: unknown;
}

export interface AddonManagerFacts {
  available: boolean;
  via: 'scope-global' | 'chromeutils.importESModule' | null;
  moduleURI: string | null;
  getAddonByID: 'function' | 'missing';
  reason: string | null;
  error: string | null;
}

export interface AddonManagerProbe extends AddonManagerFacts {
  addonManager: AddonManagerLike | null;
}

function hasGetAddonByID(value: unknown): value is AddonManagerLike {
  return typeof (value as { getAddonByID?: unknown } | null | undefined)?.getAddonByID === 'function';
}

/**
 * Resolve `AddonManager` through public APIs only.
 *
 * Order: a bare global (if it ever exists) → `ChromeUtils.importESModule` of the Gecko
 * module. `ChromeUtils.import` is deliberately **not** used: Zotero shims it and warns
 * that it was removed, so relying on it would be a bypass of the supported path.
 */
export function loadAddonManager(env: AddonManagerEnv): AddonManagerProbe {
  const scope = env.scopeAddonManager;
  if (scope && hasGetAddonByID(scope)) {
    return {
      available: true,
      via: 'scope-global',
      moduleURI: null,
      getAddonByID: 'function',
      reason: null,
      error: null,
      addonManager: scope,
    };
  }

  const chromeUtils = env.chromeUtils as { importESModule?: unknown } | null | undefined;
  if (!chromeUtils || typeof chromeUtils.importESModule !== 'function') {
    return {
      available: false,
      via: null,
      moduleURI: null,
      getAddonByID: 'missing',
      reason:
        '插件作用域内既没有 AddonManager 全局，也没有 ChromeUtils.importESModule；' +
        'AddonManager 公共 API 不可用（unsupported，不绕过）',
      error: null,
      addonManager: null,
    };
  }

  try {
    const module = (chromeUtils.importESModule as (uri: string) => unknown)(ADDON_MANAGER_MODULE) as
      | Record<string, unknown>
      | null
      | undefined;
    const manager = module?.AddonManager;
    if (!hasGetAddonByID(manager)) {
      return {
        available: false,
        via: 'chromeutils.importESModule',
        moduleURI: ADDON_MANAGER_MODULE,
        getAddonByID: 'missing',
        reason: `已导入 ${ADDON_MANAGER_MODULE}，但没有可用的 AddonManager.getAddonByID`,
        error: null,
        addonManager: null,
      };
    }
    return {
      available: true,
      via: 'chromeutils.importESModule',
      moduleURI: ADDON_MANAGER_MODULE,
      getAddonByID: 'function',
      reason: null,
      error: null,
      addonManager: manager,
    };
  } catch (error) {
    return {
      available: false,
      via: 'chromeutils.importESModule',
      moduleURI: ADDON_MANAGER_MODULE,
      getAddonByID: 'missing',
      reason: `导入 ${ADDON_MANAGER_MODULE} 失败（unsupported，不绕过）`,
      error: String(error),
      addonManager: null,
    };
  }
}

export interface AddonFacts {
  found: boolean;
  id: string | null;
  version: string | null;
  type: string | null;
  isActive: boolean | null;
  isEnabled: boolean | null;
  userDisabled: boolean | null;
  appDisabled: boolean | null;
  methods: { disable: string; enable: string; uninstall: string };
  error: string | null;
}

function asString(value: unknown): string | null {
  if (typeof value === 'string') return value;
  if (value === undefined || value === null) return null;
  return String(value);
}

function asBoolean(value: unknown): boolean | null {
  return typeof value === 'boolean' ? value : null;
}

function summarizeValue(value: unknown): string {
  if (value === undefined) return 'undefined';
  if (value === null) return 'null';
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value);
  }
  try {
    return JSON.stringify(value) ?? String(value);
  } catch {
    return String(value);
  }
}

const EMPTY_ADDON: AddonFacts = {
  found: false,
  id: null,
  version: null,
  type: null,
  isActive: null,
  isEnabled: null,
  userDisabled: null,
  appDisabled: null,
  methods: { disable: 'undefined', enable: 'undefined', uninstall: 'undefined' },
  error: null,
};

/** Read-only description of the addon object; never calls a method. */
export function describeAddon(addon: unknown): AddonFacts {
  if (!addon || typeof addon !== 'object') return { ...EMPTY_ADDON };
  try {
    const record = addon as Record<string, unknown>;
    return {
      found: true,
      id: asString(record.id),
      version: asString(record.version),
      type: asString(record.type),
      isActive: asBoolean(record.isActive),
      isEnabled: asBoolean(record.isEnabled),
      userDisabled: asBoolean(record.userDisabled),
      appDisabled: asBoolean(record.appDisabled),
      methods: {
        disable: typeof record.disable,
        enable: typeof record.enable,
        uninstall: typeof record.uninstall,
      },
      error: null,
    };
  } catch (error) {
    return { ...EMPTY_ADDON, found: true, error: String(error) };
  }
}

export interface LifecycleDeps {
  pluginId: string;
  action: LifecycleAction;
  addonManagerEnv: AddonManagerEnv;
  /** The plugin's own `shutdown()`; only used by `self_shutdown`. */
  shutdownPlugin?: () => void;
  diagnostics: () => Record<string, unknown>;
  /** Main-window residue facts (menu / tabs / standalone window / host). */
  inspectResidue: () => Record<string, unknown>;
}

export interface PreparedLifecycleAction {
  action: LifecycleAction;
  pluginId: string;
  willExecute: boolean;
  status: 'planned' | 'skipped' | 'unsupported';
  reason: string | null;
  method: 'shutdown' | 'addon.disable' | 'addon.uninstall' | null;
  addonManager: AddonManagerFacts;
  addon: AddonFacts | null;
  addonHandle: AddonLike | null;
  addonManagerHandle: AddonManagerLike | null;
}

function factsOnly(probe: AddonManagerProbe): AddonManagerFacts {
  return {
    available: probe.available,
    via: probe.via,
    moduleURI: probe.moduleURI,
    getAddonByID: probe.getAddonByID,
    reason: probe.reason,
    error: probe.error,
  };
}

/**
 * Read-only planning step: probe the AddonManager API, look the current addon up and
 * decide whether the requested action can be executed **through public API only**.
 *
 * Nothing is mutated here, so the caller can flush the report before any removal.
 */
export async function prepareLifecycleAction(deps: LifecycleDeps): Promise<PreparedLifecycleAction> {
  const probe = loadAddonManager(deps.addonManagerEnv ?? {});
  let addonFacts: AddonFacts | null = null;
  let addonHandle: AddonLike | null = null;

  if (probe.addonManager) {
    try {
      const addon = await probe.addonManager.getAddonByID(deps.pluginId);
      addonFacts = describeAddon(addon);
      addonHandle = addon && typeof addon === 'object' ? (addon as AddonLike) : null;
    } catch (error) {
      addonFacts = { ...EMPTY_ADDON, error: String(error) };
    }
  }

  const base = {
    action: deps.action,
    pluginId: deps.pluginId,
    addonManager: factsOnly(probe),
    addon: addonFacts,
    addonHandle,
    addonManagerHandle: probe.addonManager,
  };

  if (deps.action === 'none') {
    return { ...base, willExecute: false, status: 'skipped', reason: 'lifecycleAction=none', method: null };
  }

  if (deps.action === 'self_shutdown') {
    if (typeof deps.shutdownPlugin !== 'function') {
      return {
        ...base,
        willExecute: false,
        status: 'unsupported',
        reason: '宿主没有提供 shutdownPlugin（unsupported）',
        method: null,
      };
    }
    return { ...base, willExecute: true, status: 'planned', reason: null, method: 'shutdown' };
  }

  if (!probe.available) {
    return {
      ...base,
      willExecute: false,
      status: 'unsupported',
      reason: probe.reason ?? 'AddonManager 公共 API 不可用（unsupported）',
      method: null,
    };
  }

  if (!addonHandle || !addonFacts?.found) {
    return {
      ...base,
      willExecute: false,
      status: 'unsupported',
      reason: `AddonManager.getAddonByID("${deps.pluginId}") 没有返回当前插件（unsupported，不绕过）`,
      method: null,
    };
  }

  const methodName = deps.action === 'disable' ? 'disable' : 'uninstall';
  const method = (addonHandle as Record<string, unknown>)[methodName];
  if (typeof method !== 'function') {
    return {
      ...base,
      willExecute: false,
      status: 'unsupported',
      reason: `addon.${methodName} 不是函数（unsupported，不 monkey-patch、不绕过）`,
      method: `addon.${methodName}` as PreparedLifecycleAction['method'],
    };
  }

  return {
    ...base,
    willExecute: true,
    status: 'planned',
    reason: null,
    method: `addon.${methodName}` as PreparedLifecycleAction['method'],
  };
}

export interface LifecycleExecution {
  status: 'executed' | 'failed' | 'unsupported' | 'skipped';
  method: string | null;
  calledAt: string;
  finishedAt: string;
  callResult: { ok: boolean; value: string | null; error: string | null };
  postAction: Record<string, unknown> | null;
  error: string | null;
}

async function collectPostState(
  deps: LifecycleDeps,
  prepared: PreparedLifecycleAction,
): Promise<Record<string, unknown>> {
  const post: Record<string, unknown> = { at: new Date().toISOString() };
  try {
    post.diagnostics = deps.diagnostics();
  } catch (error) {
    post.diagnosticsError = String(error);
  }
  try {
    post.residue = deps.inspectResidue();
  } catch (error) {
    post.residueError = String(error);
  }
  if (prepared.addonManagerHandle) {
    try {
      post.addon = describeAddon(await prepared.addonManagerHandle.getAddonByID(deps.pluginId));
    } catch (error) {
      post.addonError = String(error);
    }
  }
  const lifecycle = (post.diagnostics as { lifecycle?: unknown } | undefined)?.lifecycle;
  post.pluginShutdownObserved = Array.isArray(lifecycle)
    ? lifecycle.some((event) => String(event).startsWith('shutdown'))
    : null;
  return post;
}

/**
 * Perform the planned action. **The report must already be on disk.**
 *
 * `disable` / `uninstall` are delegated to the AddonManager addon object, which makes
 * Zotero call this plugin's own bootstrap `shutdown` (and `uninstall`) — this module
 * never calls `shutdownPlugin` itself for those two actions, so the real framework
 * path is what gets measured.
 */
export async function executeLifecycleAction(
  deps: LifecycleDeps,
  prepared: PreparedLifecycleAction,
): Promise<LifecycleExecution> {
  const calledAt = new Date().toISOString();

  if (!prepared.willExecute) {
    return {
      status: prepared.status === 'planned' ? 'skipped' : prepared.status,
      method: prepared.method,
      calledAt,
      finishedAt: calledAt,
      callResult: { ok: false, value: null, error: null },
      postAction: null,
      error: null,
    };
  }

  let status: LifecycleExecution['status'] = 'executed';
  let error: string | null = null;
  let callResult: LifecycleExecution['callResult'] = { ok: false, value: null, error: null };

  try {
    if (prepared.method === 'shutdown') {
      deps.shutdownPlugin?.();
      callResult = { ok: true, value: 'shutdown() 已调用', error: null };
    } else {
      const addon = prepared.addonHandle as Record<string, unknown>;
      const methodName = prepared.method === 'addon.disable' ? 'disable' : 'uninstall';
      const method = addon[methodName] as (this: unknown, arg?: unknown) => unknown;
      // Called with no argument: `disable()` → user-disabled now, `uninstall()` → immediate
      // uninstall (the XPI is removed, the profile entry is dropped).
      const value = await method.call(addon);
      callResult = { ok: true, value: summarizeValue(value), error: null };
    }
  } catch (caught) {
    status = 'failed';
    error = String(caught);
    callResult = { ok: false, value: null, error: String(caught) };
  }

  // `dialog.close()`, menu disposal and bootstrap shutdown complete asynchronously.
  // Sampling immediately would report a closed window as still open and a removed host
  // as still attached, so give the framework one short settle window first.
  await new Promise<void>((resolve) => setTimeout(resolve, 500));

  const postAction = await collectPostState(deps, prepared);
  return {
    status,
    method: prepared.method,
    calledAt,
    finishedAt: new Date().toISOString(),
    callResult,
    postAction,
    error,
  };
}
