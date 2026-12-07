import * as React from "react";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

const alertVariants = cva("flex gap-3 rounded-md border px-4 py-3 text-sm [&>svg]:mt-0.5 [&>svg]:size-4 [&>svg]:shrink-0", {
  variants: {
    variant: {
      default: "bg-card",
      info: "border-transparent bg-accent text-accent-foreground",
      warning: "border-transparent bg-warning-soft text-foreground [&>svg]:text-warning",
      destructive: "border-destructive/30 bg-destructive/5 text-destructive",
      success: "border-transparent bg-success-soft text-foreground [&>svg]:text-success",
    },
  },
  defaultVariants: { variant: "default" },
});

function Alert({ className, variant, ...props }: React.ComponentProps<"div"> & VariantProps<typeof alertVariants>) {
  return <div data-slot="alert" role={variant === "destructive" ? "alert" : "status"} className={cn(alertVariants({ variant }), className)} {...props} />;
}

export { Alert };
