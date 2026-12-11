import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { describe, test } from 'node:test';

import { FIXTURE_MANIFEST } from '../src/fixtures';
import { canonicalFixturesDir, pluginFixturesDir } from './helpers/paths';

describe('fixture copies', () => {
  test('the plugin ships copies, never the originals', () => {
    assert.notEqual(
      path.resolve(pluginFixturesDir),
      path.resolve(canonicalFixturesDir),
      '插件必须使用副本，不得直接引用根 fixtures/',
    );
  });

  test('every manifest fixture exists in both locations and is byte-identical', async () => {
    for (const entry of FIXTURE_MANIFEST.fixtures) {
      const canonical = path.join(canonicalFixturesDir, entry.path);
      const copy = path.join(pluginFixturesDir, entry.path);
      assert.ok(existsSync(canonical), `缺少 canonical fixture ${entry.path}`);
      assert.ok(existsSync(copy), `缺少插件副本 ${entry.path}`);
      const [a, b] = await Promise.all([readFile(canonical, 'utf8'), readFile(copy, 'utf8')]);
      assert.equal(b, a, `副本 ${entry.path} 已与根 fixtures 漂移`);
    }
  });

  test('the manifest itself is copied unchanged', async () => {
    const [a, b] = await Promise.all([
      readFile(path.join(canonicalFixturesDir, 'manifest.json'), 'utf8'),
      readFile(path.join(pluginFixturesDir, 'manifest.json'), 'utf8'),
    ]);
    assert.equal(b, a);
  });
});
