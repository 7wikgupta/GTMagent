// Maps the edited email back onto Phase 2's draft_sentences: unchanged / edited / deleted, plus added.
import { similarity } from "./diff.ts";
import { norm, sentencesOf } from "./text.ts";

export type RawSentence = { position: number; role: string; text: string; sources: { type: string }[] };
export type SentenceChange = {
  position: number | null;          // the draft_sentences row, or null for an added sentence
  role: string | null;              // opener (hook), bridge, value (angle), proof, ask (CTA)
  source_types: string[];
  change: "unchanged" | "edited" | "deleted" | "added";
  similarity: number | null;
  final_text: string | null;
};

const MATCH = 0.5;   // below this a rewritten sentence counts as deleted, and its replacement as added

export function sentenceChanges(raw: RawSentence[], finalScored: string[], finalAsk: string | null): SentenceChange[] {
  const ai = raw.filter((s) => ["opener", "bridge", "value", "proof"].includes(s.role));
  const fin = finalScored.flatMap(sentencesOf);
  const pairs = ai.flatMap((r, i) => fin.map((f, j) => ({ i, j, sim: similarity(r.text, f) })))
    .filter((p) => p.sim >= MATCH).sort((a, b) => b.sim - a.sim || a.i - b.i);
  const usedR = new Map<number, { j: number; sim: number }>();
  const usedF = new Set<number>();
  for (const p of pairs) {
    if (usedR.has(p.i) || usedF.has(p.j)) continue;
    usedR.set(p.i, p);
    usedF.add(p.j);
  }
  const types = (s: RawSentence) => [...new Set(s.sources.map((x) => x.type))];
  const out: SentenceChange[] = ai.map((r, i) => {
    const m = usedR.get(i);
    if (!m) return { position: r.position, role: r.role, source_types: types(r), change: "deleted", similarity: null, final_text: null };
    const same = norm(r.text) === norm(fin[m.j]);
    return { position: r.position, role: r.role, source_types: types(r), change: same ? "unchanged" : "edited",
      similarity: Math.round(m.sim * 100) / 100, final_text: fin[m.j] };
  });
  fin.forEach((f, j) => {
    if (!usedF.has(j)) out.push({ position: null, role: null, source_types: [], change: "added", similarity: null, final_text: f });
  });
  const ask = raw.find((s) => s.role === "ask");
  if (ask) {
    const change = finalAsk == null ? "deleted" : norm(finalAsk) === norm(ask.text) ? "unchanged" : "edited";
    out.push({ position: ask.position, role: "ask", source_types: types(ask), change,
      similarity: finalAsk == null ? null : Math.round(similarity(ask.text, finalAsk) * 100) / 100, final_text: finalAsk });
  }
  return out;
}
