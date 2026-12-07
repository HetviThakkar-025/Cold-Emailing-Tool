import * as React from "react";

import { cn } from "@/lib/utils";

/**
 * CSS-only tooltip: shows on hover and on keyboard focus of anything inside the trigger.
 * The trigger should be focusable (a button, link or tabIndex=0) so keyboard users get it too.
 * Hidden with display:none (not visibility) so a closed tooltip never widens the page's scroll area.
 */
function Tooltip({
  content,
  children,
  side = "top",
  className,
}: {
  content: React.ReactNode;
  children: React.ReactNode;
  side?: "top" | "bottom";
  className?: string;
}) {
  const id = React.useId();
  if (!content) return <>{children}</>;
  return (
    <span className={cn("group/tip relative inline-flex", className)} aria-describedby={id}>
      {children}
      <span
        id={id}
        role="tooltip"
        className={cn(
          "pointer-events-none absolute left-1/2 z-50 hidden w-max max-w-xs -translate-x-1/2 rounded-md bg-foreground px-2.5 py-1.5 text-xs leading-snug break-words text-background",
          "group-hover/tip:block group-focus-within/tip:block",
          side === "top" ? "bottom-full mb-1.5" : "top-full mt-1.5",
        )}
      >
        {content}
      </span>
    </span>
  );
}

export { Tooltip };
