/**
 * Runs the compiled unit tests with Node's built-in test runner.
 * Files are enumerated explicitly so the command behaves the same on every shell.
 */
import { spawn } from 'node:child_process';
import { readdir } from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const testDir = path.join(root, '.test-out', 'test');

const entries = await readdir(testDir);
const files = entries
  .filter((name) => name.endsWith('.test.js'))
  .sort()
  .map((name) => path.join(testDir, name));

if (files.length === 0) {
  console.error(`no compiled tests found in ${testDir}`);
  process.exit(1);
}

console.log(`running ${files.length} test files`);
const child = spawn(process.execPath, ['--test', ...files], { stdio: 'inherit' });
child.on('exit', (code) => process.exit(code ?? 1));
