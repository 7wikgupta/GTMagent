// Word-level diff and the disagreement score (D56, D66).
import { tokens } from "./text.ts";

export type Run = { op: "equal" | "insert" | "delete"; text: string };

/** Longest-common-subsequence diff over words. Emails are short, so O(n·m) is fine. */
export function wordDiff(a: string[], b: string[]): { runs: Run[]; deleted: number; inserted: number } {
  const n = a.length, m = b.length;
  const L = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) {
    L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  }
  const runs: Run[] = [];
  const push = (op: Run["op"], w: string) => {
    const last = runs[runs.length - 1];
    if (last && last.op === op) last.text += " " + w;
    else runs.push({ op, text: w });
  };
  let i = 0, j = 0, deleted = 0, inserted = 0;
  while (i < n || j < m) {
    if (i < n && j < m && a[i] === b[j]) { push("equal", a[i]); i++; j++; }
    else if (i < n && (j === m || L[i + 1][j] >= L[i][j + 1])) { push("delete", a[i]); i++; deleted++; }   // removed words first
    else { push("insert", b[j]); j++; inserted++; }
  }
  return { runs, deleted, inserted };
}

/** Same-ness of two sentences, 0–1 (shared words in order, relative to both lengths). */
export function similarity(a: string, b: string): number {
  const x = tokens(a.toLowerCase()), y = tokens(b.toLowerCase());
  if (!x.length && !y.length) return 1;
  const d = wordDiff(x, y);
  return 1 - (d.deleted + d.inserted) / (x.length + y.length);
}

/** (words deleted + words inserted) ÷ (scored words in raw + scored words in final), capped at 1. */
export function share(deleted: number, inserted: number, rawWords: number, finalWords: number): number {
  const total = rawWords + finalWords;
  return total === 0 ? 0 : Math.min(1, (deleted + inserted) / total);
}

export function score(action: "approved" | "edited" | "rejected", s: number): number {
  return action === "approved" ? 0 : action === "rejected" ? 100 : Math.round(s * 10000) / 100;
}
