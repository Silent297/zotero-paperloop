import assert from 'node:assert/strict';
import { describe, test } from 'node:test';

import { deepClone } from '../src/util/clone';
import { FIXTURES, buildScenarioSnapshot } from '../src/fixtures';
import { FakeBridge } from '../src/bridge/fakeBridge';

describe('deepClone (no structuredClone in the Zotero plugin sandbox)', () => {
  test('primitives and null are returned as-is', () => {
    assert.equal(deepClone(1), 1);
    assert.equal(deepClone('paperloop'), 'paperloop');
    assert.equal(deepClone(true), true);
    assert.equal(deepClone(null), null);
    assert.equal(deepClone(undefined), undefined);
  });

  test('a contract fixture is copied without losing or reordering any field', () => {
    const copy = deepClone(FIXTURES.snapshots.ready);
    assert.equal(JSON.stringify(copy), JSON.stringify(FIXTURES.snapshots.ready));
    assert.deepEqual(copy, FIXTURES.snapshots.ready);
  });

  test('arrays and nested objects share no reference with the source', () => {
    const source = { list: [{ id: 1, tags: ['a', 'b'] }], nested: { deep: { value: 1 } } };
    const copy = deepClone(source);

    assert.notEqual(copy, source);
    assert.notEqual(copy.list, source.list);
    assert.notEqual(copy.list[0], source.list[0]);
    assert.notEqual(copy.nested.deep, source.nested.deep);
    assert.ok(Array.isArray(copy.list));

    copy.list[0].tags.push('c');
    copy.nested.deep.value = 2;
    assert.deepEqual(source.list[0].tags, ['a', 'b']);
    assert.equal(source.nested.deep.value, 1);
  });

  test('keys whose value is undefined survive, unlike a JSON round-trip', () => {
    const source = { kept: 1, missing: undefined, nested: { alsoMissing: undefined } };
    const copy = deepClone(source);

    assert.deepEqual(Object.keys(copy), ['kept', 'missing', 'nested']);
    assert.equal('missing' in copy, true);
    assert.equal(copy.missing, undefined);
    assert.equal('alsoMissing' in copy.nested, true);
    // The JSON round-trip people reach for first would silently drop those fields.
    assert.deepEqual(Object.keys(JSON.parse(JSON.stringify(source))), ['kept', 'nested']);
  });

  test('null values and empty containers are preserved', () => {
    const source = { a: null, b: [], c: {}, d: [null, {}] };
    const copy = deepClone(source);

    assert.deepEqual(copy, source);
    assert.equal(copy.a, null);
    assert.notEqual(copy.b, source.b);
    assert.notEqual(copy.c, source.c);
  });

  test('Date is copied, not shared', () => {
    const source = { occurredAt: new Date('2026-12-10T08:00:00Z') };
    const copy = deepClone(source);

    assert.ok(copy.occurredAt instanceof Date);
    assert.notEqual(copy.occurredAt, source.occurredAt);
    assert.equal(copy.occurredAt.getTime(), source.occurredAt.getTime());
  });

  test('cycles are preserved instead of overflowing the stack', () => {
    const source: Record<string, unknown> = { name: 'root' };
    source.self = source;

    const copy = deepClone(source);
    assert.notEqual(copy, source);
    assert.equal(copy.self, copy);
    assert.equal(copy.name, 'root');
  });

  test('non-plain objects are returned by reference instead of being mangled', () => {
    const map = new Map<string, number>([['k', 1]]);
    const source = { map };

    assert.equal(deepClone(source).map, map);
  });

  test('the snapshot and FakeBridge copies work with structuredClone removed', async () => {
    const scope = globalThis as unknown as Record<string, unknown>;
    const original = scope.structuredClone;
    delete scope.structuredClone;
    try {
      assert.equal(typeof scope.structuredClone, 'undefined');

      const snapshot = buildScenarioSnapshot('ready');
      assert.deepEqual(snapshot, FIXTURES.snapshots.ready);
      assert.notEqual(snapshot, FIXTURES.snapshots.ready);

      const bridge = new FakeBridge({ scenario: 'ready' });
      const read = await bridge.readSnapshot();
      assert.equal(read.ok, true);

      const events = await bridge.pollEvents(-1);
      assert.equal(events.ok, true);
      if (events.ok) assert.ok(Array.isArray(events.value.events));

      assert.deepEqual(bridge.peekJobs(), FIXTURES.snapshots.ready.jobs);
    } finally {
      scope.structuredClone = original;
    }
  });
});
