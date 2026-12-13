/**
 * Build the PaperLoop plugin.
 *
 *   node scripts/build.mjs          bundle + stage (dist/staging)
 *   node scripts/build.mjs --xpi    bundle + stage + zip (dist/paperloop-<version>.xpi)
 *
 * Only esbuild is used; there is no framework, no template and no network access.
 */
import { build } from 'esbuild';
import { cp, mkdir, readFile, readdir, rm, stat, writeFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { createZip, listZip } from './zip.mjs';

const here = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(here, '..');
const dist = path.join(root, 'dist');
const staging = path.join(dist, 'staging');
const wantXpi = process.argv.includes('--xpi');

const manifest = JSON.parse(await readFile(path.join(root, 'manifest.json'), 'utf8'));
const version = manifest.version;

const bundleOptions = {
  bundle: true,
  format: 'iife',
  target: ['firefox140'],
  platform: 'browser',
  loader: { '.css': 'text', '.json': 'json' },
  logLevel: 'warning',
  legalComments: 'none',
  charset: 'utf8',
};

await rm(dist, { recursive: true, force: true });
await mkdir(path.join(staging, 'content'), { recursive: true });

const bundles = [
  // The plugin entry is loaded by bootstrap.js with
  // `Services.scriptloader.loadSubScript(url, scope)` and then read back as
  // `scope.PaperLoopPlugin`, so it needs a top-level `var` (esbuild globalName).
  { entry: 'src/content/plugin.ts', out: 'content/paperloop.js', globalName: 'PaperLoopPlugin' },
  { entry: 'src/content/workbenchEntry.ts', out: 'content/workbench.js' },
];

/**
 * Fail the build unless the emitted bundle can be read from a `loadSubScript` scope.
 *
 * Only a top-level `var` of the subscript lands on the scope object passed to
 * `loadSubScript`; a `globalThis.X = ...` assignment does not reach it, which is
 * exactly how bootstrap.js ended up with `PaperLoop: bundle did not expose PaperLoopPlugin`.
 */
async function assertScopeExport(file, globalName) {
  const source = await readFile(file, 'utf8');
  const problems = [];
  const firstLine = source.split(/\r?\n/, 1)[0].trim();
  if (firstLine !== '"use strict";') {
    problems.push(`first line is ${JSON.stringify(firstLine)}, expected "use strict";`);
  }
  if (!new RegExp(`^var ${globalName} = `, 'm').test(source)) {
    problems.push(`no top-level "var ${globalName} = " declaration`);
  }
  if (source.includes(`globalThis.${globalName}`)) {
    problems.push(`bundle still assigns globalThis.${globalName}`);
  }
  if (problems.length > 0) {
    throw new Error(
      `${path.relative(root, file)} cannot be read from a loadSubScript scope: ${problems.join('; ')}`,
    );
  }
}

for (const bundle of bundles) {
  await build({
    ...bundleOptions,
    ...(bundle.globalName ? { globalName: bundle.globalName } : {}),
    entryPoints: [path.join(root, bundle.entry)],
    outfile: path.join(staging, bundle.out),
  });
  const size = (await stat(path.join(staging, bundle.out))).size;
  if (bundle.globalName) {
    await assertScopeExport(path.join(staging, bundle.out), bundle.globalName);
    console.log(`checked  dist/staging/${bundle.out} exposes top-level var ${bundle.globalName}`);
  }
  console.log(`bundled ${bundle.entry} -> dist/staging/${bundle.out} (${size} bytes)`);
}

const staticFiles = [
  'manifest.json',
  'bootstrap.js',
  'content/workbench.xhtml',
  'content/icon.svg',
  'content/locale/zh-CN/paperloop.ftl',
];

for (const relative of staticFiles) {
  const from = path.join(root, relative);
  if (!existsSync(from)) throw new Error(`missing static file: ${relative}`);
  const to = path.join(staging, relative);
  await mkdir(path.dirname(to), { recursive: true });
  await cp(from, to);
  console.log(`staged   ${relative}`);
}

// Fluent files must sit in the package-root locale/<locale>/ tree; Zotero
// registers that tree automatically and insertFTLIfNeeded() takes the bare name.
await mkdir(path.join(staging, 'locale/zh-CN'), { recursive: true });
await cp(path.join(root, 'content/locale/zh-CN/paperloop.ftl'),
         path.join(staging, 'locale/zh-CN/paperloop.ftl'));
console.log('staged   locale/zh-CN/paperloop.ftl');

async function walk(dir, base = dir) {
  const entries = await readdir(dir, { withFileTypes: true });
  const files = [];
  for (const entry of entries) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) files.push(...(await walk(full, base)));
    else files.push(path.relative(base, full).replace(/\\/g, '/'));
  }
  return files.sort();
}

const stagedFiles = await walk(staging);
console.log(`staging contains ${stagedFiles.length} files`);

if (wantXpi) {
  const entries = [];
  for (const name of stagedFiles) {
    entries.push({ name, data: await readFile(path.join(staging, name)) });
  }
  const archive = createZip(entries);
  const xpiPath = path.join(dist, `paperloop-${version}.xpi`);
  await writeFile(xpiPath, archive);

  const listed = listZip(archive);
  const required = ['manifest.json', 'bootstrap.js', 'content/paperloop.js', 'content/workbench.js'];
  const missing = required.filter((name) => !listed.includes(name));
  if (missing.length > 0) {
    throw new Error(`XPI is missing required entries: ${missing.join(', ')}`);
  }
  console.log(`XPI      dist/paperloop-${version}.xpi (${archive.length} bytes, ${listed.length} entries)`);
  for (const name of listed) console.log(`         - ${name}`);
} else {
  console.log('skipped XPI packaging (pass --xpi to build it)');
}
