import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import { ArrowDown, ArrowUp, ArrowUpDown, Loader2, Mail, Search, UserRound, X } from "lucide-react";

import { Avatar } from "@/components/Avatar";
import { EmailStatusBadge, EmailStatusLegend } from "@/components/EmailStatusBadge";
import { PageHeader } from "@/components/Layout";
import { EmptyState, ErrorState, SkeletonRows } from "@/components/States";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Select } from "@/components/ui/select";
import { Tooltip } from "@/components/ui/tooltip";
import { isApiError, type EmailStatus, type Match, type MatchFilters, type Reason } from "@/lib/api";
import { EMAIL_STATUS_LABEL, reasonChip } from "@/lib/format";
import { useGenerateEmails, useMatches } from "@/lib/queries";
import { cn } from "@/lib/utils";
import { FounderDrawer } from "@/pages/FounderDrawer";

type SortKey = "rank" | "person" | "role" | "startup" | "city" | "sector" | "email";
const EMAIL_ORDER: Record<EmailStatus, number> = { verified: 0, likely: 1, catch_all: 2, unknown: 3 };

const sortValue: Record<SortKey, (m: Match) => string | number> = {
  rank: (m) => m.rank,
  person: (m) => m.founder.name.toLowerCase(),
  role: (m) => (m.founder.role ?? "~").toLowerCase(),
  startup: (m) => m.startup.name.toLowerCase(),
  city: (m) => (m.founder.city ?? m.startup.city ?? "~").toLowerCase(),
  sector: (m) => (m.startup.sector ?? "~").toLowerCase(),
  email: (m) => EMAIL_ORDER[m.founder.email_status] * 10 - m.founder.email_confidence,
};

function useDebounced<T>(value: T, ms = 250): T {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function PeoplePage() {
  const navigate = useNavigate();
  const params = useParams();
  const openId = params.id ? Number(params.id) : null;

  const [search, setSearch] = useState("");
  const [sector, setSector] = useState("");
  const [city, setCity] = useState("");
  const [status, setStatus] = useState<EmailStatus | "">("");
  const q = useDebounced(search);
  const filters: MatchFilters = { q: q || undefined, sector: sector || undefined, city: city || undefined, status: status || undefined };

  const all = useMatches(); // unfiltered: filter options and the drawer's reasons
  const shown = useMatches(filters);
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: "rank", dir: 1 });
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const generate = useGenerateEmails();

  const sectors = useMemo(() => [...new Set((all.data ?? []).map((m) => m.startup.sector).filter(Boolean))].sort() as string[], [all.data]);
  const cities = useMemo(
    () => [...new Set((all.data ?? []).flatMap((m) => [m.startup.city, m.founder.city]).filter(Boolean))].sort() as string[],
    [all.data],
  );
  const rows = useMemo(() => {
    const list = [...(shown.data ?? [])];
    const get = sortValue[sort.key];
    list.sort((a, b) => (get(a) < get(b) ? -1 : get(a) > get(b) ? 1 : a.rank - b.rank) * sort.dir);
    return list;
  }, [shown.data, sort]);

  const header = (
    <PageHeader
      title="People"
      description="Founders ranked by how strongly your background connects to them. Every connection links to its evidence."
    />
  );

  if (all.isError && isApiError(all.error, 409)) {
    return (
      <>
        {header}
        <EmptyState icon={<UserRound />} title="Add your profile first" action={<Button asChild><Link to="/">Go to Profile</Link></Button>}>
          People are ranked against your background. Upload a CV or enter your details to see who to contact.
        </EmptyState>
      </>
    );
  }
  if (shown.isError && !shown.data) {
    return (
      <>
        {header}
        <ErrorState error={shown.error} onRetry={() => shown.refetch()} title="Couldn't load people" />
      </>
    );
  }

  const toggle = (id: number) =>
    setSelected((s) => {
      const next = new Set(s);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const allVisibleSelected = rows.length > 0 && rows.every((m) => selected.has(m.founder.id));
  const hasFilters = Boolean(search || sector || city || status);

  return (
    <>
      {header}
      <div className="space-y-4 px-6 py-6 pb-28 2xl:px-10">
        <div className="flex flex-wrap items-center gap-3">
          <div className="relative w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input
              type="search"
              aria-label="Search by name or startup"
              placeholder="Search name or startup"
              className="pl-9"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
          <Select aria-label="Sector" value={sector} onChange={(e) => setSector(e.target.value)} className="w-44">
            <option value="">All sectors</option>
            {sectors.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
          <Select aria-label="City" value={city} onChange={(e) => setCity(e.target.value)} className="w-40">
            <option value="">All cities</option>
            {cities.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </Select>
          <Select aria-label="Email status" value={status} onChange={(e) => setStatus(e.target.value as EmailStatus | "")} className="w-40">
            <option value="">Any email</option>
            {(Object.keys(EMAIL_STATUS_LABEL) as EmailStatus[]).map((s) => (
              <option key={s} value={s}>
                {EMAIL_STATUS_LABEL[s]}
              </option>
            ))}
          </Select>
          {hasFilters && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearch("");
                setSector("");
                setCity("");
                setStatus("");
              }}
            >
              <X /> Clear filters
            </Button>
          )}
          <span className="ml-auto text-sm text-muted-foreground" aria-live="polite">
            {shown.data ? `${rows.length} ${rows.length === 1 ? "person" : "people"}` : ""}
          </span>
        </div>
        <EmailStatusLegend />

        {shown.isPending ? (
          <SkeletonRows rows={10} className="h-14" />
        ) : rows.length === 0 ? (
          <EmptyState icon={<Search />} title="No one matches these filters" action={<Button variant="outline" onClick={() => { setSearch(""); setSector(""); setCity(""); setStatus(""); }}>Clear filters</Button>}>
            Try a different sector or city, or clear the search.
          </EmptyState>
        ) : (
          <div className={cn("overflow-x-auto rounded-lg border bg-card", shown.isFetching && "opacity-70")}>
            <table className="w-full text-sm">
              <thead className="border-b bg-secondary/60 text-left text-xs uppercase tracking-wider text-muted-foreground">
                <tr>
                  <th className="w-10 px-3 py-3">
                    <Checkbox
                      aria-label="Select all shown"
                      checked={allVisibleSelected}
                      onChange={() =>
                        setSelected((s) => {
                          const next = new Set(s);
                          for (const m of rows) {
                            if (allVisibleSelected) next.delete(m.founder.id);
                            else next.add(m.founder.id);
                          }
                          return next;
                        })
                      }
                    />
                  </th>
                  {(
                    [
                      ["rank", "Rank", "w-12"],
                      ["person", "Person", ""],
                      ["role", "Role", "min-w-52"],
                      ["startup", "Startup", ""],
                      ["city", "City", ""],
                      ["sector", "Sector", ""],
                    ] as const
                  ).map(([key, label, w]) => (
                    <SortHeader key={key} label={label} k={key} sort={sort} onSort={setSort} className={w} />
                  ))}
                  <th className="px-2 py-3 font-medium">Connection</th>
                  <SortHeader label="Email" k="email" sort={sort} onSort={setSort} />
                </tr>
              </thead>
              <tbody>
                {rows.map((m) => (
                  <tr
                    key={m.founder.id}
                    tabIndex={0}
                    aria-label={`${m.founder.name}, ${m.startup.name}. Open details`}
                    onClick={() => navigate(`/people/${m.founder.id}`)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && e.target === e.currentTarget) navigate(`/people/${m.founder.id}`);
                    }}
                    className={cn(
                      "cursor-pointer border-b last:border-0 hover:bg-secondary/50 focus-visible:bg-secondary/50",
                      selected.has(m.founder.id) && "bg-accent/50",
                    )}
                  >
                    <td className="px-3 py-4" onClick={(e) => e.stopPropagation()}>
                      <Checkbox aria-label={`Select ${m.founder.name}`} checked={selected.has(m.founder.id)} onChange={() => toggle(m.founder.id)} />
                    </td>
                    <td className="px-2 py-4 tabular-nums text-muted-foreground">
                      <Tooltip content={`Score ${m.score} of 100`}>
                        <span>{m.rank}</span>
                      </Tooltip>
                    </td>
                    <td className="px-2 py-4">
                      <span className="flex items-center gap-2.5">
                        <Avatar name={m.founder.name} className="shrink-0" />
                        <span className="font-medium">{m.founder.name}</span>
                      </span>
                    </td>
                    <td className="px-2 py-4 whitespace-nowrap text-muted-foreground">{m.founder.role ?? "—"}</td>
                    <td className="px-2 py-4">{m.startup.name}</td>
                    <td className="px-2 py-4 text-muted-foreground">{m.founder.city ?? m.startup.city ?? "—"}</td>
                    <td className="px-2 py-4 text-muted-foreground">{m.startup.sector ?? "—"}</td>
                    <td className="max-w-48 px-2 py-4">
                      {m.reasons.length > 0 ? (
                        <span className="flex min-w-0 flex-col items-start gap-1">
                          <ReasonChip reason={m.reasons[0]} />
                          {m.reasons[1] && <ReasonChip reason={m.reasons[1]} secondary />}
                        </span>
                      ) : (
                        <span className="text-xs text-muted-foreground">No direct link</span>
                      )}
                    </td>
                    <td className="px-2 py-4">
                      <EmailStatusBadge status={m.founder.email_status} confidence={m.founder.email_confidence} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {selected.size > 0 && (
        <div className="fixed inset-x-0 bottom-0 z-30 border-t bg-card/95 pl-56" role="region" aria-label="Bulk actions">
          <div className="flex items-center gap-4 px-10 py-3">
            <span className="text-sm font-medium" aria-live="polite">
              {selected.size} selected
            </span>
            <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>
              Clear
            </Button>
            {generate.isError && <span className="text-sm text-destructive">{(generate.error as Error).message}</span>}
            <Button
              className="ml-auto"
              disabled={generate.isPending}
              onClick={() =>
                generate.mutate([...selected], {
                  onSuccess: (drafts) => navigate(`/emails?ids=${drafts.map((d) => d.outreach_id).join(",")}`),
                })
              }
            >
              {generate.isPending ? <Loader2 className="animate-spin" /> : <Mail />} Generate emails
            </Button>
          </div>
        </div>
      )}

      {openId !== null && (
        <FounderDrawer founderId={openId} match={all.data?.find((m) => m.founder.id === openId)} onClose={() => navigate("/people")} />
      )}
    </>
  );
}

function ReasonChip({ reason, secondary = false }: { reason: Reason; secondary?: boolean }) {
  const text = reasonChip(reason);
  return (
    <Tooltip className="max-w-full" content={reason.profile_snippet ? `You: “${reason.profile_snippet}”` : undefined}>
      <Badge
        variant={secondary ? "outline" : "accent"}
        className={cn("block max-w-full truncate", secondary && "px-1.5 py-0 text-[11px] font-normal text-muted-foreground")}
        aria-label={secondary ? `Also: ${text}` : text}
      >
        {text}
      </Badge>
    </Tooltip>
  );
}

function SortHeader({
  label,
  k,
  sort,
  onSort,
  className,
}: {
  label: string;
  k: SortKey;
  sort: { key: SortKey; dir: 1 | -1 };
  onSort: (s: { key: SortKey; dir: 1 | -1 }) => void;
  className?: string;
}) {
  const active = sort.key === k;
  const Icon = !active ? ArrowUpDown : sort.dir === 1 ? ArrowUp : ArrowDown;
  return (
    <th className={cn("px-2 py-3 font-medium", className)} aria-sort={active ? (sort.dir === 1 ? "ascending" : "descending") : "none"}>
      <button
        type="button"
        className="inline-flex items-center gap-1 rounded-sm uppercase tracking-wider hover:text-foreground"
        onClick={() => onSort({ key: k, dir: active ? (sort.dir === 1 ? -1 : 1) : 1 })}
      >
        {label}
        <Icon className={cn("size-3", !active && "opacity-40")} aria-hidden />
      </button>
    </th>
  );
}
