import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink, Image as ImageIcon, RefreshCw, Send, X } from "lucide-react";
import { api } from "../api";
import { MODELS, type CrawlStatus, type EscalationItem, type QueryImageRef, type QueryResponse, type Task1Health } from "../types";

export function KnowledgeBrainView() {
  const [health, setHealth] = useState<Task1Health | null>(null);
  const [crawl, setCrawl] = useState<CrawlStatus | null>(null);
  const [escalations, setEscalations] = useState<EscalationItem[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [maxArticles, setMaxArticles] = useState<string>("10");
  const [analyzeImages, setAnalyzeImages] = useState(true);
  const [syncing, setSyncing] = useState(false);

  const [question, setQuestion] = useState("");
  const [model, setModel] = useState<string>(MODELS[0]);
  const [autoEscalate, setAutoEscalate] = useState(true);
  const [querying, setQuerying] = useState(false);
  const [result, setResult] = useState<QueryResponse | null>(null);
  const [modalImg, setModalImg] = useState<QueryImageRef | null>(null);

  const [resolvingId, setResolvingId] = useState<string | null>(null);
  const [expertName, setExpertName] = useState("Senior Consultant");
  const [expertAnswer, setExpertAnswer] = useState("");
  const [expertNotes, setExpertNotes] = useState("");

  const refresh = async () => {
    try {
      setError(null);
      const [h, c, esc] = await Promise.all([api.task1Health(), api.crawlStatus(), api.listEscalations()]);
      setHealth(h);
      setCrawl(c);
      setEscalations(esc.items);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  useEffect(() => {
    void refresh();
  }, []);

  const handleSync = async () => {
    try {
      setSyncing(true);
      setError(null);
      const bound = maxArticles.trim() === "" ? null : Number(maxArticles);
      await api.triggerCrawl(bound, analyzeImages);
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSyncing(false);
    }
  };

  const handleQuery = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!question.trim()) return;
    try {
      setQuerying(true);
      setError(null);
      const res = await api.queryKnowledge(question.trim(), model, autoEscalate);
      setResult(res);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setQuerying(false);
    }
  };

  const handleResolve = async (id: string) => {
    if (!expertAnswer.trim()) return;
    try {
      setError(null);
      await api.resolveEscalation(id, expertName, expertAnswer.trim(), expertNotes.trim());
      setResolvingId(null);
      setExpertAnswer("");
      setExpertNotes("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Task 1 — Knowledge Brain</h1>
          <p className="text-sm text-slate-500">Single source of truth: crawler sync, multimodal RAG citations, and expert escalation memory.</p>
        </div>
        <button onClick={() => void refresh()} className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50">
          <RefreshCw className="h-4 w-4" /> Refresh
        </button>
      </div>

      {error && (
        <div className="flex items-center gap-2 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-800">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Stats + Crawl Controls */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Corpus Index</div>
          {health ? (
            <div className="mt-2 grid grid-cols-2 gap-2 text-sm">
              <div><span className="text-slate-500">Active Articles:</span> <span className="font-semibold">{health.stats.active_articles}</span></div>
              <div><span className="text-slate-500">Deleted:</span> <span className="font-semibold">{health.stats.deleted_articles}</span></div>
              <div><span className="text-slate-500">Chunks:</span> <span className="font-semibold">{health.stats.total_chunks}</span></div>
              <div><span className="text-slate-500">Vision Cache:</span> <span className="font-semibold">{health.stats.analyzed_images}</span></div>
            </div>
          ) : (
            <div className="mt-2 text-sm text-slate-400">Loading stats...</div>
          )}
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4 lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-xs font-medium uppercase tracking-wide text-slate-500">Incremental Sitemap Sync</div>
            {crawl && (
              <span className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${crawl.status === "completed" ? "bg-emerald-100 text-emerald-800" : crawl.status === "running" ? "bg-amber-100 text-amber-800" : "bg-slate-100 text-slate-700"}`}>
                {crawl.status.toUpperCase()} {crawl.job_id ? `(${crawl.job_id})` : ""}
              </span>
            )}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <label className="text-xs text-slate-600">
              Max Articles (blank = full)
              <input value={maxArticles} onChange={(e) => setMaxArticles(e.target.value)} placeholder="10" className="ml-2 w-20 rounded border border-slate-300 px-2 py-1 text-sm" />
            </label>
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-700">
              <input type="checkbox" checked={analyzeImages} onChange={(e) => setAnalyzeImages(e.target.checked)} />
              Analyze Screenshots (Claude Vision)
            </label>
            <button disabled={syncing} onClick={() => void handleSync()} className="rounded-md bg-slate-900 px-3 py-1.5 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50">
              {syncing ? "Starting..." : "Trigger Sync"}
            </button>
          </div>
          {crawl && crawl.job_id && (
            <div className="mt-2 text-xs text-slate-500">
              Discovered: {crawl.counts.discovered_urls} | New: {crawl.counts.new_articles} | Modified: {crawl.counts.modified_articles} | Unchanged: {crawl.counts.unchanged_articles} | Soft-Deleted: {crawl.counts.soft_deleted_articles} | Failed: {crawl.counts.failed_urls}
            </div>
          )}
        </div>
      </div>

      {/* Grounded RAG Chat */}
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Grounded RAG Query</h2>
        <form onSubmit={(e) => void handleQuery(e)} className="mt-3 flex flex-col gap-3 sm:flex-row">
          <input
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Ask a Brilliant Directories product question..."
            className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm focus:border-slate-500 focus:outline-none"
          />
          <select value={model} onChange={(e) => setModel(e.target.value)} className="rounded-md border border-slate-300 bg-white px-2.5 py-2 text-sm">
            {MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
          <label className="inline-flex items-center gap-1.5 text-xs text-slate-600">
            <input type="checkbox" checked={autoEscalate} onChange={(e) => setAutoEscalate(e.target.checked)} />
            Auto-escalate on abstain
          </label>
          <button disabled={querying} type="submit" className="inline-flex items-center justify-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-50">
            <Send className="h-4 w-4" /> {querying ? "Querying..." : "Ask"}
          </button>
        </form>

        {result && (
          <div className="mt-4 space-y-4 border-t border-slate-100 pt-4">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className={`rounded-full px-2.5 py-0.5 font-medium ${result.abstained ? "bg-amber-100 text-amber-800" : "bg-emerald-100 text-emerald-800"}`}>
                {result.abstained ? "ABSTAINED" : `CONFIDENCE: ${result.confidence.toUpperCase()}`}
              </span>
              <span className="text-slate-500">Model: {result.model_used}</span>
              <span className="text-slate-500">Latency: {result.latency_ms}ms</span>
              <span className="text-slate-500">Cost: ${result.usage.estimated_cost_usd.toFixed(5)}</span>
              {result.escalation_id && (
                <span className="rounded bg-slate-100 px-2 py-0.5 font-mono text-slate-700">Escalation: {result.escalation_id}</span>
              )}
            </div>
            <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-800">{result.answer}</p>
            {result.abstention_reason && (
              <p className="text-xs text-amber-700">Reason: {result.abstention_reason}</p>
            )}

            {result.citations.length > 0 && (
              <div>
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Verifiable Citations ({result.citations.length})</div>
                <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                  {result.citations.map((c, i) => (
                    <div key={`${c.article_id}_${i}`} className="rounded border border-slate-200 bg-slate-50 p-3 text-xs">
                      <div className="flex items-start justify-between gap-2 font-medium text-slate-900">
                        <span>{c.title}</span>
                        <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px]">{c.source_type}</span>
                      </div>
                      <div className="mt-0.5 text-slate-500">{c.section_heading}</div>
                      <p className="mt-1 line-clamp-2 text-slate-700">{c.snippet}</p>
                      {c.url.startsWith("http") && (
                        <a href={c.url} target="_blank" rel="noreferrer" className="mt-1.5 inline-flex items-center gap-1 text-slate-700 underline">
                          Open source <ExternalLink className="h-3 w-3" />
                        </a>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            )}

            {result.images.length > 0 && (
              <div>
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">Referenced Screenshots</div>
                <div className="mt-2 flex flex-wrap gap-3">
                  {result.images.map((img) => (
                    <button key={img.image_url} onClick={() => setModalImg(img)} className="flex w-52 items-center gap-2 rounded border border-slate-200 bg-white p-2 text-left text-xs hover:bg-slate-50">
                      <ImageIcon className="h-5 w-5 shrink-0 text-slate-500" />
                      <div className="min-w-0">
                        <div className="truncate font-medium text-slate-800">{img.alt_text || img.article_title}</div>
                        <div className="truncate text-slate-500">{img.vision_summary}</div>
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Human Escalation Queue */}
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Human Escalation Queue ({escalations.length})</h2>
        {escalations.length === 0 ? (
          <p className="mt-2 text-sm text-slate-500">No escalations yet. Abstaining queries or Inbox escalations appear here.</p>
        ) : (
          <div className="mt-3 space-y-3">
            {escalations.map((esc) => (
              <div key={esc.escalation_id} className="rounded-md border border-slate-200 p-3.5 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="font-medium text-slate-900">{esc.question}</div>
                  <div className="flex items-center gap-2 text-xs">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-slate-600">{esc.source_service}</span>
                    <span className={`rounded-full px-2.5 py-0.5 font-medium ${esc.status === "resolved" ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}`}>
                      {esc.status.toUpperCase()}
                    </span>
                  </div>
                </div>
                {esc.context && <div className="mt-1 text-xs text-slate-500">{esc.context}</div>}
                {esc.status === "resolved" ? (
                  <div className="mt-2 flex items-start gap-1.5 rounded bg-emerald-50 p-2 text-xs text-emerald-900">
                    <CheckCircle2 className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                    <div><span className="font-semibold">Expert ({esc.expert_name}, v{esc.memory_version}):</span> {esc.expert_answer}</div>
                  </div>
                ) : resolvingId === esc.escalation_id ? (
                  <div className="mt-3 space-y-2 rounded bg-slate-50 p-3">
                    <input value={expertName} onChange={(e) => setExpertName(e.target.value)} placeholder="Expert name" className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs" />
                    <textarea value={expertAnswer} onChange={(e) => setExpertAnswer(e.target.value)} rows={3} placeholder="Enter verified answer to store in Knowledge Brain memory..." className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs" />
                    <input value={expertNotes} onChange={(e) => setExpertNotes(e.target.value)} placeholder="Optional notes" className="w-full rounded border border-slate-300 px-2.5 py-1.5 text-xs" />
                    <div className="flex gap-2">
                      <button onClick={() => void handleResolve(esc.escalation_id)} className="rounded bg-slate-900 px-3 py-1 text-xs font-medium text-white">Submit & Index Memory</button>
                      <button onClick={() => setResolvingId(null)} className="rounded border border-slate-300 bg-white px-3 py-1 text-xs">Cancel</button>
                    </div>
                  </div>
                ) : (
                  <button onClick={() => setResolvingId(esc.escalation_id)} className="mt-2 rounded border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50">
                    Resolve & Feed to Memory
                  </button>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {modalImg && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4" onClick={() => setModalImg(null)}>
          <div className="max-w-2xl rounded-lg bg-white p-4 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <div className="flex items-center justify-between border-b border-slate-200 pb-2">
              <div className="text-sm font-semibold">{modalImg.article_title}</div>
              <button onClick={() => setModalImg(null)}><X className="h-4 w-4" /></button>
            </div>
            <img src={modalImg.image_url} alt={modalImg.alt_text} className="mt-3 max-h-96 w-full rounded border border-slate-200 object-contain" />
            <p className="mt-3 text-xs text-slate-700"><span className="font-semibold">Vision Summary:</span> {modalImg.vision_summary}</p>
          </div>
        </div>
      )}
    </div>
  );
}
