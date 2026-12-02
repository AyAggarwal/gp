import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { components } from "@/api/schema";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

type Task = components["schemas"]["TaskView"];

const ORDER = ["needs_design", "failed", "in_review", "running", "ready", "planned", "done"];

// The coding tasks: what is waiting on a person comes first (a design question, a failure), then work in flight.
export function Tasks() {
  const client = useQueryClient();
  const tasks = useQuery({
    queryKey: ["tasks"],
    queryFn: async () => (await api.GET("/api/tasks")).data ?? [],
    refetchInterval: 10_000,
  });
  const ready = useMutation({
    mutationFn: async (id: number) => api.POST("/api/tasks/{task_id}/ready", { params: { path: { task_id: id } } }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["tasks"] }),
  });
  const list = [...(tasks.data ?? [])].sort(
    (a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status) || a.id - b.id,
  );
  if (tasks.isLoading) return <p className="text-muted-foreground">Loading…</p>;
  if (!list.length) return <p className="text-muted-foreground">No tasks yet.</p>;
  return (
    <table className="w-full text-sm">
      <thead className="text-left text-muted-foreground">
        <tr>
          <th className="py-2">#</th>
          <th>Task</th>
          <th>Status</th>
          <th>Blocked by</th>
          <th />
        </tr>
      </thead>
      <tbody>
        {list.map((t: Task) => (
          <tr key={t.id} className="border-t align-top">
            <td className="py-2 pr-3 text-muted-foreground">{t.id}</td>
            <td className="py-2 pr-3">
              <div className="font-medium">{t.title}</div>
              {t.note && <div className="mt-1 whitespace-pre-wrap text-xs text-muted-foreground">{t.note}</div>}
            </td>
            <td className="py-2 pr-3">
              <Badge variant={t.status === "failed" || t.status === "needs_design" ? "destructive" : "outline"}>
                {t.status.replace("_", " ")}
              </Badge>
            </td>
            <td className="py-2 pr-3 text-muted-foreground">{t.blocked_by.map((b) => `#${b}`).join(", ")}</td>
            <td className="py-2 text-right">
              {["planned", "failed", "needs_design"].includes(t.status) && (
                <Button size="sm" variant="secondary" onClick={() => ready.mutate(t.id)}>
                  Make ready
                </Button>
              )}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
