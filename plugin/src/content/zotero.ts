/**
 * Minimal typed view of the Zotero 10 globals used by the plugin.
 *
 * Only what M0 needs is declared; nothing here is a general Zotero SDK. The real
 * behaviour of every API used below was checked against the installed
 * Zotero 10.0.10 `omni.ja` (see M0_EVIDENCE.md).
 */

export interface ZoteroItem {
  id: number;
  key: string;
  deleted: boolean;
  version?: number;
  parentItemID?: number;
  isAttachment(): boolean;
  isPDFAttachment(): boolean;
  isRegularItem(): boolean;
  getField?(field: string): string;
  addTag?(tag: string, type?: number): void;
  setNote?(note: string): void;
  saveTx?(): Promise<unknown>;
}

/** A newly constructed, not-yet-saved item (`new Zotero.Item(type)`). */
export interface ZoteroNewItem {
  id: number;
  key?: string;
  version?: number;
  parentItemID?: number;
  setField(field: string, value: string): void;
  addTag?(tag: string, type?: number): void;
  setNote?(note: string): void;
  saveTx(): Promise<unknown>;
}

export interface ZoteroTabsAddOptions {
  id?: string;
  type: string;
  data?: Record<string, unknown>;
  title?: string;
  index?: number;
  select?: boolean;
  onClose?: () => void;
  preventJumpback?: boolean;
}

export interface ZoteroTabsApi {
  add(options: ZoteroTabsAddOptions): { id: string; container: Element };
  close(ids: string | string[]): void;
  select(id: string, reopening?: boolean, options?: Record<string, unknown>): void;
  /** Internal, read-only use for diagnostics and duplicate-tab prevention. */
  _tabs?: Array<{ id: string; type: string; title?: string; data?: Record<string, unknown> }>;
}

export interface ZoteroMenuManager {
  registerMenu(options: Record<string, unknown>): string | false;
  unregisterMenu(menuID: string): boolean;
}

export interface ZoteroWindow {
  document: Document;
  closed?: boolean;
  close?(): void;
  Zotero_Tabs?: ZoteroTabsApi;
  MozXULElement?: { insertFTLIfNeeded(ftl: string): void };
  openDialog(url: string, name?: string, features?: string, ...args: unknown[]): Window | null;
  PaperLoopHost?: unknown;
}

export interface ZoteroGlobal {
  version: string;
  initializationPromise?: Promise<unknown>;
  unlockPromise?: Promise<unknown>;
  uiReadyPromise?: Promise<unknown>;
  getMainWindow(): ZoteroWindow | null;
  getMainWindows?(): ZoteroWindow[];
  /**
   * Opens another `navigator:browser` window (`xpcom/zotero.js`, used by the command
   * line handler). Only read-only use: the spike opens one and closes it again.
   */
  openMainWindow?(): unknown;
  debug(message: string, level?: number): void;
  logError(error: unknown): void;
  Prefs: {
    get(pref: string, global?: boolean): unknown;
    set(pref: string, value: unknown, global?: boolean): void;
    clear(pref: string, global?: boolean): void;
  };
  Items: {
    get(id: number): ZoteroItem | null | false;
    exists?(id: number): boolean;
  };
  Reader: {
    open(
      itemID: number,
      location?: unknown,
      options?: Record<string, unknown>,
    ): Promise<unknown>;
  };
  MenuManager?: ZoteroMenuManager;
  Utilities?: { randomString(length?: number): string };
  DataDirectory?: { dir: string };
  File?: {
    getContentsAsync(path: string): Promise<string>;
    putContents?(path: string, content: string): Promise<void>;
  };
  Attachments?: {
    importFromFile(options: { file: string; parentItemID?: number; title?: string }): Promise<ZoteroItem>;
    /** Exists in Zotero; the ReaderAdapter must never call it. */
    getBestAttachment?: (itemID: number) => Promise<ZoteroItem | false>;
  };
  Item?: new (itemType: string) => ZoteroNewItem;
}

/** Zotero is a bare global inside a plugin scope; never use `globalThis.Zotero`. */
declare const Zotero: ZoteroGlobal;

export function zotero(): ZoteroGlobal {
  if (typeof Zotero === 'undefined') {
    throw new Error('Zotero global is not available in this scope');
  }
  return Zotero;
}

export function hasZotero(): boolean {
  return typeof Zotero !== 'undefined';
}

/** Gecko file APIs (present in Zotero 10 / Gecko 140). */
declare const IOUtils: {
  readUTF8(path: string): Promise<string>;
  writeUTF8(path: string, data: string, options?: { mode?: 'overwrite' | 'append' | 'create' }): Promise<number>;
  exists(path: string): Promise<boolean>;
  getChildren(path: string): Promise<string[]>;
  makeDirectory(path: string, options?: { ignoreExisting?: boolean }): Promise<void>;
  move(source: string, destination: string): Promise<void>;
};

declare const PathUtils: {
  join(...parts: string[]): string;
  filename(path: string): string;
};

export function ioUtils(): typeof IOUtils {
  if (typeof IOUtils === 'undefined') throw new Error('IOUtils is not available');
  return IOUtils;
}

export function pathUtils(): typeof PathUtils {
  if (typeof PathUtils === 'undefined') throw new Error('PathUtils is not available');
  return PathUtils;
}

/**
 * `ChromeUtils` as seen by the plugin scope (Zotero injects it into every plugin scope
 * and shims the removed `ChromeUtils.import` onto `importESModule`).
 *
 * Returned as `unknown` on purpose: the lifecycle probe only ever calls the public
 * `importESModule`, and the caller decides what to do when it is missing.
 */
declare const ChromeUtils:
  | {
      importESModule?(uri: string): unknown;
      /** Removed in Gecko 140; Zotero shims it and warns. Never used by this plugin. */
      import?(uri: string): unknown;
    }
  | undefined;

/** A bare `AddonManager` global, if a future Zotero ever exposes one to plugins. */
declare const AddonManager: { getAddonByID?(id: string): Promise<unknown> } | undefined;

export function scopeChromeUtils(): unknown {
  return typeof ChromeUtils === 'undefined' ? null : ChromeUtils;
}

export function scopeAddonManager(): unknown {
  return typeof AddonManager === 'undefined' ? null : AddonManager;
}
