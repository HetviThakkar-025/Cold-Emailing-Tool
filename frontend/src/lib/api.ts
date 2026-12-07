// Typed client for every backend endpoint. Types mirror backend/app/schemas.py.
import { getSessionId } from "@/lib/session";

export type EmailStatus = "verified" | "likely" | "catch_all" | "unknown";
export type OutreachStatus = "drafted" | "test_sent" | "contacted" | "replied" | "no_reply" | "meeting";

// ---------- Profile facts ----------
// Every fact carries provenance: the exact CV line (or typed text) it came from.
// cv: CV text; cv_link: a hyperlink annotation in the CV PDF; manual: typed by the user
export type FactSource = "cv" | "cv_link" | "manual";
export interface Provenance {
  source_snippet: string | null;
  source: FactSource;
}
export interface ValueFact extends Provenance {
  value: string;
}
export interface EducationFact extends Provenance {
  institution: string | null;
  degree: string | null;
  field: string | null;
  year: number | null; // end_year when known, otherwise start_year
  start_year: number | null;
  end_year: number | null; // null when ongoing ("Present")
}
export interface CompanyFact extends Provenance {
  name: string;
  role: string | null;
  details: string[]; // exact CV bullet lines (or typed text) describing what you did
}
export interface SkillFact extends Provenance {
  name: string;
  category: string | null;
}
export interface InterestFact extends Provenance {
  name: string;
}
/** Clubs, sports, volunteering, hackathons. */
export interface ActivityFact extends Provenance {
  name: string;
}
export interface ProjectFact extends Provenance {
  name: string;
  tech: string[];
  details: string[]; // exact CV lines (or typed text) describing what you did
}
export interface ProfileFacts {
  name: ValueFact | null;
  email: ValueFact | null;
  city: ValueFact | null;
  hometown: ValueFact | null;
  github_url: ValueFact | null;
  linkedin_url: ValueFact | null;
  portfolio_url: ValueFact | null;
  education: EducationFact[];
  companies: CompanyFact[];
  skills: SkillFact[];
  interests: InterestFact[];
  projects: ProjectFact[];
  activities: ActivityFact[];
}

/** Form fields for POST /profile/manual. Multi-value fields use one line per item, columns split by "|". */
export interface ManualProfileForm {
  name?: string;
  email?: string;
  city?: string;
  education?: string; // Institution | Degree | Field | Year
  companies?: string; // Company | Role
  skills?: string; // comma- or newline-separated
  interests?: string; // comma- or newline-separated
  projects?: string; // Name | tech1, tech2
  github_url?: string; // https://github.com/<user>
  linkedin_url?: string; // https://www.linkedin.com/in/<id>
  portfolio_url?: string; // personal site
  hometown?: string; // city you grew up in
  activities?: string; // comma- or newline-separated
}

// ---------- Startups / founders ----------
export type SourceKind = "primary" | "secondary"; // primary = source page is on the startup's own domain
export type MxProvider = "google" | "microsoft" | "zoho" | "other";

export interface Startup {
  id: number;
  name: string;
  domain: string;
  sector: string | null;
  city: string | null;
  stage: string | null;
  description: string | null;
  source_url: string;
  source_kind: SourceKind | null;
  founded_year: number | null;
  generic_email: string | null; // shared inbox (info@...), never a founder's personal address
  mx_ok: boolean | null;
  mx_provider: MxProvider | null;
}

export interface EmailCandidate {
  address: string;
  pattern: string | null;
  rank: number;
  confidence: number;
  is_guess: boolean;
  smtp: "accepted" | "rejected" | "tempfail" | null;
  evidence: { address?: string; url?: string; [key: string]: unknown }[];
}

export interface Founder {
  id: number;
  startup_id: number;
  name: string;
  role: string | null;
  education: string | null;
  past_companies: string | null;
  city: string | null;
  linkedin_url: string | null;
  source_url: string;
  source_kind: SourceKind | null;
  enrichment_source_url: string | null;
  email: string | null;
  email_status: EmailStatus;
  email_confidence: number;
  email_method: string | null;
  email_evidence_url: string | null;
  email_candidates: EmailCandidate[];
}
export interface FounderDetail extends Founder {
  startup: Startup;
}

// ---------- Matches ----------
export type ReasonType =
  | "same_city"
  | "hometown"
  | "same_college"
  | "past_company"
  | "domain_fit"
  | "sector_interest"
  | "role_fit";

/** A match reason. Every reason carries evidence from the profile and from a stored founder/startup field. */
export interface Reason {
  type: ReasonType;
  label: string; // chip text, e.g. "Same city: Ahmedabad"
  profile_snippet: string;
  founder_or_startup_field: string; // e.g. "startup.city: Ahmedabad"
  source_url: string;
  points: number;
  terms: string[]; // domain_fit only: top overlapping terms
  value: string; // the matched value (city, institution, company, sector, role or terms)
}

export interface Match {
  rank: number;
  score: number; // 0-100
  connection: string | null; // label of the strongest reason
  reasons: Reason[];
  founder: Founder;
  startup: Startup;
}

export interface MatchFilters {
  sector?: string;
  city?: string;
  status?: EmailStatus;
  q?: string;
}

// ---------- Emails ----------
export interface Claim {
  sentence: string;
  fact_type: string; // profile.<kind> | founder.<column> | startup.<column>
  fact_ref: string;
  source: string; // profile snippet, or "field: value"
  source_url: string | null;
}

export type UnsupportedKind =
  | "number"
  | "skill"
  | "city"
  | "name"
  | "url"
  | "cgpa"
  | "phone"
  | "product_claim"
  | "cliche"
  | "time"; // a time word ("recently", "last month") with no dated fact behind it

/** A "Facts used" chip: de-duplicated, no plain name chips, labelled by type. */
export interface FactUsed {
  label: string; // "Your skill", "Your project", "Founder role", "Startup sector", ...
  value: string;
  source: string;
  source_url: string | null;
}

export interface Unsupported {
  text: string;
  kind: UnsupportedKind;
  sentence: string;
}

export interface EmailDraft {
  outreach_id: number;
  founder_id: number;
  email_subject: string;
  email_body: string;
  word_count: number;
  claims: Claim[];
  facts_used: FactUsed[];
  faithful: boolean;
  unsupported: Unsupported[];
  to_email: string | null; // founder address on record; never used by test-send
  email_status: EmailStatus;
  email_confidence: number;
}

export interface EmailCheck {
  faithful: boolean;
  unsupported: Unsupported[];
  warnings: string[];
  word_count: number;
}

export interface Followup {
  outreach_id: number;
  founder_id: number;
  followup_subject: string;
  followup_body: string;
  claims: Claim[];
  facts_used: FactUsed[];
  faithful: boolean;
  unsupported: Unsupported[];
  follow_up_due: string | null;
}

export interface TestSendResult {
  outreach_id: number;
  sent_to: string;
  status: OutreachStatus;
  intended_recipient: string;
}

// ---------- Outreach ----------
export interface Outreach {
  id: number;
  founder_id: number;
  founder_name: string;
  startup_id: number;
  startup_name: string;
  email_subject: string;
  email_body: string;
  status: OutreachStatus;
  notes: string;
  sent_at: string | null;
  follow_up_due: string | null;
  followup_subject: string | null;
  followup_body: string | null;
  updated_at: string;
}

export type OutreachPatch = { id: number } & Partial<
  Pick<Outreach, "email_subject" | "email_body" | "status" | "notes">
>;

export interface DeletedData {
  profiles: number;
  outreach: number;
}

// ---------- Transport ----------
/** Every failed request throws this. `status` is 0 when the server could not be reached. */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;

  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

export function isApiError(e: unknown, status?: number): e is ApiError {
  return e instanceof ApiError && (status === undefined || e.status === status);
}

function messageFrom(detail: unknown, fallback: string): string {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    // FastAPI validation errors: [{loc, msg, ...}]
    return detail
      .map((d) => (typeof d === "object" && d && "msg" in d ? String((d as { msg: unknown }).msg) : String(d)))
      .join("; ");
  }
  return fallback;
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  headers.set("X-Session-Id", getSessionId());
  let res: Response;
  try {
    res = await fetch(`/api${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Is the backend running?");
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const detail = body && typeof body === "object" && "detail" in body ? body.detail : undefined;
    throw new ApiError(res.status, messageFrom(detail, `${res.status} ${res.statusText}`), detail);
  }
  return (await res.json()) as T;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

function query(params: Record<string, string | undefined>): string {
  const qs = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value) qs.set(key, value);
  }
  const s = qs.toString();
  return s ? `?${s}` : "";
}

export const api = {
  health: () => request<{ status: string }>("/health"),

  // profile (scoped to this browser's session)
  getProfile: () => request<ProfileFacts>("/profile"), // 404 when none yet
  uploadCv(file: File) {
    const form = new FormData();
    form.append("file", file);
    return request<ProfileFacts>("/profile/upload", { method: "POST", body: form }); // 422 for scanned PDFs
  },
  saveManual(fields: ManualProfileForm) {
    const form = new FormData();
    for (const [key, value] of Object.entries(fields)) {
      if (value) form.append(key, value);
    }
    return request<ProfileFacts>("/profile/manual", { method: "POST", body: form });
  },
  putProfile: (facts: ProfileFacts) => request<ProfileFacts>("/profile", json("PUT", facts)),
  deleteMe: () => request<DeletedData>("/me", { method: "DELETE" }),

  // matches and founders
  matches: (filters: MatchFilters = {}) => request<Match[]>(`/matches${query({ ...filters })}`), // 409: no profile
  founder: (id: number) => request<FounderDetail>(`/founders/${id}`),

  // emails
  generateEmails: (founder_ids: number[]) => request<EmailDraft[]>("/emails/generate", json("POST", { founder_ids })),
  checkEmail: (text: string, founder_id: number) =>
    request<EmailCheck>("/emails/check", json("POST", { text, founder_id })),
  followup: (outreach_id: number) => request<Followup>("/emails/followup", json("POST", { outreach_id })),
  testSend: (outreach_id: number) => request<TestSendResult>("/emails/test-send", json("POST", { outreach_id })), // 503: SMTP not configured

  // outreach
  outreach: (status?: OutreachStatus) => request<Outreach[]>(`/outreach${query({ status })}`),
  patchOutreach: (patch: OutreachPatch) => request<Outreach>("/outreach", json("PATCH", patch)),
};
