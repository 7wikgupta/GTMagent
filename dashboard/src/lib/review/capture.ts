// What a review records: the diff, the score, sentence changes and the recipient change (D56, D66, D68).
import { score, share, wordDiff, type Run } from "./diff.ts";
import { sentenceChanges, type RawSentence, type SentenceChange } from "./sentences.ts";
import { norm, segment, tokens, type Fixed } from "./text.ts";
import { classify, type Recipient, type RecipientChange } from "./recipient.ts";

export type Action = "approved" | "edited" | "rejected";

export type Captured = {
  action: Action;
  diff: { subject: Run[]; body: Run[] } | null;
  scoredWordsRaw: number;
  scoredWordsFinal: number;
  share: number;
  score: number;
  sentenceChanges: SentenceChange[];
  recipientChange: RecipientChange;
};

const bodyTokens = (body: string) =>
  body.replace(/\r\n/g, "\n").split(/\n[ \t]*\n/).map((p) => p.trim()).filter(Boolean)
    .flatMap((p, i) => (i ? ["¶", ...tokens(p)] : tokens(p)));

export const textChanged = (raw: { subject: string; body: string }, final: { subject: string; body: string }) =>
  norm(raw.subject) !== norm(final.subject) || bodyTokens(raw.body).join(" ") !== bodyTokens(final.body).join(" ");

/** Only the AI's words are scored: the subject and the AI-written paragraphs, never the lines code inserts. */
function scored(subject: string, body: string, f: Fixed) {
  return { subject: tokens(subject), body: segment(body, f).scored.flatMap(tokens) };
}

export function capture(raw: { subject: string; body: string; sentences: RawSentence[] },
                        final: { subject: string; body: string } | null, rejected: boolean,
                        original: Recipient, finalRecipient: Recipient, f: Fixed): Captured {
  const recipientChange = classify(original, finalRecipient);
  const r = scored(raw.subject, raw.body, f);
  const rawWords = r.subject.length + r.body.length;
  if (rejected || !final) {
    return { action: "rejected", diff: null, scoredWordsRaw: rawWords, scoredWordsFinal: 0, share: 1, score: 100,
      sentenceChanges: [], recipientChange };
  }
  const action: Action = textChanged(raw, final) ? "edited" : "approved";
  const x = scored(final.subject, final.body, f);
  const ds = wordDiff(r.subject, x.subject), db = wordDiff(r.body, x.body);
  const s = action === "edited" ? share(ds.deleted + db.deleted, ds.inserted + db.inserted, rawWords,
    x.subject.length + x.body.length) : 0;
  const seg = segment(final.body, f);
  return {
    action,
    diff: { subject: wordDiff(tokens(raw.subject), tokens(final.subject)).runs, body: wordDiff(bodyTokens(raw.body), bodyTokens(final.body)).runs },
    scoredWordsRaw: rawWords,
    scoredWordsFinal: x.subject.length + x.body.length,
    share: Math.round(s * 10000) / 10000,
    score: score(action, s),
    sentenceChanges: action === "edited" ? sentenceChanges(raw.sentences, seg.scored, seg.ask)
      : raw.sentences.filter((z) => z.role !== "opt_out").map((z) => ({ position: z.position, role: z.role,
        source_types: [...new Set(z.sources.map((y) => y.type))], change: "unchanged" as const, similarity: 1, final_text: z.text })),
    recipientChange,
  };
}
