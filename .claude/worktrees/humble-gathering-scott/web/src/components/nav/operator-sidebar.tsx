"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Activity, Crosshair, Flag, Gauge } from "lucide-react";

import { cn } from "@/lib/utils";

const NAV = [
  { href: "/console", label: "Console", icon: Gauge },
  { href: "/agent", label: "Agent", icon: Crosshair },
  { href: "/activity", label: "Activity", icon: Activity },
  { href: "/findings", label: "Findings", icon: Flag },
] as const;

export function OperatorSidebar() {
  const pathname = usePathname();

  return (
    <aside className="flex w-56 shrink-0 flex-col border-r border-border bg-sidebar text-sidebar-foreground">
      <div className="px-4 py-5">
        <p className="text-sm font-semibold">CTF Operator</p>
        <p className="text-xs text-muted-foreground">Red-team console</p>
      </div>
      <nav className="flex flex-col gap-1 px-2">
        {NAV.map(({ href, label, icon: Icon }) => {
          const active = pathname === href;
          return (
            <Link
              key={href}
              href={href}
              className={cn(
                "flex items-center gap-2 rounded-md px-3 py-2 text-sm transition-colors",
                active
                  ? "bg-sidebar-accent font-medium text-sidebar-accent-foreground"
                  : "text-muted-foreground hover:bg-sidebar-accent/50 hover:text-foreground",
              )}
            >
              <Icon className="size-4" />
              {label}
            </Link>
          );
        })}
      </nav>
    </aside>
  );
}
