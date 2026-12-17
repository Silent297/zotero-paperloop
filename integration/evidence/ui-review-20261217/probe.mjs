// Read-only visual probe for the PaperLoop workbench demo page.
// Launches headless Edge on plugin/demo/index.html, drives the fake scenarios and
// saves full-page screenshots + a few DOM metrics. Nothing in the project is modified.
import { spawn } from 'node:child_process';
import { mkdtempSync, writeFileSync, mkdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

const EDGE = 'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe';
const DEMO = 'C:\\Users\\35150\\Desktop\\Agentic Coding\\zotero-daily-paper\\plugin\\demo\\index.html';
const OUT = join(tmpdir(), 'pl-review');
mkdirSync(OUT, { recursive: true });
const profile = mkdtempSync(join(tmpdir(), 'pl-edge-'));
const port = 9300 + Math.floor(Math.random() * 500);
const width = Number(process.argv[2] ?? 1150);
const height = Number(process.argv[3] ?? 900);
const tag = process.argv[4] ?? `w${width}`;

const child = spawn(EDGE, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  `--remote-debugging-port=${port}`, `--user-data-dir=${profile}`,
  `--window-size=${width},${height}`, '--hide-scrollbars',
  pathToFileURL(DEMO).href,
], { stdio: 'ignore' });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function getTarget() {
  for (let i = 0; i < 80; i++) {
    try {
      const res = await fetch(`http://127.0.0.1:${port}/json/list`);
      const list = await res.json();
      const page = list.find((t) => t.type === 'page' && t.url.includes('index.html'));
      if (page) return page;
    } catch { /* not up yet */ }
    await sleep(250);
  }
  throw new Error('no page target');
}

let exitCode = 0;
try {
  const target = await getTarget();
  const ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
  let id = 0;
  const pending = new Map();
  ws.onmessage = (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error))); else resolve(msg.result);
    }
  };
  const send = (method, params = {}) => new Promise((resolve, reject) => {
    const mid = ++id;
    pending.set(mid, { resolve, reject });
    ws.send(JSON.stringify({ id: mid, method, params }));
  });
  const evaluate = async (expression) => {
    const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(JSON.stringify(r.exceptionDetails));
    return r.result.value;
  };

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false });
  for (let i = 0; i < 60; i++) {
    const ok = await evaluate('Boolean(window.PaperLoopWorkbench && document.querySelector(".pl-main"))');
    if (ok) break;
    await sleep(250);
  }
  await sleep(600);

  const metricsExpr = `(() => {
    const root = document.querySelector('.pl-root');
    const rect = (n) => { const r = n.getBoundingClientRect(); return { x: Math.round(r.x), y: Math.round(r.y), w: Math.round(r.width), h: Math.round(r.height) }; };
    const panels = [...document.querySelectorAll('.pl-panel')].map((p) => ({
      title: p.querySelector('h2')?.textContent ?? '',
      ...rect(p),
      textLen: p.textContent.trim().length,
      buttons: p.querySelectorAll('button').length,
    }));
    const selected = document.querySelector('.pl-card-button[aria-pressed="true"]');
    const other = document.querySelector('.pl-card-button[aria-pressed="false"]');
    const styleOf = (n) => n ? { border: getComputedStyle(n).borderColor, shadow: getComputedStyle(n).boxShadow, bg: getComputedStyle(n).backgroundColor } : null;
    const jobCards = [...document.querySelectorAll('.pl-card[data-job-id]')].map((c) => ({
      jobId: c.getAttribute('data-job-id'),
      h: Math.round(c.getBoundingClientRect().height),
      textLen: c.textContent.trim().length,
      longestBlock: Math.max(...[...c.querySelectorAll('li, .pl-meta, .pl-error-box, .pl-warn-box')].map((n) => n.textContent.trim().length), 0),
    }));
    const header = document.querySelector('.pl-header');
    return {
      viewport: { w: innerWidth, h: innerHeight },
      rootScroll: { h: root.scrollHeight, w: root.scrollWidth, clientW: root.clientWidth },
      header: header ? { ...rect(header), text: header.textContent.replace(/\\s+/g, ' ').trim() } : null,
      main: rect(document.querySelector('.pl-main')),
      panels,
      selectedStyle: styleOf(selected),
      otherStyle: styleOf(other),
      jobCards,
      notice: document.querySelector('.pl-notice')?.textContent ?? null,
    };
  })()`;

  async function shot(name) {
    const m = await send('Page.getLayoutMetrics');
    const h = Math.min(Math.ceil(m.cssContentSize.height), 8000);
    const { data } = await send('Page.captureScreenshot', {
      format: 'png', captureBeyondViewport: true,
      clip: { x: 0, y: 0, width, height: h, scale: 1 },
    });
    writeFileSync(join(OUT, `${tag}-${name}.png`), Buffer.from(data, 'base64'));
    return h;
  }

  const report = { out: OUT, width, scenarios: {} };
  for (const scenario of ['ready', 'candidate', 'compile_failed', 'pending_write', 'empty_issue']) {
    await evaluate(`window.PaperLoopWorkbench.controller.setScenario('${scenario}')`);
    await sleep(900);
    const metrics = await evaluate(metricsExpr);
    const h = await shot(scenario);
    report.scenarios[scenario] = { shotHeight: h, metrics };
  }

  // Dark mode check on the default scenario.
  await evaluate(`window.PaperLoopWorkbench.controller.setScenario('ready')`);
  await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
  await sleep(700);
  await shot('ready-dark');

  writeFileSync(join(OUT, `${tag}-report.json`), JSON.stringify(report, null, 2));
  console.log(JSON.stringify(report, null, 2));
  ws.close();
} catch (error) {
  console.error('probe failed:', error);
  exitCode = 1;
} finally {
  child.kill();
  await sleep(500);
}
process.exit(exitCode);
