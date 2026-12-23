// A fake draft in Phase 2's exact shape (fake people and company: the repo is public).
import { readFileSync } from "node:fs";
import type { Fixed } from "../src/lib/review/text.ts";

const cfg = JSON.parse(readFileSync(new URL("../src/generated/config.json", import.meta.url), "utf8"));
export const FIXED: Fixed = cfg.review;

export const OPENER = "Saw that Beta Ops raised a $12M Series A in December.";
export const BRIDGE = "Expanding into enterprise accounts often means security reviews start slowing deals.";
export const VALUE = "Sprinto gets you to SOC 2 without a dedicated compliance team, keeping evidence current automatically.";
export const ASK = "Are security reviews slowing any deals right now?";

export const SENTENCES = [
  { position: 0, role: "opener", text: OPENER, sources: [{ type: "research_fact", text: "Beta Ops raised a $12M Series A in December 2026" }] },
  { position: 1, role: "bridge", text: BRIDGE, sources: [{ type: "research_fact", text: "Beta Ops sells to enterprise accounts" }] },
  { position: 2, role: "value", text: VALUE, sources: [{ type: "value_point", text: "Get to SOC 2 or ISO 27001 without a dedicated compliance team" }, { type: "pitch", text: "Sprinto automates compliance" }] },
  { position: 3, role: "ask", text: ASK, sources: [{ type: "stage_framing", text: ASK }] },
  { position: 4, role: "opt_out", text: FIXED.optOut, sources: [{ type: "template", text: FIXED.optOut }] },
];
export const SUBJECT = "Security reviews after Series A";
export const BODY = ["Hi Ada,", `${OPENER} ${BRIDGE}`, VALUE, ASK, FIXED.senderLine, FIXED.optOut].join("\n\n");
export const ADA = { name: "Ada Example", role: "CTO", email: "ada@beta-ops.test" };
