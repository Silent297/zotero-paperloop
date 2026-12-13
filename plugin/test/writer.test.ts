/**
 * In-plugin writer tests. A fake host records every Zotero call, so the tests pin
 * what the plugin creates (parent item, note, one attachment per role) and what it
 * reports back to the Worker.
 */
import assert from 'node:assert/strict';
import test from 'node:test';

import { applyWriteRequest, parseWriteRequest, writeCompletePayload } from '../src/content/writer';
import type { WriteHost } from '../src/content/writer';

interface Call {
  kind: 'item' | 'attachment' | 'note';
  value: Record<string, unknown>;
}

function fakeHost(calls: Call[], options: { note?: string } = {}): WriteHost {
  let nextId = 10;
  const host: WriteHost = {
    Item: class {
      id = 0;
      key = '';
      version = 1;
      parentItemID?: number;
      private fields: Record<string, string> = {};
      private note: string | null = null;
      readonly type = 'item';
      setField(field: string, value: string) {
        this.fields[field] = value;
      }
      addTag(tag: string) {
        calls.push({ kind: 'item', value: { tag } });
      }
      setNote(note: string) {
        this.note = note;
      }
      async saveTx() {
        nextId += 1;
        this.id = nextId;
        this.key = `KEY${String(nextId).padStart(5, '0')}`;
        if (this.note !== null) {
          calls.push({ kind: 'note', value: { parentItemID: this.parentItemID, note: this.note } });
        } else {
          calls.push({ kind: 'item', value: { ...this.fields, id: this.id } });
        }
      }
    } as unknown as WriteHost['Item'],
    Attachments: {
      async importFromFile({ file, parentItemID, title }) {
        nextId += 1;
        calls.push({ kind: 'attachment', value: { file, parentItemID, title, id: nextId } });
        return { id: nextId, key: `ATT${String(nextId).padStart(5, '0')}`, setField() {},
          saveTx: async () => undefined } as never;
      },
    },
    File: {
      async getContentsAsync() {
        return options.note ?? '<p>note</p>';
      },
    },
  };
  return host;
}

const request = {
  jobId: 'job-1',
  title: 'Agentic Video Motion Editing',
  arxivId: '2612.17336',
  venue: 'arXiv',
  date: '2026-12-10',
  tags: ['paperloop'],
  note: { path: 'C:/tmp/note.html' },
  attachments: [
    { role: 'original_pdf', path: 'C:/tmp/src/main.pdf', title: 'original' },
    { role: 'bilingual_pdf', path: 'C:/tmp/build/main.pdf', title: 'bilingual' },
  ],
};

test('a write request becomes one item, two attachments and one note', async () => {
  const calls: Call[] = [];
  const receipt = await applyWriteRequest(fakeHost(calls), request);

  const item = calls.find((call) => call.kind === 'item' && call.value.id !== undefined);
  assert.equal(item?.value.title, 'Agentic Video Motion Editing');
  assert.equal(item?.value.archiveID, 'arXiv:2612.17336');
  const attachments = calls.filter((call) => call.kind === 'attachment');
  assert.deepEqual(attachments.map((call) => call.value.file),
    ['C:/tmp/src/main.pdf', 'C:/tmp/build/main.pdf']);
  const note = calls.find((call) => call.kind === 'note');
  assert.equal(note?.value.note, '<p>note</p>');

  assert.equal(receipt.item.title, request.title);
  assert.deepEqual(receipt.attachments.map((entry) => entry.role),
    ['original_pdf', 'bilingual_pdf']);
  assert.ok(receipt.item.itemKey.length > 0);
});

test('the reported payload carries exactly what write.complete expects', async () => {
  const receipt = await applyWriteRequest(fakeHost([]), request);
  const payload = writeCompletePayload(receipt);
  assert.equal(payload.jobId, 'job-1');
  const item = payload.item as Record<string, unknown>;
  assert.equal(item.itemType, 'journalArticle');
  const attachments = payload.attachments as Array<Record<string, unknown>>;
  assert.equal(attachments.length, 2);
  assert.ok(attachments.every((entry) => typeof entry.itemKey === 'string'));
});

test('a malformed request is refused before any Zotero call', () => {
  assert.equal(parseWriteRequest('{"jobId":""}'), null);
  assert.equal(parseWriteRequest({ jobId: 'j', title: 't', attachments: [] }), null);
  assert.equal(parseWriteRequest(JSON.stringify(request))?.jobId, 'job-1');
});
