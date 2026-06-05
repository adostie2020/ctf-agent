import type { ReactNode } from "react";

// The target surface is the public-facing service the opposing team attacks to
// capture our flag. It is intentionally separate from the operator console
// (own route group / layout) so the two can be deployed and secured apart.
export default function TargetLayout({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-screen bg-background text-foreground">{children}</div>
  );
}
