// Pure text helpers for the review screen and capture. No server or Next imports, so tests run them directly.

export type Fixed = {
  optOut: string;        // the opt-out line, word for word (sprinto_pitch.yaml)
  senderLine: string;    // "Name, Title" (sprinto_pitch.yaml)
  senderName: string;    // the part before the comma
  banned: string[];
  maxWords: number;      // the email must be under this (pipeline.yaml)
};

export const norm = (s: string) => s.replace(/\s+/g, " ").trim();
export const low = (s: string) => norm(s).toLowerCase().replace(/[’‘]/g, "'").replace(/[“”]/g, '"');
export const tokens = (s: string) => norm(s).split(" ").filter(Boolean);
export const paragraphs = (body: string) => body.replace(/\r\n/g, "\n").split(/\n[ \t]*\n/).map((p) => p.trim()).filter(Boolean);
export const sentencesOf = (para: string) => norm(para).split(/(?<=[.!?])\s+(?=["“'(]?[A-Z0-9])/).filter(Boolean);

const GREETING = /^(hi|hello|hey|dear)\s+([^\s,.!?]+)[^\n.!?]{0,30},?$/i;

export type Segments = {
  greeting: string | null;
  greetingName: string | null;
  scored: string[];        // paragraphs the AI wrote: the only text the score counts
  ask: string | null;
  sender: string | null;
  optOut: string | null;
};

/**
 * Splits an email body into the lines code inserts (greeting, ask, sender, opt-out) and the AI-written rest.
 * Works on the reviewer's edited text too, by position: Phase 2 always writes
 * greeting · opener+bridge · value(+proof) · ask · sender · opt-out.
 */
export function segment(body: string, f: Pick<Fixed, "optOut" | "senderName">): Segments {
  const p = paragraphs(body);
  let i0 = 0;
  let i1 = p.length;
  const s: Segments = { greeting: null, greetingName: null, scored: [], ask: null, sender: null, optOut: null };
  if (i1 > i0 && low(p[i1 - 1]) === low(f.optOut)) s.optOut = p[--i1];
  else if (i1 > i0 + 1 && overlap(p[i1 - 1], f.optOut) >= 0.5) i1--;     // a changed opt-out: not the AI's words
  if (i1 > i0 && tokens(p[i1 - 1]).length <= 10 && low(p[i1 - 1]).includes(low(f.senderName))) s.sender = p[--i1];
  if (i1 > i0 && /\?$/.test(p[i1 - 1]) && sentencesOf(p[i1 - 1]).length === 1 && tokens(p[i1 - 1]).length <= 25) {
    s.ask = p[--i1];
  }
  const g = i1 > i0 ? p[i0].match(GREETING) : null;
  if (g) {
    s.greeting = p[i0++];
    s.greetingName = g[2];
  }
  s.scored = p.slice(i0, i1);
  return s;
}

function overlap(a: string, b: string) {
  const x = new Set(low(a).split(" ")), y = new Set(low(b).split(" "));
  return [...y].filter((w) => x.has(w)).length / Math.max(1, y.size);
}

export function wordCount(body: string) {
  return tokens(body).length;
}
