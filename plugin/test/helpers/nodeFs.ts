import { access, mkdir, readdir, readFile, rename, writeFile } from 'node:fs/promises';
import path from 'node:path';
import type { FsLike } from '../../src/bridge/fileBridge';

/** Node-backed `FsLike` for FileBridge tests (atomic tmp + rename, like the Zotero one). */
export function nodeFs(): FsLike {
  return {
    async list(dir: string): Promise<string[]> {
      try {
        const entries = await readdir(dir, { withFileTypes: true });
        return entries.filter((entry) => entry.isFile()).map((entry) => entry.name);
      } catch {
        return [];
      }
    },
    async readText(file: string): Promise<string> {
      return readFile(file, 'utf8');
    },
    async writeTextAtomic(file: string, content: string): Promise<void> {
      const tmp = `${file}.tmp`;
      await mkdir(path.dirname(file), { recursive: true });
      await writeFile(tmp, content, 'utf8');
      await rename(tmp, file);
    },
    async exists(file: string): Promise<boolean> {
      try {
        await access(file);
        return true;
      } catch {
        return false;
      }
    },
  };
}
