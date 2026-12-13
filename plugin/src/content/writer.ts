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
): Promise<WriteReceipt> {
  if (!isRequest(request)) throw new Error('write request is incomplete');

  const item = new host.Item('journalArticle');
  item.setField('title', request.title);
  if (request.arxivId) {
    item.setField('archiveID', `arXiv:${request.arxivId}`);
    item.setField('url', `https://arxiv.org/abs/${request.arxivId}`);
    item.setField('libraryCatalog', 'arXiv');
    item.setField('repository', 'arXiv');
  }
  if (request.venue) item.setField('publicationTitle', request.venue);
  if (request.date) item.setField('date', request.date);
  for (const tag of request.tags ?? []) item.addTag?.(tag, 0);
  await item.saveTx();

  const attachments: WriteReceipt['attachments'] = [];
  for (const entry of request.attachments) {
    const child = await host.Attachments.importFromFile({
      file: entry.path,
      parentItemID: item.id,
      title: entry.title,
    });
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
