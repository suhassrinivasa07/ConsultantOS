import { useEffect, useState } from "react";
import { Activity, AlertTriangle, CheckCircle2, RefreshCw } from "lucide-react";
import { api } from "../api";
import type { EvalSummaryFile, Task1Health, Task2Health, Task3Health } from "../types";

export function SystemHealthView() {
  const [t1, setT1] = useState<{ data?: Task1Health; err?: string }>({});
  const [t2, setT2] = useState<{ data?: Task2Health; err?: string }>({});
  const [t3, setT3] = useState<{ data?: Task3Health; err?: string }>({});
  const [evals, setEvals] = useState<EvalSummaryFile | null>(null);

  const refresh = async () => {
    const [r1, r2, r3, ev] = await Promise.allSettled([
      api.task1Health(),
      api.task2Health(),
      api.task3Health(),
      api.loadEvals(),
    ]);
    setT1(r1.status === "fulfilled" ? { data: r1.value } : { err: String(r1.reason) });
    setT2(r2.status === "fulfilled" ? { data: r2.value } : { err: String(r2.reason) });
    setT3(r3.status === "fulfilled" ? { data: r3.value } : { err: String(r3.reason) });
    if (ev.status === "fulfilled") setEvals(ev.value);
  };

  useEffect(() => {
    void refresh();
  }, []);

  const cards = [
    { name: "Task 1: Knowledge Brain (:8001)", ok: Boolean(t1.data), err: t1.err, detail: t1.data ? `Articles: ${t1.data.stats.active_articles} | Chunks: ${t1.data.stats.total_chunks}` : "" },
    { name: "Task 2: Inbox Agent (:8002)", ok: Boolean(t2.data), err: t2.err, detail: t2.data ? `Emails: ${t2.data.stats.total_emails} | Task1 Link: ${t2.data.task1_reachable ? "UP" : "DOWN"}` : "" },
    { name: "Task 3: Meeting to Scope (:8003)", ok: Boolean(t3.data), err: t3.err, detail: t3.data ? `Projects: ${t3.data.stats.total_projects} | Task1 Link: ${t3.data.task1_reachable ? "UP" : "DOWN"}` : "" },
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">System Evals & Health</h1>
          <p className="text-sm text-slate-500">Live service status probes across strict boundaries and measured Claude model evaluations.</p>
        </div>
        <button onClick={() => void refresh()} className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
          <RefreshCw className="h-4 w-4" /> Probe All Services
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {cards.map((c) => (
          <div key={c.name} className={`rounded-lg border p-4 ${c.ok ? "border-emerald-200 bg-white" : "border-red-200 bg-red-50/50"}`}>
            <div className="flex items-center justify-between">
              <span className="text-sm font-semibold text-slate-900">{c.name}</span>
              {c.ok ? <CheckCircle2 className="h-4 w-4 text-emerald-600" /> : <AlertTriangle className="h-4 w-4 text-red-600" />}
            </div>
            <div className="mt-2 text-xs text-slate-600">
              {c.ok ? c.detail : <span className="text-red-700">{c.err}</span>}
            </div>
          </div>
        ))}
      </div>

      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <Activity className="h-4 w-4" /> Measured Model Evaluation Results
        </div>
        {!evals ? (
          <p className="mt-2 text-sm text-slate-500">No evaluation results file found yet (`/evals-results.json`). Run Phase 6 evaluation suite to populate real metrics.</p>
        ) : (
          <div className="mt-3 overflow-x-auto">
            <div className="mb-2 text-xs text-slate-500">Generated at: {evals.generated_at}</div>
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-slate-500">
                  <th className="py-2">Task</th>
                  <th>Model</th>
                  <th>Cases</th>
                  <th>Primary Metric</th>
                  <th>Secondary</th>
                  <th>Avg Latency</th>
                  <th>Total Cost</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {evals.rows.map((r, i) => (
                  <tr key={i}>
                    <td className="py-2 font-medium">{r.task}</td>
                    <td className="font-mono">{r.model}</td>
                    <td>{r.cases}</td>
                    <td className="font-semibold">{r.primary_metric_name}: {r.primary_metric_value}</td>
                    <td>{r.secondary_metric}</td>
                    <td>{r.avg_latency_ms} ms</td>
                    <td>${r.total_cost_usd.toFixed(4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
