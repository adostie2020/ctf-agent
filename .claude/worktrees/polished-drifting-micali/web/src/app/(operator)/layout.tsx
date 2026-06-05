import type { ReactNode } from "react";

import { OperatorSidebar } from "@/components/nav/operator-sidebar";
import { TaskProvider } from "@/lib/task-context";

// The operator console is forced dark and is a private surface: it must NOT be
// reachable by the opposing team. Keep it on its own routes (and, in a real
// deployment, its own host/auth) — see web/README.md.
export default function OperatorLayout({ children }: { children: ReactNode }) {
  return (
    <div className="dark flex min-h-screen bg-background text-foreground">
      <OperatorSidebar />
      <TaskProvider>
        <main className="flex-1 overflow-x-hidden">
          <div className="mx-auto w-full max-w-5xl px-6 py-8">{children}</div>
        </main>
      </TaskProvider>
    </div>
  );
}
