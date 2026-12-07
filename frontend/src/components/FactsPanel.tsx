import { useState, type ReactNode } from "react";
import { Check, Pencil, Trash2, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Tooltip } from "@/components/ui/tooltip";
import type { FactSource, ProfileFacts, Provenance } from "@/lib/api";

const SOURCE_LABEL: Record<FactSource, string> = {
  cv: "From your CV",
  cv_link: "A link in your CV",
  manual: "Typed by you",
};

function provenance(p: Provenance): string {
  return p.source_snippet ? `${SOURCE_LABEL[p.source]}: “${p.source_snippet}”` : SOURCE_LABEL[p.source];
}

const manual = (snippet: string): Provenance => ({ source: "manual", source_snippet: snippet });
/** "What you did" lines: one per ";" in the edit box. The email's proof sentence is written from these. */
const splitDetails = (text: string | undefined) => (text ?? "").split(";").map((d) => d.trim()).filter(Boolean);
const joinDetails = (details: string[]) => details.join("; ");
const withDetails = (lead: string | undefined, details: string[]) =>
  [lead, ...details].filter(Boolean).join(" · ") || undefined;

type Field = { key: string; label: string; value: string };

/** One fact: text with its source on hover/focus, plus edit and remove. */
function FactRow({
  text,
  detail,
  prov,
  fields,
  onSave,
  onRemove,
}: {
  text: string;
  detail?: string;
  prov: Provenance;
  fields: Field[];
  onSave: (values: Record<string, string>) => void;
  onRemove: () => void;
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Record<string, string>>({});

  if (editing) {
    return (
      <li className="rounded-md border bg-card p-3">
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            onSave(draft);
            setEditing(false);
          }}
        >
          {fields.map((f, i) => (
            <Input
              key={f.key}
              aria-label={f.label}
              placeholder={f.label}
              autoFocus={i === 0}
              value={draft[f.key] ?? ""}
              onChange={(e) => setDraft({ ...draft, [f.key]: e.target.value })}
            />
          ))}
          <div className="flex justify-end gap-1.5">
            <Button size="sm" variant="ghost" onClick={() => setEditing(false)}>
              <X /> Cancel
            </Button>
            <Button size="sm" type="submit">
              <Check /> Save
            </Button>
          </div>
        </form>
      </li>
    );
  }

  return (
    <li className="group flex items-start justify-between gap-2 rounded-md px-2 py-1.5 hover:bg-secondary">
      <Tooltip content={provenance(prov)} className="min-w-0">
        <span tabIndex={0} className="min-w-0 rounded-sm text-sm">
          <span className="block truncate">{text}</span>
          {detail && <span className="block truncate text-xs text-muted-foreground">{detail}</span>}
        </span>
      </Tooltip>
      <span className="flex shrink-0 gap-0.5 opacity-60 group-hover:opacity-100 group-focus-within:opacity-100">
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label={`Edit ${text}`}
          onClick={() => {
            setDraft(Object.fromEntries(fields.map((f) => [f.key, f.value])));
            setEditing(true);
          }}
        >
          <Pencil />
        </Button>
        <Button size="icon-sm" variant="ghost" aria-label={`Remove ${text}`} onClick={onRemove}>
          <Trash2 />
        </Button>
      </span>
    </li>
  );
}

function Group({ title, empty, children }: { title: string; empty: boolean; children: ReactNode }) {
  return (
    <section className="space-y-1">
      <h3 className="px-2 text-xs font-medium uppercase tracking-wider text-muted-foreground">{title}</h3>
      {empty ? <p className="px-2 py-1 text-sm text-muted-foreground">Nothing found.</p> : <ul className="space-y-0.5">{children}</ul>}
    </section>
  );
}

const without = <T,>(list: T[], i: number) => list.filter((_, j) => j !== i);
const replace = <T,>(list: T[], i: number, item: T) => list.map((x, j) => (j === i ? item : x));

export function FactsPanel({ facts, onChange }: { facts: ProfileFacts; onChange: (facts: ProfileFacts) => void }) {
  const set = (patch: Partial<ProfileFacts>) => onChange({ ...facts, ...patch });
  const links = (["github_url", "linkedin_url", "portfolio_url"] as const).filter((k) => facts[k]);
  const LINK_LABEL = { github_url: "GitHub", linkedin_url: "LinkedIn", portfolio_url: "Website" };

  return (
    <div className="space-y-5">
      {facts.name && (
        <Group title="Name" empty={false}>
          <FactRow
            text={facts.name.value}
            prov={facts.name}
            fields={[{ key: "value", label: "Name", value: facts.name.value }]}
            onSave={(v) => set({ name: { value: v.value, ...manual(v.value) } })}
            onRemove={() => set({ name: null })}
          />
        </Group>
      )}

      <Group title="Education" empty={facts.education.length === 0}>
        {facts.education.map((e, i) => {
          const study = [e.degree, e.field].filter(Boolean).join(" in ");
          const years = e.start_year ? `${e.start_year} – ${e.end_year ?? "present"}` : e.year ? String(e.year) : "";
          return (
            <FactRow
              key={i}
              text={e.institution || study || "Education"}
              detail={[e.institution ? study : "", years].filter(Boolean).join(" · ")}
              prov={e}
              fields={[
                { key: "institution", label: "Institution", value: e.institution ?? "" },
                { key: "degree", label: "Degree", value: e.degree ?? "" },
                { key: "field", label: "Field", value: e.field ?? "" },
              ]}
              onSave={(v) =>
                set({
                  education: replace(facts.education, i, {
                    ...e,
                    institution: v.institution || null,
                    degree: v.degree || null,
                    field: v.field || null,
                    ...manual([v.institution, v.degree, v.field].filter(Boolean).join(" | ")),
                  }),
                })
              }
              onRemove={() => set({ education: without(facts.education, i) })}
            />
          );
        })}
      </Group>

      <Group title="Experience" empty={facts.companies.length === 0}>
        {facts.companies.map((c, i) => (
          <FactRow
            key={i}
            text={c.name}
            detail={withDetails(c.role ?? undefined, c.details)}
            prov={c}
            fields={[
              { key: "name", label: "Company", value: c.name },
              { key: "role", label: "Role", value: c.role ?? "" },
              { key: "details", label: "What you did (separate with ;)", value: joinDetails(c.details) },
            ]}
            onSave={(v) => {
              if (!v.name) return;
              const details = splitDetails(v.details);
              set({
                companies: replace(facts.companies, i, {
                  name: v.name,
                  role: v.role || null,
                  details,
                  ...manual([v.name, v.role ?? "", joinDetails(details)].filter(Boolean).join(" | ")),
                }),
              });
            }}
            onRemove={() => set({ companies: without(facts.companies, i) })}
          />
        ))}
      </Group>

      <Group title="Skills" empty={facts.skills.length === 0}>
        {facts.skills.map((s, i) => (
          <FactRow
            key={i}
            text={s.name}
            prov={s}
            fields={[{ key: "name", label: "Skill", value: s.name }]}
            onSave={(v) => v.name && set({ skills: replace(facts.skills, i, { ...s, name: v.name, ...manual(v.name) }) })}
            onRemove={() => set({ skills: without(facts.skills, i) })}
          />
        ))}
      </Group>

      <Group title="Projects" empty={facts.projects.length === 0}>
        {facts.projects.map((p, i) => (
          <FactRow
            key={i}
            text={p.name}
            detail={withDetails(p.tech.join(", "), p.details)}
            prov={p}
            fields={[
              { key: "name", label: "Project name", value: p.name },
              { key: "tech", label: "Tech, comma-separated", value: p.tech.join(", ") },
              { key: "details", label: "What you did (separate with ;)", value: joinDetails(p.details) },
            ]}
            onSave={(v) => {
              if (!v.name) return;
              const tech = (v.tech ?? "").split(",").map((t) => t.trim()).filter(Boolean);
              const details = splitDetails(v.details);
              set({
                projects: replace(facts.projects, i, {
                  name: v.name,
                  tech,
                  details,
                  ...manual([v.name, tech.join(", "), joinDetails(details)].join(" | ").replace(/( \| )+$/, "")),
                }),
              });
            }}
            onRemove={() => set({ projects: without(facts.projects, i) })}
          />
        ))}
      </Group>

      <Group title="Links" empty={links.length === 0}>
        {links.map((k) => {
          const fact = facts[k]!;
          return (
            <FactRow
              key={k}
              text={LINK_LABEL[k]}
              detail={fact.value}
              prov={fact}
              fields={[{ key: "value", label: `${LINK_LABEL[k]} URL`, value: fact.value }]}
              onSave={(v) => set({ [k]: v.value ? { value: v.value, ...manual(v.value) } : null })}
              onRemove={() => set({ [k]: null })}
            />
          );
        })}
      </Group>
    </div>
  );
}
