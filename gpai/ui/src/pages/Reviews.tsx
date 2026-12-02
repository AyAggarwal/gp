import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";

type Review = components["schemas"]["Review"];
type Decision = components["schemas"]["Decision"];

// The review screen: every draft any function made, waiting for a decision. Accepting, editing or rejecting it is the
// one way a draft becomes final, and the decision is the label.
export function Reviews() {
  const reviews = useQuery({
    queryKey: ["reviews"],
    queryFn: async () => (await api.GET("/api/reviews", { params: { query: { status: "pending" } } })).data ?? [],
  });
  const [openId, setOpenId] = useState<string | null>(null);
  const list = reviews.data ?? [];
  const open = list.find((r) => r.id === openId) ?? list[0];
  if (reviews.isLoading) return <p className="text-muted-foreground">Loading…</p>;
  if (!list.length) return <p className="text-muted-foreground">Nothing is waiting for a decision.</p>;
  return (
    <div className="grid gap-6 lg:grid-cols-[18rem_1fr]">
      <ul className="space-y-1">
        {list.map((r) => (
          <li key={r.id}>
            <button
              type="button"
              onClick={() => setOpenId(r.id ?? null)}
              className={`w-full rounded-md px-3 py-2 text-left text-sm hover:bg-accent ${r.id === open?.id ? "bg-accent" : ""}`}
            >
              <div className="font-medium">{title(r)}</div>
              <div className="text-xs text-muted-foreground">{r.function}</div>
            </button>
          </li>
        ))}
      </ul>
      {open && <ReviewPane key={open.id} review={open} />}
    </div>
  );
}

function title(r: Review): string {
  const p = r.proposed as Record<string, unknown>;
  if (r.function === "code_change") return `Task #${String(p.task_id)}: ${String(p.summary ?? "").slice(0, 60)}`;
  return r.item ? `${r.function} · ${r.item}` : r.function;
}

function ReviewPane({ review }: { review: Review }) {
  const client = useQueryClient();
  const [reason, setReason] = useState("");
  const [draft, setDraft] = useState(JSON.stringify(review.proposed, null, 2));
  const [error, setError] = useState<string | null>(null);
  const started = useState(() => Date.now())[0];
  const decide = useMutation({
    mutationFn: async (decision: Decision) => {
      const { error: failed } = await api.POST("/api/reviews/{review_id}/decide", {
        params: { path: { review_id: review.id ?? "" } },
        body: { ...decision, seconds: (Date.now() - started) / 1000 },
      });
      if (failed) throw new Error(JSON.stringify(failed));
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["reviews"] }),
    onError: (e: Error) => setError(e.message),
  });
  const code = review.function === "code_change";
  const p = review.proposed as Record<string, string>;

  function edit() {
    try {
      decide.mutate({ verdict: "edit", final: JSON.parse(draft) as Record<string, unknown> });
    } catch {
      setError("The edit is not valid JSON.");
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-base">
          {title(review)} <Badge variant="outline">{review.function}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {code ? (
          <>
            <p className="text-sm">{p.summary}</p>
            <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{p.diff_stat}</pre>
            <Diff text={p.diff} />
            <details>
              <summary className="cursor-pointer text-sm text-muted-foreground">Verify output</summary>
              <pre className="overflow-x-auto rounded-md bg-muted p-3 text-xs">{p.verify_tail}</pre>
            </details>
          </>
        ) : (
          <textarea
            className="h-64 w-full rounded-md border bg-background p-3 font-mono text-xs"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
        )}
        <div className="flex flex-wrap items-center gap-2">
          <Button onClick={() => decide.mutate({ verdict: "accept" })} disabled={decide.isPending}>
            {code ? "Approve and land" : "Accept"}
          </Button>
          {!code && (
            <Button variant="secondary" onClick={edit} disabled={decide.isPending}>
              Save edit
            </Button>
          )}
          <Input
            className="max-w-sm"
            placeholder={code ? "What to change (sent back to the coder)" : "Reason to reject"}
            value={reason}
            onChange={(e) => setReason(e.target.value)}
          />
          <Button
            variant="destructive"
            disabled={!reason.trim() || decide.isPending}
            onClick={() => decide.mutate({ verdict: "reject", reason })}
          >
            {code ? "Request changes" : "Reject"}
          </Button>
        </div>
        {error && <p className="text-sm text-destructive">{error}</p>}
      </CardContent>
    </Card>
  );
}

function Diff({ text }: { text: string }) {
  return (
    <pre className="max-h-[32rem] overflow-auto rounded-md border p-3 text-xs leading-5">
      {text.split("\n").map((line, i) => (
        <div
          // biome-ignore lint: lines of a diff have no identity beyond their position
          key={i}
          className={
            line.startsWith("+") && !line.startsWith("+++")
              ? "bg-primary/10"
              : line.startsWith("-") && !line.startsWith("---")
                ? "bg-destructive/10"
                : line.startsWith("@@")
                  ? "text-muted-foreground"
                  : ""
          }
        >
          {line || " "}
        </div>
      ))}
    </pre>
  );
}
