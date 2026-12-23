// The checks a reviewer's edited email must pass before it can be sent. They live only here, where sending
// runs (D72); the review screen asks the server for them. Phase 2's Python checks judge Gemini's drafts, not edits.
import { low, norm, segment, sentencesOf, tokens, wordCount, type Fixed } from "./text.ts";

export type Check = { id: string; label: string; ok: boolean; problem: string | null };
export type ClaimWarning = { line: string; terms: string[] };

const MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december";
const TERM = new RegExp(String.raw`\$?\d[\d,.]*(?:%|[kmb]\b|\b)|\b(?:${MONTHS})\b|\b[A-Z][a-zA-Z0-9&'’.-]+\b`, "g");
const COMMON = new Set(["i", "i'm", "i've", "we", "we're", "our", "you", "your", "it", "it's", "if", "is", "are", "the",
  "a", "an", "and", "or", "but", "so", "as", "at", "on", "in", "for", "to", "with", "this", "that", "these", "those",
  "how", "what", "when", "why", "who", "most", "many", "some", "any", "no", "not", "just", "also", "saw", "noticed",
  "happy", "glad", "would", "could", "can", "do", "does", "did", "hope", "thanks", "best", "cheers", "hi", "hello",
  "hey", "dear", "ps", "p.s.", "teams", "team", "companies", "buyers", "since", "after", "before", "once", "every"]);

/** Numbers, dates and names in `text` that appear nowhere in what the draft was built from. */
function newTerms(text: string, known: string): string[] {
  const k = low(known).replace(/[,$]/g, "");
  const out: string[] = [];
  for (const m of text.matchAll(TERM)) {
    const t = m[0].replace(/[.,]+$/, "");
    const key = t.toLowerCase().replace(/[,$]/g, "").replace(/[’]/g, "'");
    if (!key || COMMON.has(key) || k.includes(key)) continue;
    // A capitalised word that starts its sentence is only a name if the next word is capitalised too ("Acme Corp").
    const before = text.slice(0, m.index).trimEnd();
    const after = text.slice((m.index ?? 0) + m[0].length);
    if (/^[A-Z][a-z]/.test(t) && !/[A-Z].*[A-Z]/.test(t) && (before === "" || /[.!?:]$/.test(before))
        && !/^\s+[A-Z]/.test(after)) continue;
    if (!out.includes(t)) out.push(t);
  }
  return out;
}

export type CheckInput = {
  subject: string;
  body: string;
  firstName: string;     // the final recipient's first name
  fixed: Fixed;
  known: string;         // raw subject + body, every source's text and quote, the recipient and company names
};

export function editChecks(e: CheckInput): { blocking: Check[]; warnings: ClaimWarning[] } {
  const seg = segment(e.body, e.fixed);
  const all = `${e.subject}\n${e.body}`;
  const out: Check[] = [];
  const add = (id: string, label: string, problem: string | null) => out.push({ id, label, ok: problem === null, problem });

  add("not_empty", "Has a subject and a body", norm(e.subject) && norm(e.body) ? null : "The subject or body is empty.");
  add("opt_out", "Opt-out line unchanged, at the end", seg.optOut ? null
    : `The opt-out line was removed or changed. The last line must be exactly: “${norm(e.fixed.optOut)}”`);
  add("sender", "Sender line present", seg.sender ? null
    : `The sender line is missing. Put a line with ${e.fixed.senderName}'s name just above the opt-out line.`);
  const name = e.firstName.trim();
  add("name", "Greets the recipient by name", seg.greetingName && name && seg.greetingName.toLowerCase() === name.toLowerCase()
    ? null : `The greeting must name the recipient: “Hi ${name || "…"},”`);
  const banned = e.fixed.banned.filter((b) => low(all).includes(low(b)));
  add("banned", "No banned phrases", banned.length ? `Remove: ${banned.map((b) => `“${b}”`).join(", ")}` : null);
  const n = wordCount(e.body);
  add("length", `Under ${e.fixed.maxWords} words`, n < e.fixed.maxWords ? null : `${n} words: cut it to under ${e.fixed.maxWords}.`);

  const warnings: ClaimWarning[] = [];
  for (const line of [e.subject, ...seg.scored.flatMap(sentencesOf), ...(seg.ask ? [seg.ask] : [])]) {
    const terms = newTerms(line, e.known);
    if (terms.length && tokens(line).length) warnings.push({ line, terms });
  }
  return { blocking: out, warnings };
}

export const CLAIM_WARNING = "This line isn't from the research or evidence. Make sure it's true.";
