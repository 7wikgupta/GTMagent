// Which pitch fields still say CONFIRM or TODO. Same rule as pipeline/drafting/pitch.py (D42):
// proof points are skipped when unconfirmed, so they never block drafting.
const PLACEHOLDER = /\b(CONFIRM|TODO)\b/;

export function pitchBlockers(raw, path = "") {
  if (Array.isArray(raw)) return raw.flatMap((v, i) => pitchBlockers(v, `${path}[${i}]`));
  if (raw && typeof raw === "object") {
    return Object.entries(raw).flatMap(([k, v]) =>
      path === "" && k === "proof_points" ? [] : pitchBlockers(v, path ? `${path}.${k}` : k));
  }
  return typeof raw === "string" && PLACEHOLDER.test(raw) ? [path] : [];
}
