/**
 * Minimal runtime validator for the shared contract v0.1.
 *
 * It implements only the JSON Schema subset used by
 * `contracts/v0.1/paperloop.schema.json` (the copy in `./paperloop.schema.json`).
 * Design rules from the plan:
 *  - a contract mismatch must never crash the UI and must never be guessed at;
 *  - the plugin reports "contract mismatch" instead of rendering unknown semantics.
 */

import schemaJson from './paperloop.schema.json';
import type {
  Ack,
  Artifact,
  Candidate,
  Command,
  DailyIssue,
  Event,
  Feedback,
  Job,
  Snapshot,
} from './types';
import { CONTRACT_VERSION } from './types';

export interface ValidationIssue {
  /** JSON-pointer-ish path, e.g. `$.jobs[0].state` */
  path: string;
  code:
    | 'type_mismatch'
    | 'missing_required'
    | 'unknown_property'
    | 'const_mismatch'
    | 'enum_mismatch'
    | 'pattern_mismatch'
    | 'format_mismatch'
    | 'out_of_range'
    | 'too_long'
    | 'anyof_mismatch'
    | 'unresolved_ref'
    | 'not_found'
    | 'io_error';
  message: string;
}

export type Validated<T> = { ok: true; value: T } | { ok: false; issues: ValidationIssue[] };

interface JsonSchemaNode {
  $ref?: string;
  type?: string | string[];
  enum?: unknown[];
  const?: unknown;
  properties?: Record<string, JsonSchemaNode>;
  required?: string[];
  additionalProperties?: boolean;
  items?: JsonSchemaNode;
  anyOf?: JsonSchemaNode[];
  minimum?: number;
  maximum?: number;
  pattern?: string;
  maxLength?: number;
  format?: string;
}

const ROOT = schemaJson as unknown as { $defs: Record<string, JsonSchemaNode> };

/** Canonical schema copy shipped with the plugin (parity-tested against `contracts/`). */
export const CONTRACT_SCHEMA = ROOT;

const DATE_TIME_RE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$/;
const URI_RE = /^[A-Za-z][A-Za-z0-9+.-]*:\/\/[^\s]+$/;

function resolveRef(ref: string): JsonSchemaNode | null {
  const prefix = '#/$defs/';
  if (!ref.startsWith(prefix)) return null;
  const name = ref.slice(prefix.length);
  return ROOT.$defs[name] ?? null;
}

function typeOf(value: unknown): string {
  if (value === null) return 'null';
  if (Array.isArray(value)) return 'array';
  if (typeof value === 'number') return Number.isInteger(value) ? 'integer' : 'number';
  return typeof value;
}

function matchesType(expected: string, value: unknown): boolean {
  const actual = typeOf(value);
  if (expected === 'number') return actual === 'number' || actual === 'integer';
  return actual === expected;
}

function issue(path: string, code: ValidationIssue['code'], message: string): ValidationIssue {
  return { path, code, message };
}

function validateNode(
  node: JsonSchemaNode,
  value: unknown,
  path: string,
  issues: ValidationIssue[],
): void {
  if (node.$ref) {
    const target = resolveRef(node.$ref);
    if (!target) {
      issues.push(issue(path, 'unresolved_ref', `无法解析 $ref ${node.$ref}`));
      return;
    }
    validateNode(target, value, path, issues);
    return;
  }

  if (node.anyOf) {
    for (const branch of node.anyOf) {
      const branchIssues: ValidationIssue[] = [];
      validateNode(branch, value, path, branchIssues);
      if (branchIssues.length === 0) return;
    }
    issues.push(
      issue(path, 'anyof_mismatch', `值不满足 anyOf 的任一分支：${JSON.stringify(value)?.slice(0, 120)}`),
    );
    return;
  }

  if (node.type !== undefined) {
    const expected = Array.isArray(node.type) ? node.type : [node.type];
    if (!expected.some((t) => matchesType(t, value))) {
      issues.push(
        issue(path, 'type_mismatch', `期望类型 ${expected.join('|')}，实际 ${typeOf(value)}`),
      );
      return;
    }
  }

  if (node.const !== undefined && value !== node.const) {
    issues.push(issue(path, 'const_mismatch', `期望常量 ${String(node.const)}，实际 ${String(value)}`));
  }

  if (node.enum && !node.enum.includes(value)) {
    issues.push(
      issue(path, 'enum_mismatch', `期望枚举 ${node.enum.map(String).join('|')}，实际 ${String(value)}`),
    );
  }

  if (typeof value === 'string') {
    if (node.pattern && !new RegExp(node.pattern).test(value)) {
      issues.push(issue(path, 'pattern_mismatch', `不匹配 pattern ${node.pattern}`));
    }
    if (node.maxLength !== undefined && value.length > node.maxLength) {
      issues.push(issue(path, 'too_long', `长度 ${value.length} 超过 ${node.maxLength}`));
    }
    if (node.format === 'date-time' && !DATE_TIME_RE.test(value)) {
      issues.push(issue(path, 'format_mismatch', `不是带时区偏移的 ISO 8601 时间：${value}`));
    }
    if (node.format === 'uri' && !URI_RE.test(value)) {
      issues.push(issue(path, 'format_mismatch', `不是合法 URI：${value}`));
    }
  }

  if (typeof value === 'number') {
    if (node.minimum !== undefined && value < node.minimum) {
      issues.push(issue(path, 'out_of_range', `${value} < minimum ${node.minimum}`));
    }
    if (node.maximum !== undefined && value > node.maximum) {
      issues.push(issue(path, 'out_of_range', `${value} > maximum ${node.maximum}`));
    }
  }

  if (Array.isArray(value) && node.items) {
    value.forEach((entry, index) => validateNode(node.items as JsonSchemaNode, entry, `${path}[${index}]`, issues));
  }

  if (value !== null && typeof value === 'object' && !Array.isArray(value)) {
    const record = value as Record<string, unknown>;
    for (const key of node.required ?? []) {
      if (!(key in record)) {
        issues.push(issue(`${path}.${key}`, 'missing_required', `缺少必填字段 ${key}`));
      }
    }
    const properties = node.properties ?? {};
    for (const [key, entry] of Object.entries(record)) {
      const child = properties[key];
      if (child) {
        validateNode(child, entry, `${path}.${key}`, issues);
      } else if (node.additionalProperties === false) {
        issues.push(issue(`${path}.${key}`, 'unknown_property', `契约未定义字段 ${key}`));
      }
    }
  }
}

function validateDef<T>(defName: string, value: unknown): Validated<T> {
  const node = ROOT.$defs[defName];
  if (!node) {
    return { ok: false, issues: [issue('$', 'unresolved_ref', `契约缺少 $defs.${defName}`)] };
  }
  const issues: ValidationIssue[] = [];
  validateNode(node, value, '$', issues);
  return issues.length === 0 ? { ok: true, value: value as T } : { ok: false, issues };
}

export const validateSnapshot = (value: unknown): Validated<Snapshot> => validateDef('Snapshot', value);
export const validateDailyIssue = (value: unknown): Validated<DailyIssue> => validateDef('DailyIssue', value);
export const validateCandidate = (value: unknown): Validated<Candidate> => validateDef('Candidate', value);
export const validateJob = (value: unknown): Validated<Job> => validateDef('Job', value);
export const validateArtifact = (value: unknown): Validated<Artifact> => validateDef('Artifact', value);
export const validateCommand = (value: unknown): Validated<Command> => validateDef('Command', value);
export const validateEvent = (value: unknown): Validated<Event> => validateDef('Event', value);
export const validateAck = (value: unknown): Validated<Ack> => validateDef('Ack', value);
export const validateFeedback = (value: unknown): Validated<Feedback> => validateDef('Feedback', value);

/** Stable, user-facing summary for a contract failure (never free-text parsing). */
export function describeIssues(issues: readonly ValidationIssue[], limit = 3): string {
  const head = issues
    .slice(0, limit)
    .map((entry) => `${entry.path} ${entry.code}`)
    .join('；');
  const rest = issues.length > limit ? `（共 ${issues.length} 处）` : '';
  return `${head}${rest}`;
}

/** True when a value carries the v0.1 envelope version. */
export function hasContractVersion(value: unknown): boolean {
  return (
    value !== null &&
    typeof value === 'object' &&
    (value as { contractVersion?: unknown }).contractVersion === CONTRACT_VERSION
  );
}
