/**
 * FileBridge — file-transport implementation of `WorkerBridge` (v0.1 layout).
 *
 *   commands/outbox/   plugin-only writer, one immutable JSON per requestId
 *   commands/ack/      Worker-only writer
 *   snapshots/         Worker-only writer, full state, atomic replace
 *   events/            Worker-only writer, monotonic seq
 *
 * Contract rules implemented here:
 *  - the plugin never writes outside `commands/outbox`;
 *  - readers only read `.json`, never a `.tmp` half-written file;
 *  - the current snapshot is the fixed file `snapshots/latest.json`;
 *  - ACK files are validated against `$defs/Ack`; anything else is a contract mismatch,
 *    never guessed at.
 */

import { validateAck, validateCommand, validateEvent, validateSnapshot } from '../contracts/validate';
import type { Validated, ValidationIssue } from '../contracts/validate';
import type { Ack, Command, Event, Snapshot } from '../contracts/types';
import { pendingAck, toCommandAck } from './ack';
import { parseWriteRequest } from '../content/writer';
import type { CommandAck, EventPoll, SkippedFile, WorkerBridge, WriteRequestFile } from './types';

export interface FsLike {
  /** File names directly inside `dir`; a missing directory yields an empty list. */
  list(dir: string): Promise<string[]>;
  readText(path: string): Promise<string>;
  /** Must write `<path>.tmp`, flush, then atomically rename to `<path>`. */
  writeTextAtomic(path: string, content: string): Promise<void>;
  exists(path: string): Promise<boolean>;
}

export interface FileBridgeOptions {
  /** 0 = do not wait for an ACK file (default); >0 = poll up to this many ms. */
  ackTimeoutMs?: number;
  ackPollMs?: number;
  /** Injected clock for tests. */
  now?: () => string;
}

/** Fixed snapshot file name agreed with the main agent (2026-12-11 contract note). */
export const LATEST_SNAPSHOT_FILE = 'latest.json';

const SNAPSHOT_DIR = 'snapshots';
const EVENT_DIR = 'events';
const OUTBOX_DIR = 'commands/outbox';
const ACK_DIR = 'commands/ack';
const WRITE_DIR = 'writes';

function issue(path: string, code: ValidationIssue['code'], message: string): ValidationIssue {
  return { path, code, message };
}

export class FileBridge implements WorkerBridge {
  readonly kind = 'file' as const;

  private readonly root: string;
  private readonly windows: boolean;
  private readonly fs: FsLike;
  private readonly ackTimeoutMs: number;
  private readonly ackPollMs: number;
  private readonly now: () => string;
  private started = false;

  constructor(root: string, fs: FsLike, options: FileBridgeOptions = {}) {
    // Zotero's file API needs native separators on Windows and rejects any mixed or
    // POSIX-style drive path (NS_ERROR_FILE_UNRECOGNIZED_PATH), so normalize once.
    this.windows = /^[A-Za-z]:[\\/]/.test(root) || root.startsWith('\\\\');
    this.root = this.windows
      ? root.replace(/\//g, '\\').replace(/\\+$/, '')
      : root.replace(/\\/g, '/').replace(/\/+$/, '');
    this.fs = fs;
    this.ackTimeoutMs = options.ackTimeoutMs ?? 0;
    this.ackPollMs = options.ackPollMs ?? 100;
    this.now = options.now ?? (() => new Date().toISOString().replace('Z', '+00:00'));
  }

  async start(): Promise<void> {
    this.started = true;
  }

  async stop(): Promise<void> {
    this.started = false;
  }

  get isStarted(): boolean {
    return this.started;
  }

  private dir(relative: string): string {
    const joined = `${this.root}/${relative}`;
    return this.windows ? joined.replace(/\//g, '\\') : joined;
  }

  async readSnapshot(): Promise<Validated<Snapshot>> {
    const path = this.dir(`${SNAPSHOT_DIR}/${LATEST_SNAPSHOT_FILE}`);

    let exists: boolean;
    try {
      exists = await this.fs.exists(path);
    } catch (error) {
      return { ok: false, issues: [issue(path, 'io_error', `无法访问快照：${String(error)}`)] };
    }
    if (!exists) {
      return { ok: false, issues: [issue(path, 'not_found', `缺少 ${SNAPSHOT_DIR}/${LATEST_SNAPSHOT_FILE}`)] };
    }

    let raw: string;
    try {
      raw = await this.fs.readText(path);
    } catch (error) {
      return { ok: false, issues: [issue(path, 'io_error', `读取快照失败：${String(error)}`)] };
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return { ok: false, issues: [issue(path, 'io_error', '快照不是合法 JSON')] };
    }

    const validated = validateSnapshot(parsed);
    if (!validated.ok) {
      return {
        ok: false,
        issues: validated.issues.map((entry) => ({ ...entry, path: `${path}${entry.path}` })),
      };
    }
    return { ok: true, value: validated.value };
  }

  async pollEvents(sinceSeq: number): Promise<Validated<EventPoll>> {
    const dir = this.dir(EVENT_DIR);
    let names: string[];
    try {
      names = await this.fs.list(dir);
    } catch (error) {
      return { ok: false, issues: [issue(dir, 'io_error', `无法列出事件目录：${String(error)}`)] };
    }

    const events: Event[] = [];
    const skipped: SkippedFile[] = [];
    for (const name of names.filter((entry) => entry.endsWith('.json')).sort()) {
      const path = this.dir(`${EVENT_DIR}/${name}`);
      const seqFromName = Number.parseInt(name.split('-')[0] ?? '', 10);
      if (Number.isFinite(seqFromName) && seqFromName <= sinceSeq) continue;

      let raw: string;
      try {
        raw = await this.fs.readText(path);
      } catch {
        skipped.push({ file: path, reason: 'unreadable' });
        continue;
      }
      let parsed: unknown;
      try {
        parsed = JSON.parse(raw);
      } catch {
        skipped.push({ file: path, reason: 'malformed_json' });
        continue;
      }
      const validated = validateEvent(parsed);
      if (!validated.ok) {
        skipped.push({ file: path, reason: 'contract_mismatch', issues: validated.issues });
        continue;
      }
      if (validated.value.seq <= sinceSeq) continue;
      events.push(validated.value);
    }

    events.sort((a, b) => a.seq - b.seq);
    return { ok: true, value: { events, skipped } };
  }

  async submit(command: Command): Promise<Validated<CommandAck>> {
    const validated = validateCommand(command);
    if (!validated.ok) return validated;

    const outboxPath = this.dir(`${OUTBOX_DIR}/${command.requestId}.json`);
    const idempotencyKey = command.idempotencyKey ?? `${command.name}:${command.requestId}`;
    let replayed = false;

    try {
      if (await this.fs.exists(outboxPath)) {
        // Rule 2: a repeated requestId must never be executed twice.
        replayed = true;
      } else {
        await this.fs.writeTextAtomic(outboxPath, `${JSON.stringify(command, null, 2)}\n`);
      }
    } catch (error) {
      return { ok: false, issues: [issue(outboxPath, 'io_error', `写入 outbox 失败：${String(error)}`)] };
    }

    const ackPath = this.dir(`${ACK_DIR}/${command.requestId}.json`);
    const deadline = Date.now() + this.ackTimeoutMs;
    for (;;) {
      const ack = await this.readAck(ackPath, command, idempotencyKey, replayed);
      if (ack) return ack;
      if (Date.now() >= deadline) break;
      await new Promise((resolve) => setTimeout(resolve, this.ackPollMs));
    }

    return { ok: true, value: pendingAck(command, idempotencyKey, this.now(), replayed) };
  }

  /**
   * Requests the Worker wrote for jobs that already have artifacts but no write.
   * A malformed file is reported and skipped; the Job simply stays pending.
   */
  async listWriteRequests(): Promise<Validated<WriteRequestFile[]>> {
    const directory = this.dir(WRITE_DIR);
    let names: string[];
    try {
      names = (await this.fs.list(directory)).filter((name) => name.endsWith('.json'));
    } catch (error) {
      return { ok: false, issues: [issue(directory, 'io_error', `无法读取写入请求：${String(error)}`)] };
    }
    const accepted: WriteRequestFile[] = [];
    for (const name of names.sort()) {
      const path = this.dir(`${WRITE_DIR}/${name}`);
      try {
        const parsed = parseWriteRequest(await this.fs.readText(path));
        if (parsed) accepted.push({ request: parsed, path });
      } catch {
        // A half-written or unreadable request must not block the valid ones; the
        // Job simply stays pending and the Worker rewrites the file next cycle.
      }
    }
    return { ok: true, value: accepted };
  }

  private async readAck(
    ackPath: string,
    command: Command,
    idempotencyKey: string,
    replayed: boolean,
  ): Promise<Validated<CommandAck> | null> {
    let exists = false;
    try {
      exists = await this.fs.exists(ackPath);
    } catch {
      return null;
    }
    if (!exists) return null;

    let raw: string;
    try {
      raw = await this.fs.readText(ackPath);
    } catch (error) {
      return { ok: false, issues: [issue(ackPath, 'io_error', `读取 ACK 失败：${String(error)}`)] };
    }

    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return { ok: false, issues: [issue(ackPath, 'io_error', 'ACK 不是合法 JSON')] };
    }

    const validated = validateAck(parsed);
    if (!validated.ok) {
      return {
        ok: false,
        issues: validated.issues.map((entry) => ({ ...entry, path: `${ackPath}${entry.path}` })),
      };
    }

    const ack: Ack = validated.value;
    if (ack.requestId !== command.requestId) {
      return {
        ok: false,
        issues: [
          issue(`${ackPath}.requestId`, 'const_mismatch', `ACK requestId 与命令不一致：${ack.requestId}`),
        ],
      };
    }
    return { ok: true, value: toCommandAck(ack, idempotencyKey, replayed) };
  }
}
