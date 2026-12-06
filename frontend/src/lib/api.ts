// Typed client for the backend. Types mirror backend/app/schemas.py.

export type EmailStatus = "verified" | "likely" | "catch_all" | "unknown";
export type OutreachStatus = "drafted" | "test_sent" | "contacted" | "replied" | "no_reply" | "meeting";

// Every fact carries provenance: the exact CV line (or typed text) it came from.
// cv: CV text; cv_link: a hyperlink annotation in the CV PDF; manual: typed by the user
export type FactSource = "cv" | "cv_link" | "manual";
interface Provenance {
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
}
export interface SkillFact extends Provenance {
  name: string;
  category: string | null;
}
export interface InterestFact extends Provenance {
  name: string;
}
export interface ProjectFact extends Provenance {
  name: string;
  tech: string[];
}
export interface ProfileFacts {
  name: ValueFact | null;
  email: ValueFact | null;
  city: ValueFact | null;
  github_url: ValueFact | null;
  linkedin_url: ValueFact | null;
  portfolio_url: ValueFact | null;
  education: EducationFact[];
  companies: CompanyFact[];
  skills: SkillFact[];
  interests: InterestFact[];
  projects: ProjectFact[];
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
}

export interface Startup {
  id: number;
  name: string;
  domain: string;
  sector: string;
  city: string;
  stage: string;
  description: string;
  source_url: string;
}

export interface Founder {
  id: number;
  startup_id: number;
  name: string;
  role: string;
  education: string;
  past_companies: string;
  city: string;
  linkedin_url: string;
  source_url: string;
  email: string;
  email_status: EmailStatus;
  email_confidence: number;
  email_method: string;
}
export interface FounderDetail extends Founder {
  startup: Startup;
}

export interface Match {
  founder: Founder;
  startup: Startup;
  score: number;
  reasons: string[];
}

export interface EmailDraft {
  outreach_id: number;
  founder_id: number;
  email_subject: string;
  email_body: string;
}

export interface Outreach {
  id: number;
  founder_id: number;
  email_subject: string;
  email_body: string;
  status: OutreachStatus;
  notes: string;
  updated_at: string;
}

export type OutreachPatch = { id: number } & Partial<Pick<Outreach, "email_subject" | "email_body" | "status" | "notes">>;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`/api${path}`, init);
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}));
    throw new Error(detail?.detail ? String(detail.detail) : `${res.status} ${res.statusText}`);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  uploadCv(file: File) {
    const form = new FormData();
    form.append("file", file);
    return request<ProfileFacts>("/profile/upload", { method: "POST", body: form });
  },
  saveProfile(fields: ManualProfileForm) {
    const form = new FormData();
    for (const [key, value] of Object.entries(fields)) {
      if (value) form.append(key, value);
    }
    return request<ProfileFacts>("/profile/manual", { method: "POST", body: form });
  },
  matches: () => request<Match[]>("/matches"),
  founder: (id: number) => request<FounderDetail>(`/founders/${id}`),
  generateEmail: (founder_id: number) => request<EmailDraft>("/emails/generate", json("POST", { founder_id })),
  testSend: (outreach_id: number) =>
    request<{ outreach_id: number; sent_to: string; status: OutreachStatus }>(
      "/emails/test-send",
      json("POST", { outreach_id }),
    ),
  outreach: (status?: OutreachStatus) => request<Outreach[]>(`/outreach${status ? `?status=${status}` : ""}`),
  patchOutreach: (patch: OutreachPatch) => request<Outreach>("/outreach", json("PATCH", patch)),
};
