import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Database, Lock, Play, Send, Upload } from "lucide-react";
import { api } from "../api";
import { MODELS, type ProjectDetailResponse, type ProjectSummary } from "../types";

export function MeetingScopeView() {
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedPid, setSelectedPid] = useState<string | null>(null);
  const [detail, setDetail] = useState<ProjectDetailResponse | null>(null);
  const [activeTab, setActiveTab] = useState<"feasibility" | "sow" | "proposal" | "diff">("feasibility");
  const [model, setModel] = useState<string>(MODELS[0]);
  const [approver, setApprover] = useState("Suhas S");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [showUpload, setShowUpload] = useState(false);
  const [upTitle, setUpTitle] = useState("");
  const [upType, setUpType] = useState<"discovery" | "followup">("discovery");
  const [upText, setUpText] = useState("");

  const loadProjects = async () => {
    try {
      setError(null);
      const res = await api.listProjects();
      setProjects(res.items);
      if (!selectedPid && res.items[0]) {
        setSelectedPid(res.items[0].project_id);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const loadDetail = async (pid: string) => {
    try {
      setError(null);
      const d = await api.getProjectDetail(pid);
      setDetail(d);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  useEffect(() => {
    void loadProjects();
  }, []);

  useEffect(() => {
    if (selectedPid) void loadDetail(selectedPid);
  }, [selectedPid]);

  const handleSeed = async () => {
    try {
      setBusy(true);
      await api.seedProjects();
      await loadProjects();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleProcess = async (transcriptId: string) => {
    if (!selectedPid) return;
    try {
      setBusy(true);
      setError(null);
      await api.processTranscript(selectedPid, transcriptId, model);
      await Promise.all([loadProjects(), loadDetail(selectedPid)]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleApprove = async (sowId: string) => {
    if (!selectedPid) return;
    try {
      setBusy(true);
      setError(null);
      await api.approveSow(selectedPid, sowId, approver, "Approved in Operations UI");
      await Promise.all([loadProjects(), loadDetail(selectedPid)]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleSend = async (sowId: string) => {
    if (!selectedPid) return;
    try {
      setBusy(true);
      setError(null);
      await api.sendSow(selectedPid, sowId);
      await loadDetail(selectedPid);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedPid || !upTitle.trim() || !upText.trim()) return;
    try {
      setBusy(true);
      await api.uploadTranscript(selectedPid, upTitle.trim(), upType, upText.trim());
      setShowUpload(false);
      setUpTitle("");
      setUpText("");
      await loadDetail(selectedPid);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const latestSow = detail?.sows[0] ?? null;
  const latestDiff = detail?.change_diffs[0] ?? null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100">Task 3 — Meeting to Scope</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">4-agent transcript pipeline, Task 1 feasibility checks, baseline approval gate, and follow-up diffing.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={model} onChange={(e) => setModel(e.target.value)} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100">
            {MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <button disabled={busy} onClick={() => void handleSeed()} className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-slate-100 dark:text-slate-950 dark:hover:bg-white">
            <Database className="h-3.5 w-3.5" /> Seed 4 Sample Transcripts
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Project List */}
        <div className="rounded-lg border border-slate-200 bg-white lg:col-span-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="border-b border-slate-200 p-3 text-xs font-semibold uppercase text-slate-600 dark:border-slate-800 dark:text-slate-400">Projects ({projects.length})</div>
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {projects.length === 0 ? (
              <div className="p-4 text-xs text-slate-500 dark:text-slate-400">No projects yet. Click "Seed 4 Sample Transcripts" to start.</div>
            ) : projects.map((p) => (
              <button key={p.project_id} onClick={() => setSelectedPid(p.project_id)} className={`w-full p-3 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800/60 ${selectedPid === p.project_id ? "bg-slate-100 dark:bg-slate-800" : ""}`}>
                <div className="flex items-center justify-between font-semibold text-slate-900 dark:text-slate-100">
                  <span>{p.name}</span>
                  {p.approved_baseline_sow_id && <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300">Baseline Locked</span>}
                </div>
                <div className="mt-0.5 text-slate-500 dark:text-slate-400">{p.client_name} | {p.transcript_count} transcripts | {p.sow_count} SOWs</div>
              </button>
            ))}
          </div>
        </div>

        {/* Project Workspace */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 lg:col-span-8 dark:border-slate-800 dark:bg-slate-900">
          {!detail ? (
            <div className="text-sm text-slate-500 dark:text-slate-400">Select a project to inspect transcripts and run the 4-agent pipeline.</div>
          ) : (
            <>
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 pb-3 dark:border-slate-800">
                <div>
                  <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">{detail.project.name}</h2>
                  <p className="text-xs text-slate-500 dark:text-slate-400">{detail.project.description}</p>
                </div>
                <button onClick={() => setShowUpload(!showUpload)} className="inline-flex items-center gap-1 rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800">
                  <Upload className="h-3.5 w-3.5" /> Upload Transcript
                </button>
              </div>

              {showUpload && (
                <form onSubmit={(e) => void handleUpload(e)} className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950">
                  <div className="flex gap-2">
                    <input value={upTitle} onChange={(e) => setUpTitle(e.target.value)} placeholder="Meeting title" className="flex-1 rounded border border-slate-300 bg-white px-2 py-1 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100" />
                    <select value={upType} onChange={(e) => setUpType(e.target.value as "discovery" | "followup")} className="rounded border border-slate-300 bg-white px-2 py-1 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100">
                      <option value="discovery">Discovery</option>
                      <option value="followup">Follow-Up</option>
                    </select>
                  </div>
                  <textarea value={upText} onChange={(e) => setUpText(e.target.value)} rows={4} placeholder="[00:00:10] Client: Paste transcript..." className="w-full rounded border border-slate-300 bg-white p-2 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100" />
                  <button type="submit" className="rounded bg-slate-900 px-3 py-1 font-medium text-white dark:bg-slate-100 dark:text-slate-950">Save Transcript</button>
                </form>
              )}

              {/* Transcripts */}
              <div className="space-y-2">
                <div className="text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Transcripts</div>
                {detail.transcripts.map((t) => (
                  <div key={t.transcript_id} className="flex flex-wrap items-center justify-between gap-2 rounded border border-slate-200 p-2.5 text-xs dark:border-slate-800 dark:bg-slate-950/60">
                    <div>
                      <span className="font-medium text-slate-900 dark:text-slate-100">{t.title}</span>
                      <span className={`ml-2 rounded px-1.5 py-0.5 text-[10px] font-medium ${t.meeting_type === "followup" ? "bg-indigo-100 text-indigo-800 dark:bg-indigo-950 dark:text-indigo-300" : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"}`}>
                        {t.meeting_type.toUpperCase()}
                      </span>
                    </div>
                    <button disabled={busy} onClick={() => void handleProcess(t.transcript_id)} className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 font-medium text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-slate-100 dark:text-slate-950 dark:hover:bg-white">
                      <Play className="h-3 w-3" /> {busy ? "Running Agents..." : "Run 4-Agent Pipeline"}
                    </button>
                  </div>
                ))}
              </div>

              {latestSow && (
                <div className="space-y-3 border-t border-slate-200 pt-3 dark:border-slate-800">
                  {/* Human Approval Gate Banner */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-slate-200 bg-slate-50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950">
                    <div className="flex items-center gap-2 text-slate-800 dark:text-slate-200">
                      {latestSow.status === "draft" ? <Lock className="h-4 w-4 text-amber-500" /> : <CheckCircle2 className="h-4 w-4 text-emerald-500" />}
                      <span>
                        <strong>SOW v{latestSow.version_number}</strong> | Status: <span className="font-semibold uppercase">{latestSow.status}</span> | Total Likely: <strong>{latestSow.sow.total_hours_likely}h</strong> ({latestSow.sow.total_hours_low}–{latestSow.sow.total_hours_high}h)
                      </span>
                    </div>
                    <div className="flex items-center gap-2">
                      {latestSow.status === "draft" && (
                        <>
                          <input value={approver} onChange={(e) => setApprover(e.target.value)} className="w-28 rounded border border-slate-300 bg-white px-2 py-1 text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100" />
                          <button disabled={busy} onClick={() => void handleApprove(latestSow.sow_id)} className="rounded bg-emerald-700 px-2.5 py-1 font-medium text-white hover:bg-emerald-600">Approve Baseline</button>
                        </>
                      )}
                      <button disabled={busy} onClick={() => void handleSend(latestSow.sow_id)} className="inline-flex items-center gap-1 rounded bg-slate-900 px-2.5 py-1 font-medium text-white disabled:opacity-50 dark:bg-slate-100 dark:text-slate-950 dark:hover:bg-white">
                        <Send className="h-3 w-3" /> Mark Client-Ready Sent
                      </button>
                    </div>
                  </div>

                  {/* Tabs */}
                  <div className="flex gap-2 border-b border-slate-200 text-xs font-medium dark:border-slate-800">
                    {(["feasibility", "sow", "proposal", "diff"] as const).map((tab) => (
                      <button key={tab} onClick={() => setActiveTab(tab)} className={`border-b-2 px-3 py-2 capitalize ${activeTab === tab ? "border-slate-900 text-slate-900 dark:border-slate-100 dark:text-slate-100" : "border-transparent text-slate-500 dark:text-slate-400"}`}>
                        {tab === "diff" ? `Follow-Up Diff (${detail.change_diffs.length})` : tab}
                      </button>
                    ))}
                  </div>

                  {activeTab === "feasibility" && (
                    <div className="space-y-2 text-xs">
                      {latestSow.feasibility.map((f) => (
                        <div key={f.req_key} className="rounded border border-slate-200 p-2.5 dark:border-slate-800 dark:bg-slate-950">
                          <div className="flex items-center justify-between font-medium text-slate-900 dark:text-slate-100">
                            <span>{f.title}</span>
                            <span className={`rounded px-2 py-0.5 text-[10px] font-semibold ${f.classification === "BUILT_IN_SETTING" ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300" : f.classification === "CUSTOM_DEV_REQUIRED" ? "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300" : "bg-slate-100 text-slate-800 dark:bg-slate-800 dark:text-slate-200"}`}>
                              {f.classification}
                            </span>
                          </div>
                          <p className="mt-1 text-slate-600 dark:text-slate-400">{f.rationale}</p>
                        </div>
                      ))}
                    </div>
                  )}

                  {activeTab === "sow" && (
                    <div className="space-y-3 text-xs">
                      <table className="w-full border-collapse text-left">
                        <thead>
                          <tr className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                            <th className="py-1.5">Task</th>
                            <th>Type</th>
                            <th>Low</th>
                            <th>Likely</th>
                            <th>High</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 text-slate-800 dark:divide-slate-800 dark:text-slate-200">
                          {latestSow.sow.estimates.map((e) => (
                            <tr key={e.req_key}>
                              <td className="py-1.5 font-medium">{e.title}</td>
                              <td className="text-slate-500 dark:text-slate-400">{e.classification}</td>
                              <td>{e.hours_low}h</td>
                              <td className="font-semibold">{e.hours_likely}h</td>
                              <td>{e.hours_high}h</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <div className="text-slate-700 dark:text-slate-300"><strong>Exclusions:</strong> {latestSow.sow.explicit_exclusions.join("; ")}</div>
                    </div>
                  )}

                  {activeTab === "proposal" && (
                    <pre className="max-h-80 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3 text-xs text-slate-800 dark:bg-slate-950 dark:text-slate-200">{latestSow.proposal.client_ready_markdown}</pre>
                  )}

                  {activeTab === "diff" && (
                    !latestDiff ? (
                      <div className="text-xs text-slate-500 dark:text-slate-400">No follow-up diff generated yet. Approve a discovery baseline first, then process a follow-up transcript.</div>
                    ) : (
                      <div className="space-y-2 text-xs">
                        <div className="rounded bg-slate-100 p-2.5 text-slate-800 dark:bg-slate-950 dark:text-slate-200">
                          <strong>Net Hours Delta:</strong> {latestDiff.hours_delta_likely >= 0 ? "+" : ""}{latestDiff.hours_delta_likely}h (Baseline {latestDiff.baseline_hours_likely}h → Revised {latestDiff.revised_hours_likely}h) | Added: {latestDiff.added_count}, Modified: {latestDiff.modified_count}, Removed: {latestDiff.removed_count}, Out-of-Scope: {latestDiff.out_of_scope_count}
                        </div>
                        {latestDiff.items.map((item, idx) => (
                          <div key={idx} className="rounded border border-slate-200 p-2.5 dark:border-slate-800 dark:bg-slate-950">
                            <div className="flex items-center justify-between font-medium text-slate-900 dark:text-slate-100">
                              <span>{item.title}</span>
                              <span className={`rounded px-2 py-0.5 text-[10px] font-semibold ${item.change_type === "OUT_OF_SCOPE" ? "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300" : item.change_type === "REMOVED" ? "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300" : item.change_type === "ADDED" ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950 dark:text-emerald-300" : "bg-amber-100 text-amber-800 dark:bg-amber-950 dark:text-amber-300"}`}>
                                {item.change_type} ({item.hours_delta_likely >= 0 ? "+" : ""}{item.hours_delta_likely}h)
                              </span>
                            </div>
                            <p className="mt-1 text-slate-600 dark:text-slate-400">{item.impact_summary} — {item.recommended_action}</p>
                          </div>
                        ))}
                      </div>
                    )
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
