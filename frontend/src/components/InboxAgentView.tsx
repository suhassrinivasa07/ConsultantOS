import { useEffect, useState } from "react";
import { AlertTriangle, Check, Database, Edit3, RefreshCw, RotateCcw, ShieldAlert } from "lucide-react";
import { api } from "../api";
import { MODELS, type CategoryAutonomyState, type StoredDraft, type StoredEmail, type StoredReview } from "../types";

export function InboxAgentView() {
  const [emails, setEmails] = useState<StoredEmail[]>([]);
  const [autonomy, setAutonomy] = useState<CategoryAutonomyState[]>([]);
  const [threshold, setThreshold] = useState(20);
  const [statusFilter, setStatusFilter] = useState("all");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<{
    email: StoredEmail;
    drafts: StoredDraft[];
    reviews: StoredReview[];
    autonomy_state: CategoryAutonomyState | null;
  } | null>(null);

  const [model, setModel] = useState<string>(MODELS[0]);
  const [draftText, setDraftText] = useState("");
  const [feedbackNote, setFeedbackNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadList = async () => {
    try {
      setError(null);
      const [em, aut] = await Promise.all([api.listEmails({ status: statusFilter }), api.listAutonomy()]);
      setEmails(em.items);
      setAutonomy(aut.categories);
      setThreshold(aut.threshold);
      if (!selectedId && em.items[0]) {
        setSelectedId(em.items[0].emailId);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const loadDetail = async (id: string) => {
    try {
      setError(null);
      const d = await api.getEmailDetail(id);
      setDetail(d);
      setDraftText(d.drafts[0]?.draftText ?? "");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  useEffect(() => {
    void loadList();
  }, [statusFilter]);

  useEffect(() => {
    if (selectedId) void loadDetail(selectedId);
  }, [selectedId]);

  const handleSeed = async () => {
    try {
      setBusy(true);
      await api.seedEmails();
      await loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleProcess = async () => {
    if (!selectedId) return;
    try {
      setBusy(true);
      setError(null);
      await api.processEmail(selectedId, model);
      await Promise.all([loadList(), loadDetail(selectedId)]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleReview = async (action: "approve_send" | "edit_send" | "reject_rewrite" | "escalate" | "flag_sent") => {
    if (!selectedId) return;
    try {
      setBusy(true);
      setError(null);
      await api.reviewEmail(selectedId, {
        action,
        reviewer_name: "Agency Reviewer",
        final_text: action === "edit_send" ? draftText : undefined,
        feedback_note: feedbackNote || undefined,
        model,
      });
      setFeedbackNote("");
      await Promise.all([loadList(), loadDetail(selectedId)]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const handleRevoke = async (category: string) => {
    try {
      await api.revokeAutonomy(category, "Manually revoked from operations console");
      await loadList();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const activeDraft = detail?.drafts[0] ?? null;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold text-slate-900 dark:text-slate-100">Task 2 — Inbox Agent</h1>
          <p className="text-sm text-slate-500 dark:text-slate-400">Email triage, Task 1 HTTP grounding, exact edit diffs, and 20-approval autonomy control.</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <select value={model} onChange={(e) => setModel(e.target.value)} className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100">
            {MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <button disabled={busy} onClick={() => void handleSeed()} className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-slate-100 dark:text-slate-950 dark:hover:bg-white">
            <Database className="h-3.5 w-3.5" /> Seed 56 Emails
          </button>
          <button onClick={() => void loadList()} className="inline-flex items-center gap-1 rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800">
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Autonomy Tracker Bar */}
      <div className="rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
        <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">Category Autonomy Tracker ({threshold} Consecutive Unedited Approvals)</div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {autonomy.map((cat) => (
            <div key={cat.category} className={`rounded border p-2.5 text-xs ${cat.isHighRisk ? "border-red-200 bg-red-50/40 dark:border-red-900/60 dark:bg-red-950/30" : cat.autonomyUnlocked ? "border-emerald-300 bg-emerald-50/50 dark:border-emerald-800 dark:bg-emerald-950/30" : "border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950"}`}>
              <div className="flex items-center justify-between gap-1 font-medium text-slate-900 dark:text-slate-100">
                <span className="truncate">{cat.category}</span>
                {cat.isHighRisk ? (
                  <span className="inline-flex items-center gap-0.5 rounded bg-red-100 px-1.5 py-0.5 text-[10px] text-red-800 dark:bg-red-950 dark:text-red-300"><ShieldAlert className="h-3 w-3" /> BLOCKED</span>
                ) : cat.autonomyUnlocked ? (
                  <button onClick={() => void handleRevoke(cat.category)} className="rounded bg-emerald-700 px-1.5 py-0.5 text-[10px] text-white hover:bg-red-700">AUTO (Revoke)</button>
                ) : (
                  <span className="font-mono text-slate-600 dark:text-slate-400">{cat.consecutiveUneditedApprovals}/{threshold}</span>
                )}
              </div>
              <div className="mt-1 h-1.5 w-full overflow-hidden rounded bg-slate-200 dark:bg-slate-800">
                <div className={`h-full ${cat.isHighRisk ? "bg-red-400 dark:bg-red-500" : cat.autonomyUnlocked ? "bg-emerald-600 dark:bg-emerald-500" : "bg-slate-700 dark:bg-slate-400"}`} style={{ width: `${Math.min(100, (cat.consecutiveUneditedApprovals / threshold) * 100)}%` }} />
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Split Workspace */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Email Queue */}
        <div className="rounded-lg border border-slate-200 bg-white lg:col-span-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between border-b border-slate-200 p-3 dark:border-slate-800">
            <span className="text-xs font-semibold uppercase text-slate-600 dark:text-slate-400">Queue ({emails.length})</span>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} className="rounded border border-slate-300 bg-white px-2 py-1 text-xs text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200">
              <option value="all">All Statuses</option>
              <option value="new">New</option>
              <option value="drafted">Drafted</option>
              <option value="approved_sent">Approved Sent</option>
              <option value="edited_sent">Edited Sent</option>
              <option value="auto_sent">Auto Sent</option>
              <option value="escalated">Escalated</option>
            </select>
          </div>
          <div className="max-h-[540px] divide-y divide-slate-100 overflow-y-auto dark:divide-slate-800">
            {emails.length === 0 ? (
              <div className="p-4 text-xs text-slate-500 dark:text-slate-400">Queue is empty. Click "Seed 56 Emails" to load the dataset.</div>
            ) : emails.map((em) => (
              <button key={em.emailId} onClick={() => setSelectedId(em.emailId)} className={`w-full p-3 text-left text-xs hover:bg-slate-50 dark:hover:bg-slate-800/60 ${selectedId === em.emailId ? "bg-slate-100 dark:bg-slate-800" : ""}`}>
                <div className="flex items-center justify-between gap-2">
                  <span className="truncate font-semibold text-slate-900 dark:text-slate-100">{em.subject}</span>
                  <span className="shrink-0 rounded bg-slate-200 px-1.5 py-0.5 text-[10px] font-medium text-slate-700 dark:bg-slate-700 dark:text-slate-200">{em.status}</span>
                </div>
                <div className="mt-1 flex items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                  <span className="truncate">{em.senderName}</span>
                  {em.category && <span className="rounded bg-slate-100 px-1.5 py-0.5 dark:bg-slate-950 dark:text-slate-300">{em.category}</span>}
                  {em.riskLevel && (
                    <span className={`rounded px-1.5 py-0.5 font-medium ${em.riskLevel === "high" || em.riskLevel === "critical" ? "bg-red-100 text-red-800 dark:bg-red-950 dark:text-red-300" : "bg-slate-100 text-slate-700 dark:bg-slate-950 dark:text-slate-300"}`}>
                      {em.riskLevel}
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>
        </div>

        {/* Review Workspace */}
        <div className="space-y-4 rounded-lg border border-slate-200 bg-white p-4 lg:col-span-8 dark:border-slate-800 dark:bg-slate-900">
          {!detail ? (
            <div className="text-sm text-slate-500 dark:text-slate-400">Select an email from the queue to triage, draft, or review.</div>
          ) : (
            <>
              <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 pb-3 dark:border-slate-800">
                <div>
                  <h2 className="text-base font-semibold text-slate-900 dark:text-slate-100">{detail.email.subject}</h2>
                  <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                    From: {detail.email.senderName} &lt;{detail.email.senderEmail}&gt; | Split: {detail.email.datasetSplit}
                  </div>
                </div>
                <button disabled={busy} onClick={() => void handleProcess()} className="rounded-md bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50 dark:bg-slate-100 dark:text-slate-950 dark:hover:bg-white">
                  {busy ? "Running..." : activeDraft ? "Re-Generate Draft" : "Classify & Draft via Task 1"}
                </button>
              </div>

              <div className="rounded bg-slate-50 p-3 text-sm text-slate-800 dark:bg-slate-950 dark:text-slate-200">{detail.email.body}</div>

              {activeDraft && (
                <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                  <div>
                    <div className="mb-1 text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Retrieved Knowledge ({activeDraft.citations.length} Citations)</div>
                    {activeDraft.kbAbstained ? (
                      <div className="rounded border border-amber-200 bg-amber-50 p-2.5 text-xs text-amber-800 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300">Task 1 abstained — human review or escalation recommended.</div>
                    ) : (
                      <div className="space-y-2">
                        {activeDraft.citations.map((c, idx) => (
                          <div key={idx} className="rounded border border-slate-200 p-2.5 text-xs dark:border-slate-800 dark:bg-slate-950">
                            <div className="font-medium text-slate-900 dark:text-slate-100">{c.title}</div>
                            <div className="text-slate-500 dark:text-slate-400">{c.section_heading}</div>
                            <p className="mt-1 text-slate-700 dark:text-slate-300">{c.snippet}</p>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="space-y-2">
                    <div className="flex items-center justify-between text-xs text-slate-500 dark:text-slate-400">
                      <span className="font-semibold uppercase">Editable Reply (v{activeDraft.version})</span>
                      <span>Prompt v{activeDraft.promptVersion} | ${activeDraft.estimatedCostUsd.toFixed(5)}</span>
                    </div>
                    <textarea value={draftText} onChange={(e) => setDraftText(e.target.value)} rows={7} className="w-full rounded-md border border-slate-300 bg-white p-2.5 text-xs leading-relaxed text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                    <input value={feedbackNote} onChange={(e) => setFeedbackNote(e.target.value)} placeholder="Optional edit/rejection feedback note..." className="w-full rounded border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100" />
                    <div className="flex flex-wrap gap-2">
                      <button disabled={busy} onClick={() => void handleReview("approve_send")} className="inline-flex items-center gap-1 rounded bg-emerald-700 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-800 disabled:opacity-50"><Check className="h-3.5 w-3.5" /> Approve & Send</button>
                      <button disabled={busy} onClick={() => void handleReview("edit_send")} className="inline-flex items-center gap-1 rounded bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-slate-900 disabled:opacity-50 dark:bg-slate-700 dark:hover:bg-slate-600"><Edit3 className="h-3.5 w-3.5" /> Edit & Send</button>
                      <button disabled={busy} onClick={() => void handleReview("reject_rewrite")} className="inline-flex items-center gap-1 rounded border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"><RotateCcw className="h-3.5 w-3.5" /> Reject & Rewrite</button>
                      <button disabled={busy} onClick={() => void handleReview("escalate")} className="rounded border border-amber-300 bg-amber-50 px-2.5 py-1.5 text-xs font-medium text-amber-900 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-300">Escalate to Task 1</button>
                      {detail.email.status.includes("sent") && (
                        <button disabled={busy} onClick={() => void handleReview("flag_sent")} className="rounded border border-red-300 bg-red-50 px-2.5 py-1.5 text-xs font-medium text-red-800 dark:border-red-800 dark:bg-red-950/60 dark:text-red-300">Flag Sent (Revoke)</button>
                      )}
                    </div>
                  </div>
                </div>
              )}

              {detail.reviews.length > 0 && (
                <div className="border-t border-slate-200 pt-3 dark:border-slate-800">
                  <div className="text-xs font-semibold uppercase text-slate-500 dark:text-slate-400">Review & Exact Diff History</div>
                  <div className="mt-2 space-y-2">
                    {detail.reviews.map((rev) => (
                      <div key={rev.reviewId} className="rounded border border-slate-200 bg-slate-50 p-2.5 text-xs dark:border-slate-800 dark:bg-slate-950">
                        <div className="flex justify-between font-medium text-slate-900 dark:text-slate-100">
                          <span>{rev.action} by {rev.reviewerName}</span>
                          <span className="text-slate-500 dark:text-slate-400">{rev.charDeltaSummary}</span>
                        </div>
                        {rev.edited && (
                          <div className="mt-1.5 rounded bg-white p-2 font-mono text-[11px] leading-relaxed text-slate-800 dark:bg-slate-900 dark:text-slate-200">
                            {rev.wordDiff.map((seg, idx) => (
                              <span key={idx} className={seg.type === "insert" ? "bg-emerald-100 text-emerald-900 dark:bg-emerald-950 dark:text-emerald-300" : seg.type === "delete" ? "bg-red-100 text-red-900 line-through dark:bg-red-950 dark:text-red-300" : ""}>
                                {seg.text}
                              </span>
                            ))}
                          </div>
                        )}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
