/**
 * `FsLike` over Gecko's IOUtils, used by FileBridge inside Zotero.
 *
 * Writes go to `<name>.tmp` first and are then moved into place, so a reader never
 * sees a half-written command file (contracts/README.md rule 1).
 */

import type { FsLike } from '../bridge/fileBridge';
import { ioUtils, pathUtils } from './zotero';

export class ZoteroFs implements FsLike {
  async list(dir: string): Promise<string[]> {
    const io = ioUtils();
    let children: string[];
    try {
      children = await io.getChildren(dir);
    } catch {
      return [];
    }
    return children.map((child) => pathUtils().filename(child));
  }

  async readText(path: string): Promise<string> {
    return ioUtils().readUTF8(path);
  }

  async writeTextAtomic(path: string, content: string): Promise<void> {
    const io = ioUtils();
    const tmp = `${path}.tmp`;
    await io.writeUTF8(tmp, content);
    await io.move(tmp, path);
  }

  async exists(path: string): Promise<boolean> {
    return ioUtils().exists(path);
  }
}
