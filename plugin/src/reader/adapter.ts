/**
 * The single ReaderAdapter of the plugin (FE-51 / S-04).
 *
 * Hard rules:
 *  - it only ever opens an **explicit** `attachmentId` taken from an Artifact;
 *  - it never resolves a "best attachment", never walks to a parent item and never
 *    guesses which PDF is which;
 *  - the original and the bilingual PDF are two different attachmentIds and can never
 *    be substituted for each other (role must match);
 *  - a missing / deleted / non-PDF attachment is a structured failure, not a crash.
 */

import type { Artifact } from '../contracts/types';

export type PdfRole = 'original_pdf' | 'bilingual_pdf';

export type ReaderFailureReason =
  | 'missing_attachment_id'
  | 'invalid_attachment_id'
  | 'role_mismatch'
  | 'attachment_not_found'
  | 'attachment_deleted'
  | 'not_pdf_attachment'
  | 'attachment_key_mismatch'
  | 'open_failed';

export interface AttachmentProbe {
  attachmentId: number;
  attachmentKey: string | null;
  exists: boolean;
  deleted: boolean;
  isAttachment: boolean;
  isPDF: boolean;
}

/**
 * Minimal surface the adapter needs from Zotero.
 * Deliberately has **no** best-attachment lookup.
 */
export interface ZoteroReaderApi {
  probeAttachment(attachmentId: number): Promise<AttachmentProbe | null>;
  openPdf(attachmentId: number): Promise<void>;
}

export interface ReaderOpenResult {
  ok: boolean;
  role: PdfRole;
  attachmentId: number | null;
  attachmentKey: string | null;
  reason: ReaderFailureReason | null;
}

export interface AttachmentTarget {
  attachmentId: number | null;
  attachmentKey: string | null;
}

function failure(role: PdfRole, target: AttachmentTarget, reason: ReaderFailureReason): ReaderOpenResult {
  return {
    ok: false,
    role,
    attachmentId: typeof target.attachmentId === 'number' ? target.attachmentId : null,
    attachmentKey: target.attachmentKey ?? null,
    reason,
  };
}

export class ExplicitAttachmentReader {
  constructor(private readonly api: ZoteroReaderApi) {}

  /** Open by explicit id. `null` / non-integer ids are refused before touching Zotero. */
  async open(role: PdfRole, target: AttachmentTarget): Promise<ReaderOpenResult> {
    const id = target.attachmentId;
    if (id === null || id === undefined) return failure(role, target, 'missing_attachment_id');
    if (!Number.isInteger(id) || id <= 0) return failure(role, target, 'invalid_attachment_id');

    let probe: AttachmentProbe | null;
    try {
      probe = await this.api.probeAttachment(id);
    } catch {
      return failure(role, target, 'attachment_not_found');
    }
    if (!probe || !probe.exists) return failure(role, target, 'attachment_not_found');
    if (probe.deleted) return failure(role, target, 'attachment_deleted');
    if (!probe.isAttachment || !probe.isPDF) return failure(role, target, 'not_pdf_attachment');
    if (target.attachmentKey && probe.attachmentKey && target.attachmentKey !== probe.attachmentKey) {
      return failure(role, target, 'attachment_key_mismatch');
    }

    try {
      await this.api.openPdf(id);
    } catch {
      return failure(role, target, 'open_failed');
    }

    return { ok: true, role, attachmentId: id, attachmentKey: probe.attachmentKey, reason: null };
  }

  /**
   * Open the artifact of a Job. The role of the artifact must match the requested
   * role, so the "original" button can never open the bilingual PDF and vice versa.
   */
  async openArtifact(artifact: Artifact, role: PdfRole): Promise<ReaderOpenResult> {
    if (artifact.role !== role) {
      return failure(role, { attachmentId: artifact.attachmentId, attachmentKey: artifact.attachmentKey }, 'role_mismatch');
    }
    return this.open(role, { attachmentId: artifact.attachmentId, attachmentKey: artifact.attachmentKey });
  }
}
