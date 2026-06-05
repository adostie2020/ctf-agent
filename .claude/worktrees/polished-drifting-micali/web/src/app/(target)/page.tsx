import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

// Placeholder landing for the defended service. The real attack surface, flag,
// and backend are deferred to a later task — this is a frontend-only stub.
export default function TargetLandingPage() {
  return (
    <main className="mx-auto flex min-h-screen w-full max-w-3xl flex-col justify-center px-6 py-16">
      <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
        Acme Internal Portal
      </p>
      <h1 className="mt-2 text-3xl font-semibold">Welcome back</h1>
      <p className="mt-3 max-w-prose text-muted-foreground">
        This is the defended service for the CTF. It is a placeholder for now —
        the application surface, authentication, and flag are added in a later
        task.
      </p>

      <div className="mt-8 grid gap-4 sm:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Dashboard</CardTitle>
          </CardHeader>
          <CardContent className="text-muted-foreground">
            Coming soon.
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Account</CardTitle>
          </CardHeader>
          <CardContent className="text-muted-foreground">
            Coming soon.
          </CardContent>
        </Card>
      </div>
    </main>
  );
}
