import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, test } from 'node:test';
import vm from 'node:vm';
import { build } from 'esbuild';

import { pluginRoot } from './helpers/paths';

const entrySource = readFileSync(path.join(pluginRoot, 'src', 'content', 'plugin.ts'), 'utf8');
const buildSource = readFileSync(path.join(pluginRoot, 'scripts', 'build.mjs'), 'utf8');

const BOOTSTRAP_METHODS = ['startup', 'shutdown', 'onMainWindowLoad', 'onMainWindowUnload'] as const;

/** Same shape as `scripts/build.mjs` (the build itself asserts the emitted file too). */
async function emitPluginBundle(): Promise<string> {
  const result = await build({
    bundle: true,
    format: 'iife',
    globalName: 'PaperLoopPlugin',
    target: ['firefox140'],
    platform: 'browser',
    loader: { '.css': 'text', '.json': 'json' },
    legalComments: 'none',
    charset: 'utf8',
    logLevel: 'silent',
    write: false,
    entryPoints: [path.join(pluginRoot, 'src', 'content', 'plugin.ts')],
  });
  return result.outputFiles[0].text;
}

describe('plugin entry export for the loadSubScript scope', () => {
  test('the entry source no longer publishes through globalThis', () => {
    assert.equal(entrySource.includes('globalThis'), false);
  });

  test('build.mjs emits the plugin entry with a globalName', () => {
    assert.match(buildSource, /globalName: 'PaperLoopPlugin'/);
  });

  test('the emitted bundle declares a top-level var the scope object can read', async () => {
    const code = await emitPluginBundle();

    assert.equal(code.split(/\r?\n/, 1)[0].trim(), '"use strict";');
    assert.match(code, /^var PaperLoopPlugin = /m);
    assert.equal(code.includes('globalThis.PaperLoopPlugin'), false);
  });

  test('evaluating the bundle in a plain scope object exposes every bootstrap method', async () => {
    const code = await emitPluginBundle();
    // `Services.scriptloader.loadSubScript(url, scope)` evaluates the file with `scope` as the
    // global: a top-level `var` becomes a property of that object, a `globalThis.X = ...`
    // assignment from inside the IIFE does not (that is the bug this test pins down).
    const scope: Record<string, unknown> = {
      setTimeout: () => 0,
      clearTimeout: () => undefined,
      setInterval: () => 0,
      clearInterval: () => undefined,
    };
    vm.createContext(scope);
    vm.runInContext(code, scope);

    const api = scope.PaperLoopPlugin as Record<string, unknown> | undefined;
    assert.ok(api, 'scope.PaperLoopPlugin is missing');
    for (const name of BOOTSTRAP_METHODS) {
      assert.equal(typeof api[name], 'function', name);
    }
    assert.equal(typeof api.openFromMenu, 'function');
    assert.equal(typeof api.diagnostics, 'function');
  });
});
