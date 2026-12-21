// Copies the client config the dashboard needs (POC hierarchy, Hunter filters,
// Evidence Map questions, limits) from ../config/*.yaml into src/generated/config.json.
// Runs before `dev` and `build`, so the YAML files stay the single source of truth.
import { readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { parse } from "yaml";
import { pitchBlockers } from "./pitch-readiness.mjs";

const here = dirname(fileURLToPath(import.meta.url));
const cfgDir = process.env.CONFIG_DIR || join(here, "..", "..", "config");
const read = (f) => parse(readFileSync(join(cfgDir, f), "utf8"));

const icp = read("icp.yaml");
const ev = read("evidence_map.yaml");
const pipe = read("pipeline.yaml");

const out = {
  client: icp.client,
  pocHierarchy: icp.poc_hierarchy,
  pocFallback: icp.poc_fallback ?? { enabled: true, seniority_order: ["executive", "senior"] },
  hunter: icp.hunter,
  questions: ev.questions.map((q) => ({ id: q.id, question: q.question })),
  shortlistSize: pipe.shortlist_size,
  pagesPerCompany: pipe.betterfetch?.estimated_pages_per_company ?? 5,
  pitchBlockers: pitchBlockers(read("sprinto_pitch.yaml")),
  maxDraftsPerDay: pipe.drafting?.max_drafts_per_day ?? 20,
  lowBalanceThreshold: pipe.betterfetch?.low_balance_threshold ?? 200,
};
mkdirSync(join(here, "..", "src", "generated"), { recursive: true });
writeFileSync(join(here, "..", "src", "generated", "config.json"), JSON.stringify(out, null, 2));
console.log("synced config →", "src/generated/config.json");
