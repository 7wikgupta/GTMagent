// Every edit, reject and recipient change needs a reason and a note (D58).

export const REASONS = [
  { id: "too_generic", label: "Too generic" },
  { id: "wrong_tone", label: "Wrong tone" },
  { id: "factually_wrong", label: "Factually wrong" },
  { id: "too_long", label: "Too long" },
  { id: "wrong_angle", label: "Wrong angle" },
  { id: "wrong_person", label: "Wrong person" },
  { id: "typo_formatting", label: "Typo / formatting only" },
  { id: "other", label: "Other" },
] as const;
export type Reason = (typeof REASONS)[number]["id"];

export const MIN_NOTE_WORDS = 5;
const FILLER = new Set(["ok", "okay", "fixed", "fix", "changed", "change", "edited", "edit", "updated", "update", "done",
  "fine", "good", "bad", "better", "minor", "tweak", "tweaked", "na", "n/a", "-", ".", "x", "test", "asdf", "stuff"]);

export const NOTE_HINT = "Say why, so future drafts learn from it.";

export function isReason(r: unknown): r is Reason {
  return REASONS.some((x) => x.id === r);
}

/** Null when the note is acceptable. */
export function noteProblem(note: string | null | undefined): string | null {
  const words = (note ?? "").toLowerCase().match(/[\p{L}\p{N}'/.-]+/gu) ?? [];
  if (words.length < MIN_NOTE_WORDS) return `${NOTE_HINT} (at least ${MIN_NOTE_WORDS} words)`;
  if (words.every((w) => FILLER.has(w)) || new Set(words).size < 3) return NOTE_HINT;
  return null;
}
