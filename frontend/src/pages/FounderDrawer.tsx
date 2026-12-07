import type { ReactNode } from "react";
import { useNavigate } from "react-router";
import { AlertTriangle, Loader2, Mail } from "lucide-react";

import { Avatar } from "@/components/Avatar";
import { EmailStatusBadge } from "@/components/EmailStatusBadge";
import { SourceKindBadge, SourceLink } from "@/components/SourceLink";
import { ErrorState, SkeletonRows } from "@/components/States";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet } from "@/components/ui/sheet";
import type { FounderDetail, Match } from "@/lib/api";
import { EMAIL_STATUS_HELP, percent } from "@/lib/format";
import { useFounder, useGenerateEmails } from "@/lib/queries";

export function FounderDrawer({ founderId, match, onClose }: { founderId: number; match?: Match; onClose: () => void }) {
  const founder = useFounder(founderId);
  return (
    <Sheet open onClose={onClose} title={founder.data?.name ?? match?.founder.name ?? "Founder"}>
      {founder.isPending ? (
        <SkeletonRows rows={6} className="h-16" />
      ) : founder.isError ? (
        <ErrorState error={founder.error} onRetry={() => founder.refetch()} title="Couldn't load this founder" />
      ) : (
        <FounderBody f={founder.data} match={match} />
      )}
    </Sheet>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3 border-t pt-5">
      <h3 className="font-serif text-lg">{title}</h3>
      {children}
    </section>
  );
}

function FounderBody({ f, match }: { f: FounderDetail; match?: Match }) {
  const navigate = useNavigate();
  const generate = useGenerateEmails();
  const s = f.startup;
  const unverified = f.email_status !== "verified";

  return (
    <div className="space-y-6">
      <div className="flex items-start gap-4">
        <Avatar name={f.name} className="size-12 text-lg" />
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-sm text-muted-foreground">
            {[f.role, s.name].filter(Boolean).join(" · ")}
            {f.city ? ` · ${f.city}` : ""}
          </p>
          {match && (
            <p className="text-sm">
              Rank <span className="font-medium">{match.rank}</span> · score {match.score}/100
            </p>
          )}
        </div>
        <Button
          disabled={generate.isPending}
          onClick={() =>
            generate.mutate([f.id], { onSuccess: (drafts) => navigate(`/emails?ids=${drafts.map((d) => d.outreach_id).join(",")}`) })
          }
        >
          {generate.isPending ? <Loader2 className="animate-spin" /> : <Mail />} Draft email
        </Button>
      </div>
      {generate.isError && <Alert variant="destructive">{(generate.error as Error).message}</Alert>}

      <dl className="grid grid-cols-[8rem_1fr] gap-x-4 gap-y-2 text-sm">
        {f.education && (
          <>
            <dt className="text-muted-foreground">Education</dt>
            <dd>{f.education}</dd>
          </>
        )}
        {f.past_companies && (
          <>
            <dt className="text-muted-foreground">Past companies</dt>
            <dd>{f.past_companies}</dd>
          </>
        )}
        {f.linkedin_url && (
          <>
            <dt className="text-muted-foreground">LinkedIn</dt>
            <dd>
              <SourceLink url={f.linkedin_url} label="Profile" />
            </dd>
          </>
        )}
      </dl>

      <Section title={s.name}>
        <div className="flex flex-wrap gap-1.5">
          {s.sector && <Badge variant="outline">{s.sector}</Badge>}
          {s.stage && <Badge variant="outline">{s.stage}</Badge>}
          {s.city && <Badge variant="outline">{s.city}</Badge>}
          {s.founded_year && <Badge variant="outline">Founded {s.founded_year}</Badge>}
        </div>
        {s.description && <p className="text-sm leading-relaxed">{s.description}</p>}
        <ul className="space-y-1.5 text-sm">
          <li className="flex items-center gap-2">
            <span className="w-28 text-muted-foreground">Startup source</span>
            <SourceLink url={s.source_url} />
            <SourceKindBadge kind={s.source_kind} />
          </li>
          <li className="flex items-center gap-2">
            <span className="w-28 text-muted-foreground">Founder source</span>
            <SourceLink url={f.source_url} />
            <SourceKindBadge kind={f.source_kind} />
          </li>
          {f.enrichment_source_url && (
            <li className="flex items-center gap-2">
              <span className="w-28 text-muted-foreground">Background</span>
              <SourceLink url={f.enrichment_source_url} />
            </li>
          )}
        </ul>
      </Section>

      <Section title="Why relevant">
        {!match ? (
          <p className="text-sm text-muted-foreground">Loading reasons…</p>
        ) : match.reasons.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No direct connection found between your profile and this founder. Proofr never invents one.
          </p>
        ) : (
          <ul className="space-y-3">
            {match.reasons.map((r) => (
              <li key={r.type} className="rounded-md border bg-card p-3 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{r.label}</span>
                  <span className="text-xs text-muted-foreground tabular-nums">+{Math.round(r.points)}</span>
                </div>
                <dl className="mt-2 grid grid-cols-[3.5rem_1fr] gap-x-2 gap-y-1 text-xs">
                  <dt className="text-muted-foreground">You</dt>
                  <dd>“{r.profile_snippet}”</dd>
                  <dt className="text-muted-foreground">Them</dt>
                  <dd className="break-words">{r.founder_or_startup_field}</dd>
                  <dt className="text-muted-foreground">Source</dt>
                  <dd>
                    <SourceLink url={r.source_url} />
                  </dd>
                </dl>
              </li>
            ))}
          </ul>
        )}
      </Section>

      <Section title="Email">
        <div className="flex items-center gap-2 text-sm">
          <span className="font-medium">{f.email ?? "No address found"}</span>
          <EmailStatusBadge status={f.email_status} confidence={f.email_confidence} />
        </div>
        {unverified && (
          <Alert variant="warning">
            <AlertTriangle />
            {EMAIL_STATUS_HELP[f.email_status]}
          </Alert>
        )}
        {f.email_method && <p className="text-xs text-muted-foreground">Method: {f.email_method}</p>}
        {f.email_evidence_url && (
          <p className="text-xs">
            Evidence: <SourceLink url={f.email_evidence_url} />
          </p>
        )}
        {f.email_candidates.length > 0 && (
          <ol className="divide-y rounded-md border bg-card text-sm">
            {f.email_candidates.map((c) => (
              <li key={c.address} className="flex items-center gap-3 px-3 py-2">
                <span className="w-5 text-xs text-muted-foreground tabular-nums">{c.rank}</span>
                <span className="min-w-0 flex-1 truncate font-mono text-xs">{c.address}</span>
                {c.pattern && <span className="text-xs text-muted-foreground">{c.pattern}</span>}
                {c.smtp && <Badge variant={c.smtp === "accepted" ? "success" : "muted"}>SMTP {c.smtp}</Badge>}
                {c.is_guess && <Badge variant="muted">guess</Badge>}
                <span className="w-10 text-right text-xs tabular-nums">{percent(c.confidence)}</span>
              </li>
            ))}
          </ol>
        )}
        {s.generic_email && (
          <p className="text-xs text-muted-foreground">
            Shared inbox: <span className="font-mono">{s.generic_email}</span> (not a personal address)
          </p>
        )}
      </Section>
    </div>
  );
}
