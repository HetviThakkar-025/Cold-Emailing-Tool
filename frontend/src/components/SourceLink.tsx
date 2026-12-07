import { ExternalLink } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Tooltip } from "@/components/ui/tooltip";
import type { SourceKind } from "@/lib/api";
import { hostOf } from "@/lib/format";

export function SourceLink({ url, label }: { url: string; label?: string }) {
  return (
    <a href={url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-primary underline-offset-4 hover:underline">
      {label ?? hostOf(url)}
      <ExternalLink className="size-3" aria-hidden />
      <span className="sr-only">(opens in a new tab)</span>
    </a>
  );
}

export function SourceKindBadge({ kind }: { kind: SourceKind | null }) {
  if (!kind) return null;
  const help = kind === "primary" ? "Page on the startup's own domain" : "Third-party page (news, directory)";
  return (
    <Tooltip content={help}>
      <Badge variant={kind === "primary" ? "success" : "outline"} tabIndex={0}>
        {kind}
      </Badge>
    </Tooltip>
  );
}
