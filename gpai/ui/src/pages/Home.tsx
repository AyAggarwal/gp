import { useState } from "react";
import { Link } from "@tanstack/react-router";
import { Badge } from "@/components/ui/badge";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

// The launcher: search for the app you want. Live apps open; planned ones are the owner's list, shown so the backlog
// is visible.
type App = { title: string; group: string; summary: string; status: "live" | "pilot" | "planned"; to?: string };

const APPS: App[] = [
  { title: "Reviews", group: "Platform", summary: "Drafts waiting for your decision", status: "live", to: "/reviews" },
  { title: "Tasks", group: "Platform", summary: "Coding tasks and their graph", status: "live", to: "/tasks" },
  { title: "Subcontractor sourcing", group: "Estimating", summary: "Find, research and contact subs", status: "planned" },
  { title: "Bidding", group: "Estimating", summary: "Invites, bid intake and leveling", status: "planned" },
  { title: "Contract review", group: "Project management", summary: "Obligations and MSA redlines", status: "planned" },
  { title: "Resume screening", group: "HR", summary: "Requirements checklist with quotes", status: "planned" },
];

export function Home() {
  const [query, setQuery] = useState("");
  const q = query.trim().toLowerCase();
  const shown = APPS.filter((a) => !q || `${a.title} ${a.group} ${a.summary}`.toLowerCase().includes(q));
  const groups = [...new Set(shown.map((a) => a.group))];
  return (
    <div className="space-y-6">
      <Input autoFocus placeholder="Search apps" value={query} onChange={(e) => setQuery(e.target.value)} />
      {groups.map((group) => (
        <section key={group} className="space-y-2">
          <h2 className="text-sm font-medium text-muted-foreground">{group}</h2>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {shown
              .filter((a) => a.group === group)
              .map((a) => {
                const card = (
                  <Card className={a.to ? "hover:border-primary" : "opacity-60"}>
                    <CardHeader>
                      <CardTitle className="flex items-center justify-between text-base">
                        {a.title}
                        <Badge variant={a.status === "live" ? "default" : "outline"}>{a.status}</Badge>
                      </CardTitle>
                      <CardDescription>{a.summary}</CardDescription>
                    </CardHeader>
                  </Card>
                );
                return a.to ? (
                  <Link key={a.title} to={a.to}>
                    {card}
                  </Link>
                ) : (
                  <div key={a.title}>{card}</div>
                );
              })}
          </div>
        </section>
      ))}
    </div>
  );
}
