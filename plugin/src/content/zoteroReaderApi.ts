/**
 * Real Zotero implementation of `ZoteroReaderApi`.
 *
 * It resolves an attachment **by its numeric id only**. There is deliberately no
 * best-attachment lookup anywhere in this file: `Zotero.Attachments.getBestAttachment`
 * exists in Zotero and must never be used for the original / bilingual buttons.
 */

import type { AttachmentProbe, ZoteroReaderApi } from '../reader/adapter';
import type { ZoteroGlobal } from './zotero';

export class ZoteroReaderAdapter implements ZoteroReaderApi {
  constructor(private readonly zotero: ZoteroGlobal) {}

  async probeAttachment(attachmentId: number): Promise<AttachmentProbe | null> {
    const item = this.zotero.Items.get(attachmentId);
    if (!item) return null;
    let exists = true;
    try {
      if (typeof this.zotero.Items.exists === 'function') {
        exists = this.zotero.Items.exists(attachmentId);
      }
    } catch {
      exists = false;
    }
    return {
      attachmentId: item.id,
      attachmentKey: item.key ?? null,
      exists,
      deleted: Boolean(item.deleted),
      isAttachment: safeCall(() => item.isAttachment()),
      isPDF: safeCall(() => item.isPDFAttachment()),
    };
  }

  async openPdf(attachmentId: number): Promise<void> {
    // allowDuplicate:false reuses an existing reader tab for the same attachment id.
    await this.zotero.Reader.open(attachmentId, null, { allowDuplicate: false });
  }
}

function safeCall(fn: () => boolean): boolean {
  try {
    return Boolean(fn());
  } catch {
    return false;
  }
}
