/**
 * In-memory ReaderApi used by the fake workbench and by unit tests.
 *
 * It also carries a `getBestAttachment` trap: the adapter must never call it, and the
 * tests assert that. This is how "never use bestAttachment" is verified without a real
 * Zotero library.
 */

import type { AttachmentProbe, PdfRole, ZoteroReaderApi } from './adapter';

export interface FakeAttachment extends AttachmentProbe {
  label: string;
  role: PdfRole | 'other';
}

export class FakeReaderApi implements ZoteroReaderApi {
  readonly attachments = new Map<number, FakeAttachment>();
  readonly opened: number[] = [];
  readonly probeCalls: number[] = [];
  bestAttachmentCalls = 0;
  /** When true, `openPdf` rejects (simulates a reader failure). */
  failOpen = false;

  add(attachment: FakeAttachment): this {
    this.attachments.set(attachment.attachmentId, attachment);
    return this;
  }

  /** Trap: any use of best-attachment resolution is a bug. */
  async getBestAttachment(): Promise<never> {
    this.bestAttachmentCalls += 1;
    throw new Error('bestAttachment must never be used by the ReaderAdapter');
  }

  async probeAttachment(attachmentId: number): Promise<AttachmentProbe | null> {
    this.probeCalls.push(attachmentId);
    const found = this.attachments.get(attachmentId);
    if (!found) return null;
    return {
      attachmentId: found.attachmentId,
      attachmentKey: found.attachmentKey,
      exists: found.exists,
      deleted: found.deleted,
      isAttachment: found.isAttachment,
      isPDF: found.isPDF,
    };
  }

  async openPdf(attachmentId: number): Promise<void> {
    if (this.failOpen) throw new Error('synthetic reader failure');
    this.opened.push(attachmentId);
  }
}

/** The two synthetic attachments of the `ready` fixture (ids 102 / 103). */
export function seedReadyAttachments(api: FakeReaderApi): FakeReaderApi {
  api.add({
    attachmentId: 102,
    attachmentKey: 'BBBBBBBB',
    exists: true,
    deleted: false,
    isAttachment: true,
    isPDF: true,
    label: '原文 PDF（合成）',
    role: 'original_pdf',
  });
  api.add({
    attachmentId: 103,
    attachmentKey: 'CCCCCCCC',
    exists: true,
    deleted: false,
    isAttachment: true,
    isPDF: true,
    label: '双语 PDF（合成）',
    role: 'bilingual_pdf',
  });
  return api;
}
