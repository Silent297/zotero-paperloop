/**
 * Tiny file log for the plugin.
 *
 * Zotero.debug only reaches a console that nobody has open in production, and the
 * gate probe is a one-shot report. When the headless writer fails there is otherwise
 * no trace at all, so every lifecycle decision writes one line here.
 *
 * Writes go through `IOUtils.writeUTF8` (the primitive the FileBridge already uses)
 * because the atomic tmp+move helper refuses an existing target - which is exactly
 * the append case - and `Zotero.File.putContents` is not present in every build.
 *
 * Failures are swallowed on purpose: logging must never break the workbench.
 */

import { ioUtils } from './zotero';

let logPath: string | null = null;

/**
 * Zotero's file API only accepts native separators on Windows; a path built with a
 * mix of `/` and `\` fails with NS_ERROR_FILE_UNRECOGNIZED_PATH.
 */
export function nativePath(path: string): string {
  const windows = /^[A-Za-z]:[\\/]/.test(path) || path.startsWith('\\\\');
  return windows ? path.replace(/\//g, '\\') : path;
}

export function setLogPath(path: string | null): void {
  logPath = path === null ? null : nativePath(path);
}

export function getLogPath(): string | null {
  return logPath;
}

export async function appendLine(path: string, line: string): Promise<void> {
  const io = ioUtils();
  try {
    // Append mode keeps concurrent writers from clobbering each other; the fallback
    // below is only for builds whose IOUtils predates the option.
    await io.writeUTF8(path, line, { mode: 'append' });
    return;
  } catch {
    /* fall through to read+write */
  }
  let existing = '';
  try {
    if (await io.exists(path)) existing = await io.readUTF8(path);
  } catch {
    existing = '';
  }
  const kept = existing.length > 64_000 ? existing.slice(-32_000) : existing;
  await io.writeUTF8(path, kept + line);
}

let queue: Promise<void> = Promise.resolve();

export function plog(message: string): void {
  if (!logPath) return;
  const target = logPath;
  const line = `${new Date().toISOString()} ${message}\n`;
  // Serialise appends: two refreshes overlapping must not reorder or drop lines.
  queue = queue.then(() => appendLine(target, line)).catch(() => undefined);
}
