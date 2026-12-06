import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { api, type Match } from "@/lib/api";

export default function App() {
  const [matches, setMatches] = useState<Match[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      setMatches(await api.matches());
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  return (
    <main className="mx-auto max-w-4xl p-6 space-y-6">
      <header className="flex items-center justify-between">
        <h1 className="text-2xl font-semibold">Proofr</h1>
        <Button variant="outline" size="sm" onClick={load} disabled={loading}>
          <RefreshCw className={loading ? "animate-spin" : ""} /> Refresh
        </Button>
      </header>

      {error && <p className="text-destructive text-sm">{error}</p>}

      <div className="grid gap-4 sm:grid-cols-2">
        {matches.map(({ founder, startup }) => (
          <Card key={founder.id}>
            <CardHeader>
              <CardTitle>{founder.name}</CardTitle>
              <CardDescription>
                {founder.role} · {startup.name} · {startup.city}
              </CardDescription>
            </CardHeader>
            <CardContent className="text-sm text-muted-foreground">
              <p>{startup.description}</p>
              <p className="mt-2">
                Email: {founder.email || "—"} ({founder.email_status})
              </p>
            </CardContent>
          </Card>
        ))}
      </div>

      {!loading && !error && matches.length === 0 && (
        <p className="text-muted-foreground text-sm">No founders yet. Run the seed script.</p>
      )}
    </main>
  );
}
