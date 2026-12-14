/**
 * In-plugin write path.
 *
 * The Worker's own writer talks to the local HTTP API, which needs a write key and
 * therefore an authorization dialog on every fresh Zotero instance. The plugin is
 * already inside Zotero, so it can create the item and its attachments directly and
 * report the live ids back; `write.complete` then finishes the Job exactly as an
 * HTTP write would.
 *
 * No DOM and no direct Zotero import here: the host is injected, so the unit tests
 * can drive a fake that records every call.
 */

export interface WriteAttachment {
  role: string;
  path: string;
  title?: string;
  pages?: number | null;
}

export interface WriteRequest {
  jobId: string;
  candidateId?: string;
  title: string;
  arxivId?: string | null;
  venue?: string | null;
  date?: string | null;
  tags?: string[];
  collections?: string[];
  note?: { path: string } | null;
  attachments: WriteAttachment[];
}

export interface WriteReceipt {
  jobId: string;
  item: {
    itemKey: string;
    itemId: number;
    version?: number;
    itemType: string;
    title: string;
  };
  attachments: Array<{ role: string; itemKey: string; itemId: number }>;
}

interface ItemLike {
  id: number;
  key?: string;
  version?: number;
  setField(field: string, value: string): void;
  addTag?(tag: string, type?: number): void;
  setNote?(note: string): void;
  parentItemID?: number;
  saveTx(): Promise<unknown>;
}

export interface WriteHost {
  Item: new (itemType: string) => ItemLike;
  Attachments: {
    importFromFile(options: { file: string; parentItemID?: number; title?: string }): Promise<ItemLike>;
  };
  File?: { getContentsAsync(path: string): Promise<string> };
  logError?(error: unknown): void;
}

function isRequest(value: unknown): value is WriteRequest {
  if (typeof value !== 'object' || value === null) return false;
  const request = value as WriteRequest;
  return (typeof request.jobId === 'string' && request.jobId.length > 0
    && typeof request.title === 'string' && request.title.length > 0
    && Array.isArray(request.attachments) && request.attachments.length > 0
    && request.attachments.every((entry) => typeof entry?.role === 'string'
      && typeof entry?.path === 'string' && entry.path.length > 0));
}

/** Parse one request file; malformed input is reported, never guessed at. */
export function parseWriteRequest(raw: unknown): WriteRequest | null {
  if (typeof raw === 'string') {
    try {
      raw = JSON.parse(raw);
    } catch {
      return null;
    }
  }
  return isRequest(raw) ? (raw as WriteRequest) : null;
}

/**
 * Create the parent item, its note and one attachment per role, then return the
 * ids the Worker needs. Attachments are matched by import order, which is the same
 * order they appear in the request.
 */
export async function applyWriteRequest(
  host: WriteHost,
  request: WriteRequest,
  readNote?: (path: string) => Promise<string>,
  trace?: (message: string) => void,
): Promise<WriteReceipt> {
  if (!isRequest(request)) throw new Error('write request is incomplete');

  // A preprint is the Zotero type that actually owns archiveID/repository; a
  // journalArticle rejects those field names outright.
  const itemType = request.arxivId ? 'preprint' : 'journalArticle';
  const item = new host.Item(itemType);
  const put = (field: string, value: string | null | undefined): void => {
    if (!value) return;
    try {
      item.setField(field, value);
    } catch (error) {
      // A field the item type does not own must never abort the write.
      trace?.(`ignored field ${field}: ${String(error)}`);
    }
  };
  put('title', request.title);
  if (request.arxivId) {
    put('archiveID', `arXiv:${request.arxivId}`);
    put('url', `https://arxiv.org/abs/${request.arxivId}`);
    put('libraryCatalog', 'arXiv');
    put('repository', 'arXiv');
  }
  if (request.venue) {
    put('publicationTitle', request.venue);
    put('repository', request.venue);
  }
  put('date', request.date);
  for (const tag of request.tags ?? []) item.addTag?.(tag, 0);
  trace?.('saving item');
  await item.saveTx();
  trace?.(`saved item ${item.key ?? item.id}`);

  const attachments: WriteReceipt['attachments'] = [];
  for (const entry of request.attachments) {
    trace?.(`importing ${entry.role} ${entry.path}`);
    const child = await host.Attachments.importFromFile({
      file: entry.path,
      parentItemID: item.id,
      title: entry.title,
    });
    trace?.(`imported ${entry.role} -> ${child.key ?? child.id}`);
    attachments.push({ role: entry.role, itemKey: String(child.key ?? ''), itemId: child.id });
  }

  if (request.note?.path) {
    const reader = readNote ?? (host.File ? (path: string) => host.File!.getContentsAsync(path) : null);
    if (reader) {
      const html = await reader(request.note.path);
      const note = new host.Item('note');
      note.setNote?.(html);
      note.parentItemID = item.id;
      await note.saveTx();
    }
  }

  if (!item.id || !item.key) throw new Error('Zotero did not return the new item id/key');
  return {
    jobId: request.jobId,
    item: {
      itemKey: String(item.key),
      itemId: item.id,
      version: typeof item.version === 'number' ? item.version : undefined,
      itemType: 'journalArticle',
      title: request.title,
    },
    attachments,
  };
}

export function writeCompletePayload(receipt: WriteReceipt): Record<string, unknown> {
  return {
    jobId: receipt.jobId,
    item: receipt.item,
    attachments: receipt.attachments,
  };
}
