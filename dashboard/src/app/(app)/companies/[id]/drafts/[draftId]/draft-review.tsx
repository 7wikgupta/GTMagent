"use client";
import type { ComponentProps } from "react";
import { DraftView } from "./draft-view";
import { ReviewPanel } from "./review-panel";
import { Reviewed, type ReviewedInfo } from "./reviewed";

type PanelProps = Omit<ComponentProps<typeof ReviewPanel>, "openWhy">;

/** The email (to review, or as reviewed) first; "Why this email?" opens Phase 2's sentence breakdown. */
export function DraftReview({ view, panel, reviewed }: {
  view: Omit<ComponentProps<typeof DraftView>, "review">; panel: PanelProps | null; reviewed: ReviewedInfo | null;
}) {
  return (
    <DraftView {...view} review={(openWhy) => reviewed
      ? <Reviewed draftId={panel?.draftId ?? ""} i={reviewed} openWhy={openWhy} />
      : panel ? <ReviewPanel {...panel} openWhy={openWhy} /> : null} />
  );
}
