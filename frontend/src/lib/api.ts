// Typed client for the backend. Types mirror backend/app/schemas.py.

export type EmailStatus = "verified" | "likely" | "catch_all" | "unknown";
export type OutreachStatus = "drafted" | "test_sent" | "contacted" | "replied" | "no_reply" | "meeting";

export interface ProfileIn {
  education: string[];
  companies: string[];
  skills: string[];
  interests: string[];
  city: string;
}
export interface Profile extends ProfileIn {
  id: number;
  raw_text: string;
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
    return request<Profile>("/profile/upload", { method: "POST", body: form });
  },
  saveProfile: (p: ProfileIn) => request<Profile>("/profile/manual", json("POST", p)),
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
