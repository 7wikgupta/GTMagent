import "server-only";
import cfg from "@/generated/config.json";
import { sql } from "../db";
import { teamAlert } from "../alerts";
import { dispatchWorkflow } from "../ops";
import { smtpMailer } from "../mail/transport.ts";
import type { Deps, Reviewer } from "./service.ts";
import type { Viewer } from "../auth";

const FEEDBACK_WORKFLOW = process.env.GITHUB_FEEDBACK_WORKFLOW_FILE ?? "feedback.yml";

export function reviewDeps(): Deps {
  return {
    sql,
    env: process.env,
    fixed: cfg.review,
    mailer: smtpMailer(process.env),
    // The workflow's logs are public, so it only gets the record id. A missed start is caught by the daily sweep.
    dispatchLesson: async (id) => {
      const r = await dispatchWorkflow(FEEDBACK_WORKFLOW, { feedback_id: id }, "Lesson job");
      if (!r.ok) console.error("lesson_dispatch_failed", r.reason);
    },
    alert: teamAlert,
  };
}

export const dispatchRetrieval = (draftId: string) => dispatchWorkflow(FEEDBACK_WORKFLOW, { draft_id: draftId }, "Retrieval");

export const reviewer = (v: Viewer): Reviewer => ({ id: v.id, email: v.email, name: v.name, role: v.role });
