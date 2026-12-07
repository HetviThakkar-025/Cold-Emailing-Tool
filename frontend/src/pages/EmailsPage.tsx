import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Info,
  Loader2,
  Mail,
  RefreshCw,
  Save,
  Send,
  ShieldCheck,
  ShieldQuestion,
} from "lucide-react";

import { Avatar } from "@/components/Avatar";
import { EmailStatusBadge } from "@/components/EmailStatusBadge";
import { PageHeader } from "@/components/Layout";
import { SourceLink } from "@/components/SourceLink";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/States";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip } from "@/components/ui/tooltip";
import { api, isApiError, type EmailCheck, type FactUsed, type Outreach, type TestSendResult } from "@/lib/api";
import { EMAIL_STATUS_HELP, OUTREACH_LABEL, WORD_MAX, WORD_MIN, wordCount } from "@/lib/format";
import { useDrafts, useFounder, useGenerateEmails, useOutreach, usePatchOutreach } from "@/lib/queries";
import { cn } from "@/lib/utils";

export function EmailsPage() {
  const [params, setParams] = useSearchParams();
  const outreach = useOutreach();
  const ids = params.get("ids")?.split(",").map(Number).filter(Boolean) ?? null;

  const list = useMemo(() => {
    const rows = outreach.data ?? [];
    if (ids?.length) return ids.map((id) => rows.find((o) => o.id === id)).filter((o): o is Outreach => Boolean(o));
    return rows.filter((o) => o.status === "drafted" || o.status === "test_sent").sort((a, b) => a.id - b.id);
  }, [outreach.data, params]);
  const index = Math.min(Number(params.get("i") ?? 0), Math.max(list.length - 1, 0));
  const current = list[index];
  const go = (i: number) => {
    const next = new URLSearchParams(params);
    next.set("i", String(i));
    setParams(next, { replace: true });
  };

  const header = (
    <PageHeader
      title="Emails"
      description="Review every draft before it goes anywhere. Each fact in a draft links back to where it came from."
      actions={
        list.length > 1 && (
          <nav aria-label="Drafts" className="flex items-center gap-2">
            <Button variant="outline" size="icon" aria-label="Previous draft" disabled={index === 0} onClick={() => go(index - 1)}>
              <ChevronLeft />
            </Button>
            <span className="min-w-16 text-center text-sm tabular-nums" aria-live="polite">
              {index + 1} of {list.length}
            </span>
            <Button variant="outline" size="icon" aria-label="Next draft" disabled={index >= list.length - 1} onClick={() => go(index + 1)}>
              <ChevronRight />
            </Button>
          </nav>
        )
      }
    />
  );

  return (
    <>
      {header}
      <div className="px-6 pt-5 xl:px-10">
        <Alert variant="info">
          <Info />
          Real founders are never emailed from this tool. "Send test to myself" delivers only to the address configured on the server.
        </Alert>
      </div>
      {outreach.isPending ? (
        <div className="px-10 py-6">
          <SkeletonRows rows={6} className="h-20" />
        </div>
      ) : outreach.isError ? (
        <ErrorState error={outreach.error} onRetry={() => outreach.refetch()} title="Couldn't load drafts" />
      ) : !current ? (
        <EmptyState icon={<Mail />} title="No drafts yet" action={<Button asChild><Link to="/people">Choose people</Link></Button>}>
          Select people on the People page and choose "Generate emails".
        </EmptyState>
      ) : (
        <DraftEditor key={`${current.id}:${current.updated_at}`} outreach={current} />
      )}
    </>
  );
}

function DraftEditor({ outreach }: { outreach: Outreach }) {
  const drafts = useDrafts();
  const generated = drafts.data?.[outreach.id];
  const [subject, setSubject] = useState(outreach.email_subject);
  const [body, setBody] = useState(outreach.email_body);
  const [check, setCheck] = useState<EmailCheck | null>(null);
  const [checkedText, setCheckedText] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [sendResult, setSendResult] = useState<{ ok: true; result: TestSendResult } | { ok: false; message: string } | null>(null);
  const [sending, setSending] = useState(false);
  const patch = usePatchOutreach();
  const regenerate = useGenerateEmails();

  const fullText = `${subject}\n${body}`;
  const generatedText = generated ? `${generated.email_subject}\n${generated.email_body}` : null;
  const words = wordCount(body);
  const dirty = subject !== outreach.email_subject || body !== outreach.email_body;

  // Faithfulness: from the last check, or from generation if the text is unchanged since.
  let faithful: boolean | null = null;
  if (check && checkedText === fullText) faithful = check.faithful;
  else if (generated && generatedText === fullText) faithful = generated.faithful;

  async function runCheck() {
    setChecking(true);
    setCheckError(null);
    try {
      const result = await api.checkEmail(fullText, outreach.founder_id);
      setCheck(result);
      setCheckedText(fullText);
    } catch (e) {
      setCheckError(e instanceof Error ? e.message : String(e));
    } finally {
      setChecking(false);
    }
  }

  async function save() {
    if (dirty) await patch.mutateAsync({ id: outreach.id, email_subject: subject, email_body: body });
  }

  async function sendTest() {
    setSending(true);
    setSendResult(null);
    try {
      await save();
      setSendResult({ ok: true, result: await api.testSend(outreach.id) });
    } catch (e) {
      const message = isApiError(e, 503)
        ? "SMTP not configured. Set SMTP_HOST and MY_EMAIL in the server's .env to send test emails to yourself."
        : e instanceof Error
          ? e.message
          : String(e);
      setSendResult({ ok: false, message });
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="grid grid-cols-1 gap-8 px-6 py-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,300px)] xl:px-10">
      <section aria-label="Draft" className="min-w-0 space-y-4">
        <div className="flex flex-wrap items-center gap-2">
          <Badge variant="outline">{OUTREACH_LABEL[outreach.status]}</Badge>
          <FaithfulBadge faithful={faithful} />
          <span className={cn("ml-auto text-sm tabular-nums", words < WORD_MIN || words > WORD_MAX ? "text-warning" : "text-muted-foreground")} aria-live="polite">
            {words} words <span className="text-muted-foreground">(aim for {WORD_MIN}–{WORD_MAX})</span>
          </span>
        </div>

        <div className="space-y-1.5">
          <Label htmlFor="subject">Subject</Label>
          <Input id="subject" value={subject} onChange={(e) => setSubject(e.target.value)} />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="body">Body</Label>
          <Textarea id="body" rows={16} value={body} onChange={(e) => setBody(e.target.value)} className="min-w-0 font-[inherit] text-[15px] leading-7" />
        </div>

        {check && checkedText === fullText && check.warnings.length > 0 && (
          <Alert variant="warning">
            <AlertTriangle />
            <div className="space-y-1.5">
              <p className="font-medium">Check these before sending (you can still save and send):</p>
              <ul className="list-disc space-y-1 pl-4">
                {check.unsupported.map((u) => (
                  <li key={`${u.kind}-${u.text}`} className="break-words">
                    <span className="font-medium">{u.text}</span>: {check.warnings.find((w) => w.startsWith(`"${u.text}"`))?.split(": ").slice(1).join(": ") ?? u.kind}
                    {u.sentence && <span className="block text-xs text-muted-foreground">in “{u.sentence}”</span>}
                  </li>
                ))}
                {check.warnings
                  .filter((w) => !w.startsWith('"'))
                  .map((w) => (
                    <li key={w}>{w}</li>
                  ))}
              </ul>
            </div>
          </Alert>
        )}
        {check && checkedText === fullText && check.warnings.length === 0 && (
          <Alert variant="success">
            <CheckCircle2 />
            Every fact in this text traces back to your profile or the founder's data.
          </Alert>
        )}
        {checkError && <Alert variant="destructive">{checkError}</Alert>}

        <div className="flex flex-wrap gap-2">
          <Button variant="outline" onClick={runCheck} disabled={checking}>
            {checking ? <Loader2 className="animate-spin" /> : <ShieldCheck />} Check
          </Button>
          <Button variant="outline" onClick={() => void save()} disabled={!dirty || patch.isPending}>
            {patch.isPending ? <Loader2 className="animate-spin" /> : <Save />} Save draft
          </Button>
          <Button variant="outline" onClick={sendTest} disabled={sending}>
            {sending ? <Loader2 className="animate-spin" /> : <Send />} Send test to myself
          </Button>
          <Button
            className="ml-auto"
            disabled={patch.isPending || outreach.status === "contacted"}
            onClick={async () => {
              await save();
              await patch.mutateAsync({ id: outreach.id, status: "contacted" });
            }}
          >
            <CheckCircle2 /> {outreach.status === "contacted" ? "Contacted" : "Mark as contacted"}
          </Button>
        </div>
        {patch.isError && <Alert variant="destructive">{(patch.error as Error).message}</Alert>}
        {sendResult &&
          (sendResult.ok ? (
            <Alert variant="success">
              <CheckCircle2 />
              <div>
                Test sent to <span className="font-medium">{sendResult.result.sent_to}</span>.
                <span className="block text-xs text-muted-foreground">Footer shows the intended recipient: {sendResult.result.intended_recipient}</span>
              </div>
            </Alert>
          ) : (
            <Alert variant="destructive">{sendResult.message}</Alert>
          ))}

        <FactsUsed facts={generated?.facts_used} onRegenerate={() => regenerate.mutate([outreach.founder_id])} regenerating={regenerate.isPending} />
      </section>

      <FounderSummary founderId={outreach.founder_id} />
    </div>
  );
}

function FaithfulBadge({ faithful }: { faithful: boolean | null }) {
  if (faithful === null)
    return (
      <Tooltip content="Edited since the last check. Press Check to verify every fact again.">
        <Badge variant="muted" tabIndex={0}>
          <ShieldQuestion /> Not checked
        </Badge>
      </Tooltip>
    );
  return faithful ? (
    <Badge variant="success">
      <ShieldCheck /> Faithful
    </Badge>
  ) : (
    <Badge variant="warning">
      <AlertTriangle /> Unsupported claims
    </Badge>
  );
}

const PROFILE_LABEL = /^Your /;

function FactsUsed({ facts, onRegenerate, regenerating }: { facts?: FactUsed[]; onRegenerate: () => void; regenerating: boolean }) {
  if (!facts) {
    return (
      <div className="rounded-md border border-dashed p-4 text-sm text-muted-foreground">
        The list of facts used is kept from when a draft is generated in this browser.{" "}
        <Button variant="link" className="h-auto p-0" onClick={onRegenerate} disabled={regenerating}>
          {regenerating ? "Regenerating…" : "Regenerate this draft"}
        </Button>{" "}
        to see it (this replaces unsaved edits).
      </div>
    );
  }
  // The server already de-duplicates, drops plain name chips and labels each chip by type.
  return (
    <section aria-label="Facts used" className="min-w-0 space-y-2">
      <h2 className="text-lg">Facts used</h2>
      <ul className="flex min-w-0 flex-wrap gap-1.5">
        {facts.map((f) => (
          <li key={`${f.label}|${f.value}`} className="min-w-0 max-w-full">
            <Tooltip
              className="max-w-full"
              content={
                <span>
                  <span className="block opacity-70">Source</span>
                  {f.source}
                  {f.source_url && <span className="block opacity-70">{f.source_url}</span>}
                </span>
              }
            >
              <Badge
                variant={PROFILE_LABEL.test(f.label) ? "accent" : "outline"}
                tabIndex={0}
                className="max-w-full min-w-0"
                aria-label={`${f.label}: ${f.value}`}
              >
                <span className="shrink-0 font-normal opacity-75">{f.label}</span>
                <span className="truncate">{f.value.length > 60 ? `${f.value.slice(0, 57)}…` : f.value}</span>
              </Badge>
            </Tooltip>
          </li>
        ))}
      </ul>
      <p className="text-xs text-muted-foreground">Teal chips come from your profile; outlined chips from the founder's or startup's stored data.</p>
    </section>
  );
}

function FounderSummary({ founderId }: { founderId: number }) {
  const founder = useFounder(founderId);
  if (founder.isPending) return <SkeletonRows rows={4} className="h-14" />;
  if (founder.isError) return <ErrorState error={founder.error} onRetry={() => founder.refetch()} />;
  const f = founder.data;
  return (
    <aside aria-label="Recipient" className="min-w-0 space-y-4 self-start rounded-lg border bg-card p-5 text-sm break-words">
      <div className="flex items-center gap-3">
        <Avatar name={f.name} className="size-10" />
        <div className="min-w-0">
          <Link to={`/people/${f.id}`} className="font-medium hover:underline">
            {f.name}
          </Link>
          <p className="truncate text-xs text-muted-foreground">{[f.role, f.startup.name].filter(Boolean).join(" · ")}</p>
        </div>
      </div>
      {f.startup.description && <p className="leading-relaxed text-muted-foreground">{f.startup.description}</p>}
      <div className="space-y-2 border-t pt-4">
        <p className="text-xs uppercase tracking-wider text-muted-foreground">Email on record</p>
        <div className="flex flex-wrap items-center gap-2">
          <span className="min-w-0 font-mono text-xs break-all">{f.email ?? "none found"}</span>
          <EmailStatusBadge status={f.email_status} confidence={f.email_confidence} />
        </div>
        {f.email_status !== "verified" && (
          <p className="flex gap-1.5 text-xs text-warning">
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0" aria-hidden /> {EMAIL_STATUS_HELP[f.email_status]}
          </p>
        )}
        {f.email_evidence_url && (
          <p className="text-xs">
            Evidence: <SourceLink url={f.email_evidence_url} />
          </p>
        )}
      </div>
      <p className="border-t pt-4 text-xs text-muted-foreground">
        Sending to the founder happens outside Proofr, from your own mail client, once you have checked the draft.
      </p>
      <RefreshHint />
    </aside>
  );
}

function RefreshHint() {
  return (
    <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
      <RefreshCw className="size-3" aria-hidden /> Regenerating from People replaces an unsent draft.
    </p>
  );
}
