import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, CheckCircle2, FileUp, Loader2, MapPin, Trash2, Upload } from "lucide-react";

import { ChipInput } from "@/components/ChipInput";
import { FactsPanel } from "@/components/FactsPanel";
import { PageHeader } from "@/components/Layout";
import { ErrorState, SkeletonRows } from "@/components/States";
import { Alert } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { api, isApiError, type ManualProfileForm, type ProfileFacts } from "@/lib/api";
import { clearDrafts, keys, useProfile, useSaveProfile } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Step = "source" | "more";

function uploadError(e: unknown): string {
  if (isApiError(e, 422)) return `${e.message} Try "Enter manually" instead.`;
  if (isApiError(e, 413)) return "That PDF is over 10 MB. Export a smaller copy and try again.";
  if (isApiError(e, 415)) return "Please upload a PDF file.";
  return e instanceof Error ? e.message : String(e);
}

export function ProfilePage() {
  const profile = useProfile();
  const [facts, setFacts] = useState<ProfileFacts | null>(null);
  const [dirty, setDirty] = useState(false);
  const [step, setStep] = useState<Step>("source");
  const [deleted, setDeleted] = useState(false);
  const qc = useQueryClient();

  // Start from the saved profile once it loads.
  useEffect(() => {
    if (profile.data && facts === null) {
      setFacts(profile.data);
      setStep("more");
    }
  }, [profile.data, facts]);

  async function deleteMyData() {
    if (!window.confirm("Delete your profile and all your drafts and tracker history? This cannot be undone.")) return;
    await api.deleteMe();
    clearDrafts();
    qc.clear();
    setFacts(null);
    setDirty(false);
    setStep("source");
    setDeleted(true);
  }

  const header = (
    <PageHeader
      title="Your profile"
      description="Everything Proofr says about you in an email comes from the facts on the right. Check them before you continue."
      actions={
        (facts || profile.data) && (
          <Button variant="outline" onClick={deleteMyData}>
            <Trash2 /> Delete my data
          </Button>
        )
      }
    />
  );

  if (profile.isPending) {
    return (
      <>
        {header}
        <div className="px-10 py-8">
          <SkeletonRows rows={5} className="h-16" />
        </div>
      </>
    );
  }
  if (profile.isError) {
    return (
      <>
        {header}
        <ErrorState error={profile.error} onRetry={() => profile.refetch()} title="Couldn't load your profile" />
      </>
    );
  }

  return (
    <>
      {header}
      <div className="grid grid-cols-[minmax(0,1fr)_380px] gap-10 px-10 py-8">
        <div className="min-w-0 space-y-8">
          {deleted && (
            <Alert variant="success">
              <CheckCircle2 />
              Your profile, drafts and tracker history were deleted.
            </Alert>
          )}
          <Steps step={step} canGoNext={facts !== null} onStep={setStep} />
          {step === "source" ? (
            <SourceStep
              onFacts={(f) => {
                setFacts(f);
                setDirty(false);
                setDeleted(false);
                setStep("more");
                void qc.invalidateQueries({ queryKey: keys.profile });
              }}
            />
          ) : (
            facts && <MoreStep facts={facts} onBack={() => setStep("source")} />
          )}
        </div>

        <aside aria-label="What we read" className="self-start rounded-lg border bg-card">
          <div className="flex items-center justify-between border-b px-4 py-3">
            <h2 className="text-lg">What we read</h2>
            {dirty && facts && <SaveFactsButton facts={facts} onSaved={() => setDirty(false)} />}
          </div>
          <div className="max-h-[calc(100vh-14rem)] overflow-y-auto p-3">
            {facts ? (
              <FactsPanel
                facts={facts}
                onChange={(f) => {
                  setFacts(f);
                  setDirty(true);
                }}
              />
            ) : (
              <p className="px-2 py-6 text-center text-sm text-muted-foreground">
                Upload your CV or fill in the form, and the facts we extract will appear here. Hover any fact to see the line it came from.
              </p>
            )}
          </div>
        </aside>
      </div>
    </>
  );
}

function SaveFactsButton({ facts, onSaved }: { facts: ProfileFacts; onSaved: () => void }) {
  const save = useSaveProfile();
  return (
    <div className="flex items-center gap-2">
      {save.isError && <span className="text-xs text-destructive">{(save.error as Error).message}</span>}
      <Button size="sm" disabled={save.isPending} onClick={() => save.mutate(facts, { onSuccess: onSaved })}>
        {save.isPending && <Loader2 className="animate-spin" />} Save changes
      </Button>
    </div>
  );
}

function Steps({ step, canGoNext, onStep }: { step: Step; canGoNext: boolean; onStep: (s: Step) => void }) {
  const items: { id: Step; label: string }[] = [
    { id: "source", label: "Your background" },
    { id: "more", label: "Tell us more" },
  ];
  return (
    <ol className="flex items-center gap-3 text-sm" aria-label="Steps">
      {items.map((item, i) => (
        <li key={item.id} className="flex items-center gap-3">
          {i > 0 && <span className="h-px w-10 bg-border" aria-hidden />}
          <button
            type="button"
            disabled={item.id === "more" && !canGoNext}
            aria-current={step === item.id ? "step" : undefined}
            onClick={() => onStep(item.id)}
            className={cn(
              "flex items-center gap-2 rounded-md px-1 disabled:opacity-50",
              step === item.id ? "font-medium text-foreground" : "text-muted-foreground",
            )}
          >
            <span
              className={cn(
                "inline-flex size-6 items-center justify-center rounded-full border text-xs",
                step === item.id && "border-primary bg-primary text-primary-foreground",
              )}
            >
              {i + 1}
            </span>
            {item.label}
          </button>
        </li>
      ))}
    </ol>
  );
}

function SourceStep({ onFacts }: { onFacts: (f: ProfileFacts) => void }) {
  const [mode, setMode] = useState<"upload" | "manual">("upload");
  return (
    <section className="space-y-5">
      <div role="tablist" aria-label="How to add your background" className="inline-flex rounded-md border bg-card p-1">
        {(["upload", "manual"] as const).map((m) => (
          <button
            key={m}
            role="tab"
            type="button"
            aria-selected={mode === m}
            onClick={() => setMode(m)}
            className={cn("rounded px-4 py-1.5 text-sm", mode === m ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground")}
          >
            {m === "upload" ? "Upload CV" : "Enter manually"}
          </button>
        ))}
      </div>
      {mode === "upload" ? <UploadCv onFacts={onFacts} /> : <ManualForm onFacts={onFacts} />}
    </section>
  );
}

function UploadCv({ onFacts }: { onFacts: (f: ProfileFacts) => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function upload(file: File | undefined) {
    if (!file) return;
    setError(null);
    if (!file.name.toLowerCase().endsWith(".pdf") && file.type !== "application/pdf") {
      setError("Please upload a PDF file.");
      return;
    }
    setBusy(true);
    try {
      onFacts(await api.uploadCv(file));
    } catch (e) {
      setError(uploadError(e));
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }

  return (
    <div className="space-y-4">
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          void upload(e.dataTransfer.files[0]);
        }}
        className={cn(
          "flex flex-col items-center justify-center rounded-lg border-2 border-dashed px-6 py-14 text-center transition-colors",
          over ? "border-primary bg-accent" : "border-input bg-card",
        )}
      >
        {busy ? (
          <Loader2 className="mb-3 size-8 animate-spin text-primary" aria-hidden />
        ) : (
          <FileUp className="mb-3 size-8 text-muted-foreground" aria-hidden />
        )}
        <p className="font-medium">{busy ? "Reading your CV…" : "Drop your CV here"}</p>
        <p className="mt-1 text-sm text-muted-foreground">PDF with selectable text, up to 10 MB. Phone numbers are removed.</p>
        <Button className="mt-5" variant="outline" disabled={busy} onClick={() => input.current?.click()}>
          <Upload /> Choose PDF
        </Button>
        <input
          ref={input}
          type="file"
          accept="application/pdf,.pdf"
          className="sr-only"
          tabIndex={-1}
          aria-label="CV PDF"
          onChange={(e) => void upload(e.target.files?.[0])}
        />
      </div>
      {error && <Alert variant="destructive">{error}</Alert>}
    </div>
  );
}

const MANUAL_FIELDS: { key: keyof ManualProfileForm; label: string; hint?: string; multiline?: boolean }[] = [
  { key: "name", label: "Full name" },
  { key: "email", label: "Email" },
  { key: "education", label: "Education", hint: "One per line: Institution | Degree | Field | Years", multiline: true },
  { key: "companies", label: "Experience", hint: "One per line: Company | Role | what you did (separate several with ;)", multiline: true },
  { key: "skills", label: "Skills", hint: "Comma-separated" },
  { key: "projects", label: "Projects", hint: "One per line: Name | tech1, tech2 | what you did (separate several with ;)", multiline: true },
  { key: "github_url", label: "GitHub URL" },
  { key: "linkedin_url", label: "LinkedIn URL" },
  { key: "portfolio_url", label: "Website" },
];

function ManualForm({ onFacts }: { onFacts: (f: ProfileFacts) => void }) {
  const [form, setForm] = useState<ManualProfileForm>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onFacts(await api.saveManual(form));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="grid grid-cols-2 gap-x-5 gap-y-4">
      {MANUAL_FIELDS.map((f) => (
        <div key={f.key} className={cn("space-y-1.5", f.multiline && "col-span-2")}>
          <Label htmlFor={`m-${f.key}`}>{f.label}</Label>
          {f.multiline ? (
            <Textarea
              id={`m-${f.key}`}
              rows={3}
              aria-describedby={f.hint ? `m-${f.key}-hint` : undefined}
              value={form[f.key] ?? ""}
              onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
            />
          ) : (
            <Input
              id={`m-${f.key}`}
              aria-describedby={f.hint ? `m-${f.key}-hint` : undefined}
              value={form[f.key] ?? ""}
              onChange={(e) => setForm({ ...form, [f.key]: e.target.value })}
            />
          )}
          {f.hint && (
            <p id={`m-${f.key}-hint`} className="text-xs text-muted-foreground">
              {f.hint}
            </p>
          )}
        </div>
      ))}
      {error && (
        <Alert variant="destructive" className="col-span-2">
          {error}
        </Alert>
      )}
      <div className="col-span-2">
        <Button type="submit" disabled={busy || !form.name}>
          {busy && <Loader2 className="animate-spin" />} Read my details
        </Button>
      </div>
    </form>
  );
}

function MoreStep({ facts, onBack }: { facts: ProfileFacts; onBack: () => void }) {
  const navigate = useNavigate();
  const save = useSaveProfile();
  const [city, setCity] = useState(facts.city?.value ?? "");
  const [hometown, setHometown] = useState(facts.hometown?.value ?? "");
  const [interests, setInterests] = useState(facts.interests.map((i) => i.name));
  const [activities, setActivities] = useState(facts.activities.map((a) => a.name));

  function keep<T extends { name: string }>(old: T[], names: string[], make: (n: string) => T): T[] {
    // Facts the user kept retain their original provenance; new ones are typed by the user.
    return names.map((n) => old.find((o) => o.name === n) ?? make(n));
  }

  function submit(e: FormEvent) {
    e.preventDefault();
    const typed = (value: string, old: ProfileFacts["city"]) =>
      !value.trim() ? null : old && old.value === value.trim() ? old : { value: value.trim(), source_snippet: value.trim(), source: "manual" as const };
    const next: ProfileFacts = {
      ...facts,
      city: typed(city, facts.city),
      hometown: typed(hometown, facts.hometown),
      interests: keep(facts.interests, interests, (n) => ({ name: n, source_snippet: n, source: "manual" })),
      activities: keep(facts.activities, activities, (n) => ({ name: n, source_snippet: n, source: "manual" })),
    };
    save.mutate(next, { onSuccess: () => navigate("/people") });
  }

  return (
    <form onSubmit={submit} className="max-w-2xl space-y-6">
      <div>
        <h2 className="text-2xl">Tell us more</h2>
        <p className="mt-1 text-sm text-muted-foreground">
          These help find real connections: founders in your city or hometown, and startups in the areas you care about.
        </p>
      </div>
      {!city.trim() && (
        <p id="city-hint" className="flex items-center gap-2 rounded-md border border-dashed px-3 py-2 text-sm text-muted-foreground">
          <MapPin className="size-4 shrink-0 text-primary" aria-hidden />
          Add your city to unlock same-city matches
        </p>
      )}
      <div className="grid grid-cols-2 gap-5">
        <div className="space-y-1.5">
          <Label htmlFor="city">City you live in</Label>
          <Input
            id="city"
            value={city}
            onChange={(e) => setCity(e.target.value)}
            placeholder="e.g. Pune"
            aria-describedby={city.trim() ? undefined : "city-hint"}
          />
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="hometown">Hometown</Label>
          <Input id="hometown" value={hometown} onChange={(e) => setHometown(e.target.value)} placeholder="e.g. Surat" />
        </div>
      </div>
      <ChipInput
        label="Interests"
        hint="Areas you want to work in. Press Enter after each."
        values={interests}
        onChange={setInterests}
        placeholder="e.g. fintech, climate, AI"
      />
      <ChipInput
        label="Activities"
        hint="Clubs, sports, volunteering, hackathons."
        values={activities}
        onChange={setActivities}
        placeholder="e.g. robotics club"
      />
      {save.isError && <Alert variant="destructive">{(save.error as Error).message}</Alert>}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? <Loader2 className="animate-spin" /> : null} Continue to people <ArrowRight />
        </Button>
        <Button variant="ghost" onClick={onBack}>
          Replace CV or details
        </Button>
      </div>
      <p className="text-xs text-muted-foreground">Continue also saves any edits you made in "What we read".</p>
    </form>
  );
}
