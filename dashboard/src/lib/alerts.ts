import "server-only";
import nodemailer from "nodemailer";
import { slackAlert } from "./ops";

/**
 * A team-only notice: Slack when SLACK_WEBHOOK_URL is set, otherwise email to ALERT_EMAILS from the alert
 * mailbox (D71). It never carries prospect data, and it isn't outreach, so it doesn't use the test-inbox path.
 * Never throws.
 */
export async function teamAlert(title: string, lines: string[]) {
  if (process.env.SLACK_WEBHOOK_URL) return slackAlert(title, lines);
  const user = process.env.GMAIL_SMTP_USER, pass = process.env.GMAIL_APP_PASSWORD;
  const to = (process.env.ALERT_EMAILS ?? "").split(",").map((s) => s.trim()).filter(Boolean);
  if (!user || !pass || !to.length) return;
  try {
    await nodemailer.createTransport({ host: "smtp.gmail.com", port: 465, secure: true, auth: { user, pass } })
      .sendMail({ from: user, to, subject: `[Lead Discovery] ${title}`, text: lines.join("\n") });
  } catch (e) {
    console.error("team_alert_failed", (e as Error).name);
  }
}
