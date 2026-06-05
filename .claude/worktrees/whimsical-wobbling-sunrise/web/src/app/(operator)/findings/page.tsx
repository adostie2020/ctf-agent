import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { FindingsList } from "@/components/operator/findings-list";
import { mockFindings } from "@/lib/mock-data";

export default function FindingsPage() {
  return (
    <div className="space-y-6">
      <header>
        <h1 className="text-xl font-semibold">Findings</h1>
        <p className="text-sm text-muted-foreground">
          Vulnerabilities found and flags captured.
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>All findings</CardTitle>
          <CardDescription>{mockFindings.length} total</CardDescription>
        </CardHeader>
        <CardContent>
          <FindingsList findings={mockFindings} />
        </CardContent>
      </Card>
    </div>
  );
}
