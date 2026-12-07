import { useMemo, useState } from "react";
import { Link } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { Clock, Columns3, Loader2, MailPlus, PenLine } from "lucide-react";

import { PageHeader } from "@/components/Layout";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/States";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Select } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api, type Outreach, type OutreachStatus } from "@/lib/api";
import { OUTREACH_LABEL, OUTREACH_STATUSES, followUpText } from "@/lib/format";
import { keys, useOutreach, usePatchOutreach } from "@/lib/queries";
import { cn } from "@/lib/utils";

const SENT: OutreachStatus[] = ["contacted", "replied", "meeting", "no_reply"];

export function TrackerPage() {
  const outreach = useOutreach();
  const [startup, setStartup] = useState("");
  const [status, setStatus] = useState<OutreachStatus | "">("");

  const rows = outreach.data ?? [];
  const startups = useMemo(
    () => [...new Map(rows.map((o) => [o.startup_id, o.startup_name])).entries()].sort((a, b) => a[1].localeCompare(b[1])),
    [rows],
  );
  const filtered = rows.filter((o) => (!startup || String(o.startup_id) === startup) && (!status || o.status === status));
  const columns = status ? [status] : OUTREACH_STATUSES;

  const count = (s: OutreachStatus) => rows.filter((o) => o.status === s).length;
  const contacted = rows.filter((o) => SENT.includes(o.status)).length;
  const replied = count("replied") + count("meeting");
  const stats = [
    { label: "Drafted", value: count("drafted") },
    { label: "Test sent", value: count("test_sent") },
    { label: "Contacted", value: contacted },
    { label: "Replied", value: replied },
    { label: "Meetings", value: count("meeting") },
    { label: "Reply rate", value: contacted ? `${Math.round((replied / contacted) * 100)}%` : "—" },
  ];

  const header = <PageHeader title="Tracker" description="Where every conversation stands, and who is due a follow-up." />;
  if (outreach.isPending)
    return (
      <>
        {header}
        <div className="px-10 py-6">
          <SkeletonRows rows={4} className="h-24" />
        </div>
      </>
    );
  if (outreach.isError)
    return (
      <>
        {header}
        <ErrorState error={outreach.error} onRetry={() => outreach.refetch()} title="Couldn't load the tracker" />
      </>
    );
  if (rows.length === 0)
    return (
      <>
        {header}
        <EmptyState icon={<Columns3 />} title="Nothing to track yet" action={<Button asChild><Link to="/people">Find people</Link></Button>}>
          Drafts you generate appear here. Move them along as conversations happen.
        </EmptyState>
      </>
    );

  return (
    <>
      {header}
      <div className="space-y-6 px-10 py-6">
        <dl className="grid grid-cols-6 divide-x rounded-lg border bg-card">
          {stats.map((s) => (
            <div key={s.label} className="px-5 py-4">
              <dt className="text-xs uppercase tracking-wider text-muted-foreground">{s.label}</dt>
              <dd className="mt-1 font-serif text-2xl tabular-nums">{s.value}</dd>
            </div>
          ))}
        </dl>

        <div className="flex items-center gap-3">
          <Select aria-label="Filter by startup" value={startup} onChange={(e) => setStartup(e.target.value)} className="w-56">
            <option value="">All startups</option>
            {startups.map(([id, name]) => (
              <option key={id} value={id}>
                {name}
              </option>
            ))}
          </Select>
          <Select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value as OutreachStatus | "")} className="w-44">
            <option value="">All statuses</option>
            {OUTREACH_STATUSES.map((s) => (
              <option key={s} value={s}>
                {OUTREACH_LABEL[s]}
              </option>
            ))}
          </Select>
        </div>

        <div className="grid gap-4 overflow-x-auto pb-4" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(240px, 1fr))` }}>
          {columns.map((col) => {
            const cards = filtered.filter((o) => o.status === col);
            return (
              <section key={col} aria-label={OUTREACH_LABEL[col]} className="flex min-w-0 flex-col rounded-lg bg-secondary/60 p-2">
                <h2 className="flex items-center justify-between px-2 pb-2 pt-1 font-sans text-sm font-medium">
                  {OUTREACH_LABEL[col]}
                  <span className="text-xs text-muted-foreground tabular-nums">{cards.length}</span>
                </h2>
                <ul className="space-y-2">
                  {cards.map((o) => (
                    <li key={o.id}>
                      <TrackerCard o={o} />
                    </li>
                  ))}
                </ul>
                {cards.length === 0 && <p className="px-2 py-4 text-center text-xs text-muted-foreground">None</p>}
              </section>
            );
          })}
        </div>
      </div>
    </>
  );
}

function TrackerCard({ o }: { o: Outreach }) {
  const patch = usePatchOutreach();
  const qc = useQueryClient();
  const [notes, setNotes] = useState(o.notes);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showFollowup, setShowFollowup] = useState(false);
  const due = o.status === "contacted" && o.follow_up_due ? followUpText(o.follow_up_due) : null;

  async function draftFollowup() {
    setBusy(true);
    setError(null);
    try {
      await api.followup(o.id);
      await qc.invalidateQueries({ queryKey: keys.outreach });
      setShowFollowup(true);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <article className="space-y-3 rounded-md border bg-card p-3 text-sm">
      <div>
        <Link to={`/people/${o.founder_id}`} className="font-medium hover:underline">
          {o.founder_name}
        </Link>
        <p className="text-xs text-muted-foreground">{o.startup_name}</p>
      </div>
      {due && (
        <Badge variant={due.overdue ? "destructive" : "warning"}>
          <Clock /> {due.text}
        </Badge>
      )}
      <div className="space-y-1">
        <Label htmlFor={`status-${o.id}`} className="text-xs text-muted-foreground">
          Status
        </Label>
        <Select
          id={`status-${o.id}`}
          value={o.status}
          disabled={patch.isPending}
          className="w-full"
          onChange={(e) => patch.mutate({ id: o.id, status: e.target.value as OutreachStatus })}
        >
          {OUTREACH_STATUSES.map((s) => (
            <option key={s} value={s}>
              {OUTREACH_LABEL[s]}
            </option>
          ))}
        </Select>
      </div>
      <div className="space-y-1">
        <Label htmlFor={`notes-${o.id}`} className="text-xs text-muted-foreground">
          Notes
        </Label>
        <Textarea
          id={`notes-${o.id}`}
          rows={2}
          value={notes}
          placeholder="Saved when you leave the box"
          className="min-h-14 text-xs"
          onChange={(e) => setNotes(e.target.value)}
          onBlur={() => notes !== o.notes && patch.mutate({ id: o.id, notes })}
        />
      </div>
      <div className="flex flex-wrap gap-1.5">
        <Button asChild size="sm" variant="ghost">
          <Link to={`/emails?ids=${o.id}`}>
            <PenLine /> Open draft
          </Link>
        </Button>
        {SENT.includes(o.status) && o.status !== "replied" && o.status !== "meeting" && (
          <Button size="sm" variant="outline" onClick={draftFollowup} disabled={busy}>
            {busy ? <Loader2 className="animate-spin" /> : <MailPlus />} Draft follow-up
          </Button>
        )}
      </div>
      {(error || patch.isError) && <Alert variant="destructive">{error ?? (patch.error as Error).message}</Alert>}
      {o.followup_body && (
        <details open={showFollowup} className="rounded-md bg-secondary/60 p-2 text-xs">
          <summary className="cursor-pointer font-medium">Follow-up draft</summary>
          <p className="mt-2 font-medium">{o.followup_subject}</p>
          <p className={cn("mt-1 whitespace-pre-line leading-relaxed")}>{o.followup_body}</p>
        </details>
      )}
    </article>
  );
}
