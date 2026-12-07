import { Badge } from "@/components/ui/badge";
import { Tooltip } from "@/components/ui/tooltip";
import type { EmailStatus } from "@/lib/api";
import { EMAIL_STATUS_HELP, EMAIL_STATUS_LABEL, percent } from "@/lib/format";

const VARIANT = { verified: "success", likely: "accent", catch_all: "warning", unknown: "muted" } as const;

export function EmailStatusBadge({ status, confidence }: { status: EmailStatus; confidence?: number }) {
  const help = `${EMAIL_STATUS_HELP[status]}${confidence !== undefined ? ` · confidence ${percent(confidence)}` : ""}`;
  return (
    <Tooltip content={help}>
      <Badge variant={VARIANT[status]} tabIndex={0} aria-label={`Email ${EMAIL_STATUS_LABEL[status]}: ${help}`}>
        {EMAIL_STATUS_LABEL[status]}
      </Badge>
    </Tooltip>
  );
}

export function EmailStatusLegend() {
  return (
    <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
      {(Object.keys(EMAIL_STATUS_HELP) as EmailStatus[]).map((s) => (
        <div key={s} className="flex items-center gap-1.5">
          <dt className="font-medium text-foreground">{EMAIL_STATUS_LABEL[s]}</dt>
          <dd>= {EMAIL_STATUS_HELP[s].toLowerCase()}</dd>
        </div>
      ))}
    </dl>
  );
}
