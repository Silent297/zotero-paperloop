import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { ExplicitAttachmentReader } from '../src/reader/adapter';
import { FakeReaderApi, seedReadyAttachments } from '../src/reader/fakeReader';
import { FIXTURES } from '../src/fixtures';
import type { Artifact } from '../src/contracts/types';

function api(): FakeReaderApi {
  return seedReadyAttachments(new FakeReaderApi());
}

describe('ReaderAdapter (explicit attachmentId only)', () => {
  test('the original and the bilingual PDF open two different attachments', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);

    const original = await reader.open('original_pdf', { attachmentId: 102, attachmentKey: 'BBBBBBBB' });
    const bilingual = await reader.open('bilingual_pdf', { attachmentId: 103, attachmentKey: 'CCCCCCCC' });

    assert.equal(original.ok, true);
    assert.equal(bilingual.ok, true);
    assert.deepEqual(fake.opened, [102, 103]);
    assert.deepEqual(fake.probeCalls, [102, 103]);
  });

  test('a null attachmentId is refused without touching Zotero', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);

    const result = await reader.open('original_pdf', { attachmentId: null, attachmentKey: null });

    assert.equal(result.ok, false);
    assert.equal(result.reason, 'missing_attachment_id');
    assert.deepEqual(fake.probeCalls, []);
    assert.deepEqual(fake.opened, []);
  });

  test('a non-integer or non-positive attachmentId is refused', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);

    for (const attachmentId of [0, -3, 1.5]) {
      const result = await reader.open('bilingual_pdf', { attachmentId, attachmentKey: null });
      assert.equal(result.ok, false);
      assert.equal(result.reason, 'invalid_attachment_id');
    }
    assert.deepEqual(fake.probeCalls, []);
  });

  test('a missing attachment is a structured failure', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);

    const result = await reader.open('original_pdf', { attachmentId: 999, attachmentKey: null });

    assert.equal(result.ok, false);
    assert.equal(result.reason, 'attachment_not_found');
    assert.deepEqual(fake.opened, []);
  });

  test('a deleted attachment and a non-PDF attachment are distinguished', async () => {
    const fake = api();
    fake.add({
      attachmentId: 200,
      attachmentKey: 'DDDDDDDD',
      exists: true,
      deleted: true,
      isAttachment: true,
      isPDF: true,
      label: '已删除',
      role: 'other',
    });
    fake.add({
      attachmentId: 201,
      attachmentKey: 'EEEEEEEE',
      exists: true,
      deleted: false,
      isAttachment: true,
      isPDF: false,
      label: '不是 PDF',
      role: 'other',
    });
    const reader = new ExplicitAttachmentReader(fake);

    const deleted = await reader.open('original_pdf', { attachmentId: 200, attachmentKey: null });
    const notPdf = await reader.open('original_pdf', { attachmentId: 201, attachmentKey: null });

    assert.equal(deleted.reason, 'attachment_deleted');
    assert.equal(notPdf.reason, 'not_pdf_attachment');
    assert.deepEqual(fake.opened, []);
  });

  test('an attachmentKey that does not match the record is refused', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);

    const result = await reader.open('original_pdf', { attachmentId: 102, attachmentKey: 'ZZZZZZZZ' });

    assert.equal(result.ok, false);
    assert.equal(result.reason, 'attachment_key_mismatch');
    assert.deepEqual(fake.opened, []);
  });

  test('a reader failure is reported, not thrown', async () => {
    const fake = api();
    fake.failOpen = true;
    const reader = new ExplicitAttachmentReader(fake);

    const result = await reader.open('original_pdf', { attachmentId: 102, attachmentKey: 'BBBBBBBB' });

    assert.equal(result.ok, false);
    assert.equal(result.reason, 'open_failed');
  });

  test('the artifact role must match the button', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);
    const originalArtifact = FIXTURES.jobs.ready.artifacts.find(
      (artifact) => artifact.role === 'original_pdf',
    ) as Artifact;

    const wrongRole = await reader.openArtifact(originalArtifact, 'bilingual_pdf');
    assert.equal(wrongRole.ok, false);
    assert.equal(wrongRole.reason, 'role_mismatch');
    assert.deepEqual(fake.opened, []);

    const rightRole = await reader.openArtifact(originalArtifact, 'original_pdf');
    assert.equal(rightRole.ok, true);
    assert.deepEqual(fake.opened, [102]);
  });

  test('a pending_write artifact has no attachmentId and cannot be opened', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);
    const pending = FIXTURES.jobs.pendingWrite.artifacts[0] as Artifact;
    assert.equal(pending.attachmentId, null);

    const result = await reader.openArtifact(pending, 'bilingual_pdf');

    assert.equal(result.ok, false);
    assert.equal(result.reason, 'missing_attachment_id');
    assert.deepEqual(fake.probeCalls, []);
  });

  test('bestAttachment is never used, even though it exists', async () => {
    const fake = api();
    const reader = new ExplicitAttachmentReader(fake);

    await reader.open('original_pdf', { attachmentId: 102, attachmentKey: 'BBBBBBBB' });
    await reader.open('bilingual_pdf', { attachmentId: 103, attachmentKey: 'CCCCCCCC' });
    await reader.open('original_pdf', { attachmentId: null, attachmentKey: null });

    assert.equal(fake.bestAttachmentCalls, 0);
    await assert.rejects(() => fake.getBestAttachment());
  });
});
