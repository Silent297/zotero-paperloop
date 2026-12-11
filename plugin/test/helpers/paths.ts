import path from 'node:path';

/**
 * Test helpers live in `test/helpers/`, i.e. `<plugin>/.test-out/test/helpers` once
 * compiled, so the plugin root is three levels up.
 */
export const pluginRoot = path.resolve(__dirname, '..', '..', '..');
/** Workspace root that owns `contracts/` and `fixtures/`. */
export const workspaceRoot = path.resolve(pluginRoot, '..');
export const canonicalFixturesDir = path.join(workspaceRoot, 'fixtures');
export const pluginFixturesDir = path.join(pluginRoot, 'src', 'fixtures');
export const canonicalSchemaPath = path.join(workspaceRoot, 'contracts', 'v0.1', 'paperloop.schema.json');
export const pluginSchemaPath = path.join(pluginRoot, 'src', 'contracts', 'paperloop.schema.json');
