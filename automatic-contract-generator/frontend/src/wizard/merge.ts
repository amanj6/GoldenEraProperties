// Path-level diff and three-way merge for draft data.
//
// A "path" is a list of object keys. Arrays and primitives are compared as whole values,
// so a list (clauses, inventory rows) is one unit: if both devices changed the same list,
// that is a conflict for the user to settle, never a silent overwrite.

export type Path = string[];
export interface Change {
  path: Path;
  value: unknown; // undefined = key removed
}

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null && !Array.isArray(x);
export const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** Changes that turn `from` into `to`. */
export function diff(from: unknown, to: unknown, base: Path = []): Change[] {
  if (same(from, to)) return [];
  if (!isObj(from) || !isObj(to)) return [{ path: base, value: to }];
  const out: Change[] = [];
  for (const k of new Set([...Object.keys(from), ...Object.keys(to)])) {
    if (!(k in to)) out.push({ path: [...base, k], value: undefined });
    else if (!(k in from)) out.push({ path: [...base, k], value: to[k] });
    else out.push(...diff(from[k], to[k], [...base, k]));
  }
  return out;
}

export function getPath(obj: unknown, path: Path): unknown {
  let cur: unknown = obj;
  for (const k of path) {
    if (!isObj(cur)) return undefined;
    cur = cur[k];
  }
  return cur;
}

/** Returns a copy of `obj` with the changes applied. */
export function apply<T>(obj: T, changes: Change[]): T {
  const out = JSON.parse(JSON.stringify(obj ?? {}));
  for (const { path, value } of changes) {
    if (path.length === 0) return JSON.parse(JSON.stringify(value));
    let cur = out;
    for (const k of path.slice(0, -1)) {
      if (!isObj(cur[k])) cur[k] = {};
      cur = cur[k];
    }
    const last = path[path.length - 1];
    if (value === undefined) delete cur[last];
    else cur[last] = JSON.parse(JSON.stringify(value));
  }
  return out;
}

const overlaps = (a: Path, b: Path) => {
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) if (a[i] !== b[i]) return false;
  return true;
};

export interface MergeConflict {
  path: Path;
  mine: unknown;
  theirs: unknown;
}

/**
 * Merge my edits (base → mine) into their version (base → theirs).
 * Edits that don't touch the same place are combined. Where both changed the same place
 * to different values, it's a conflict and their value is kept until the user chooses.
 */
export function threeWay(base: unknown, mine: unknown, theirs: unknown): { merged: any; conflicts: MergeConflict[] } {
  const myChanges = diff(base, mine);
  const theirChanges = diff(base, theirs);
  const conflicts: MergeConflict[] = [];
  const clean: Change[] = [];
  for (const c of myChanges) {
    const clash = theirChanges.find((t) => overlaps(t.path, c.path));
    if (!clash) {
      clean.push(c);
      continue;
    }
    // Compare the whole overlapping area: same result on both sides is not a conflict.
    const p = c.path.length <= clash.path.length ? c.path : clash.path;
    if (same(getPath(mine, p), getPath(theirs, p))) continue;
    if (!conflicts.some((x) => same(x.path, p))) conflicts.push({ path: p, mine: getPath(mine, p), theirs: getPath(theirs, p) });
  }
  return { merged: apply(theirs, clean), conflicts };
}
