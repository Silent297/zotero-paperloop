/**
 * Deep copy for contract payloads.
 *
 * Zotero 10 loads the plugin bundle into a bootstrap/plugin sandbox whose global
 * list is fixed by `Zotero.Plugins._loadScope()` (Zotero, Services, IOUtils,
 * PathUtils, setTimeout, ... ). `structuredClone` is **not** part of it, so any
 * runtime path that copies a snapshot/event throws
 * `ReferenceError: structuredClone is not defined` before the plugin can start.
 *
 * This helper therefore uses nothing beyond ES2015 built-ins that every sandbox
 * provides, and it is deliberately stricter than a JSON round-trip:
 *
 * - arrays and plain objects are copied recursively (no shared references);
 * - **every** own enumerable key is preserved, including keys whose value is
 *   `undefined` — `JSON.parse(JSON.stringify(v))` drops those and would silently
 *   lose contract fields;
 * - `Date` is copied, primitives are returned as-is;
 * - cycles are preserved instead of overflowing the stack;
 * - anything that is not a plain object / array / Date (functions, class
 *   instances, `Map` / `Set`, DOM / XPCOM objects) is returned **by reference**
 *   on purpose: it is not contract JSON and must not be silently mangled.
 */
export function deepClone<T>(value: T): T {
  return cloneValue(value, new WeakMap<object, unknown>()) as T;
}

function cloneValue(value: unknown, seen: WeakMap<object, unknown>): unknown {
  if (value === null || typeof value !== 'object') return value;

  const source = value as object;
  const known = seen.get(source);
  if (known !== undefined) return known;

  if (Array.isArray(value)) {
    const copy: unknown[] = [];
    seen.set(source, copy);
    for (let index = 0; index < value.length; index += 1) {
      copy.push(cloneValue(value[index], seen));
    }
    return copy;
  }

  if (value instanceof Date) {
    const copy = new Date(value.getTime());
    seen.set(source, copy);
    return copy;
  }

  const prototype = Object.getPrototypeOf(source);
  if (prototype !== Object.prototype && prototype !== null) return value;

  const copy: Record<string, unknown> = {};
  seen.set(source, copy);
  for (const key of Object.keys(source)) {
    copy[key] = cloneValue((source as Record<string, unknown>)[key], seen);
  }
  return copy;
}
