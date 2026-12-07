import type { ReactNode } from "react";
import { NavLink, Outlet } from "react-router";
import { Columns3, Mail, UserRound, Users } from "lucide-react";

import { cn } from "@/lib/utils";

const NAV = [
  { to: "/", label: "Profile", icon: UserRound, end: true },
  { to: "/people", label: "People", icon: Users, end: false },
  { to: "/emails", label: "Emails", icon: Mail, end: false },
  { to: "/tracker", label: "Tracker", icon: Columns3, end: false },
];

export function Layout() {
  return (
    <div className="flex h-full min-w-0">
      <a
        href="#main"
        className="sr-only focus:not-sr-only focus:absolute focus:left-3 focus:top-3 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2"
      >
        Skip to content
      </a>
      <aside className="flex w-56 shrink-0 flex-col border-r bg-sidebar">
        <div className="px-6 pt-7 pb-8">
          <span className="font-serif text-2xl tracking-tight">Proofr</span>
          <p className="mt-1 text-xs text-muted-foreground">Founder outreach, with receipts</p>
        </div>
        <nav aria-label="Main" className="flex flex-col gap-0.5 px-3">
          {NAV.map(({ to, label, icon: Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              className={({ isActive }) =>
                cn(
                  "flex items-center gap-3 rounded-md px-3 py-2 text-sm transition-colors",
                  isActive ? "bg-accent font-medium text-accent-foreground" : "text-muted-foreground hover:bg-secondary hover:text-foreground",
                )
              }
            >
              <Icon className="size-4" aria-hidden />
              {label}
            </NavLink>
          ))}
        </nav>
        <p className="mt-auto px-6 pb-6 text-xs leading-relaxed text-muted-foreground">
          Real founders are never emailed from this tool. Test sends go only to your own address.
        </p>
      </aside>
      <main id="main" className="min-w-0 flex-1 overflow-x-hidden overflow-y-auto">
        <Outlet />
      </main>
    </div>
  );
}

export function PageHeader({ title, description, actions }: { title: string; description?: string; actions?: ReactNode }) {
  return (
    <header className="flex items-end justify-between gap-6 border-b px-10 pt-9 pb-6">
      <div>
        <h1 className="text-3xl tracking-tight">{title}</h1>
        {description && <p className="mt-1.5 max-w-2xl text-sm text-muted-foreground">{description}</p>}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </header>
  );
}
