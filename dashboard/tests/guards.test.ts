// Roles are enforced on the server (not by hiding links). This test fails if an
// internal page or API route is added without the server-side check.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../src/app/", import.meta.url));

function files(dir: string, name: RegExp): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p, name) : name.test(f) ? [p] : [];
  });
}

test("every internal page calls requireTeam()", () => {
  const pages = files(join(root, "(app)/internal"), /^page\.tsx$/);
  assert.ok(pages.length >= 4);
  for (const p of pages) assert.match(readFileSync(p, "utf8"), /await requireTeam\(\)/, p);
});

test("every client page calls requireViewer()", () => {
  for (const p of files(join(root, "(app)"), /^page\.tsx$/).filter((p) => !p.includes("/internal/"))) {
    assert.match(readFileSync(p, "utf8"), /await require(Viewer|Team)\(\)/, p);
  }
});

test("team-only API routes check the team role", () => {
  const teamRoutes = ["credits/check", "run-now", "run-status", "comparison/unlock"];
  for (const r of teamRoutes) {
    assert.match(readFileSync(join(root, "api", r, "route.ts"), "utf8"), /apiViewer\(true\)/, r);
  }
  for (const r of ["comparison/label", "comparison/raw", "comparison/export"]) {
    assert.match(readFileSync(join(root, "api", r, "route.ts"), "utf8"), /comparisonAccess\(\)/, r);
  }
  assert.match(readFileSync(join(root, "api/comparison/guard.ts"), "utf8"), /apiViewer\(true\)[\s\S]*isUnlocked/);
});

test("status change route requires a signed-in allowed user", () => {
  assert.match(readFileSync(join(root, "api/companies/[id]/status/route.ts"), "utf8"), /await apiViewer\(\)/);
});

test("free-plan run history never selects older runs' data", () => {
  const src = readFileSync(join(root, "(app)/runs/page.tsx"), "utf8");
  const start = src.indexOf("} else {", src.indexOf("if (fullHistory)"));
  const freeBranch = src.slice(start, src.indexOf("olderCount = Math.min", start));
  assert.ok(start > 0 && freeBranch.length > 0);
  assert.doesNotMatch(freeBranch, /select id/);
  assert.match(freeBranch, /count\(\*\)/);
});

test("drafting: signed-in users may start and watch, only the team sees traces", () => {
  const start = readFileSync(join(root, "api/contacts/[id]/draft/route.ts"), "utf8");
  assert.match(start, /await apiViewer\(\)/);
  assert.match(start, /draftReadiness\(/); // the pitch guard is enforced on the server too
  assert.match(start, /\{ job_id: job\.jobId \}/); // nothing else goes into a public workflow run
  assert.match(readFileSync(join(root, "api/draft-jobs/[id]/route.ts"), "utf8"), /await apiViewer\(\)/);
  const draft = readFileSync(join(root, "(app)/companies/[id]/drafts/[draftId]/page.tsx"), "utf8");
  assert.match(draft, /viewer\.role === "team" \? \(\s*<Link href=\{`\/internal\/traces/);
  assert.doesNotMatch(draft, /t\.generation|t\.research|t\.\*/);
});

test("team-only pages answer clients with a real 403", () => {
  assert.match(readFileSync(join(root, "../lib/auth.ts"), "utf8"), /role !== "team"\) forbidden\(\)/);
  assert.match(readFileSync(join(root, "../../next.config.ts"), "utf8"), /authInterrupts: true/);
});

test("pitch placeholders block drafting, unconfirmed proof points don't", async () => {
  const { pitchBlockers } = await import("../scripts/pitch-readiness.mjs");
  assert.deepEqual(
    pitchBlockers({ sender: "TODO, name", tone: "ok", value_points: [{ point: "CONFIRM" }], proof_points: [{ status: "CONFIRM" }] }),
    ["sender", "value_points[0].point"],
  );
});
