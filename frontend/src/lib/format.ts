import type { EmailStatus, OutreachStatus } from "@/lib/api";

export const WORD_MIN = 90;
export const WORD_MAX = 130;

export const EMAIL_STATUS_LABEL: Record<EmailStatus, string> = {
  verified: "Verified",
  likely: "Likely",
  catch_all: "Catch-all",
  unknown: "Unknown",
};

export const EMAIL_STATUS_HELP: Record<EmailStatus, string> = {
  verified: "Printed on the company's own page",
  likely: "Pattern evidence from the company's domain",
  catch_all: "Domain accepts any address, so it can't be confirmed",
  unknown: "A guess with no evidence",
};

export const OUTREACH_STATUSES: OutreachStatus[] = ["drafted", "test_sent", "contacted", "replied", "meeting", "no_reply"];

export const OUTREACH_LABEL: Record<OutreachStatus, string> = {
  drafted: "Drafted",
  test_sent: "Test sent",
  contacted: "Contacted",
  replied: "Replied",
  meeting: "Meeting",
  no_reply: "No reply",
};

export function wordCount(text: string): number {
  const words = text.trim().match(/\S+/g);
  return words ? words.length : 0;
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

export function percent(confidence: number): string {
  return `${Math.round(confidence * 100)}%`;
}

const DAY = 24 * 60 * 60 * 1000;

/** "due in 2 days", "due today", "overdue by 3 days" */
export function followUpText(due: string, now: Date = new Date()): { text: string; overdue: boolean } {
  const start = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((start(new Date(due)) - start(now)) / DAY);
  if (days > 1) return { text: `Follow-up due in ${days} days`, overdue: false };
  if (days === 1) return { text: "Follow-up due tomorrow", overdue: false };
  if (days === 0) return { text: "Follow-up due today", overdue: false };
  return { text: days === -1 ? "Overdue by 1 day" : `Overdue by ${-days} days`, overdue: true };
}

export function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}
