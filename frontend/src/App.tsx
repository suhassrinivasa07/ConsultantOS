import { useState } from "react";
import { Activity, BookOpen, FileText, Mail } from "lucide-react";
import { InboxAgentView } from "./components/InboxAgentView";
import { KnowledgeBrainView } from "./components/KnowledgeBrainView";
import { MeetingScopeView } from "./components/MeetingScopeView";
import { SystemHealthView } from "./components/SystemHealthView";

type TabKey = "brain" | "inbox" | "scope" | "health";

const NAV_ITEMS: Array<{ key: TabKey; label: string; sub: string; icon: typeof BookOpen }> = [
  { key: "brain", label: "Knowledge Brain", sub: "Task 1 (:8001)", icon: BookOpen },
  { key: "inbox", label: "Inbox Agent", sub: "Task 2 (:8002)", icon: Mail },
  { key: "scope", label: "Meeting to Scope", sub: "Task 3 (:8003)", icon: FileText },
  { key: "health", label: "Evals & Health", sub: "System Status", icon: Activity },
];

export function App() {
  const [tab, setTab] = useState<TabKey>("brain");

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <aside className="w-60 shrink-0 border-r border-slate-200 bg-white">
        <div className="border-b border-slate-200 px-4 py-4">
          <div className="text-sm font-bold tracking-tight text-slate-900">AI Tech Consultant</div>
          <div className="text-xs text-slate-500">Agency Operations Console</div>
        </div>
        <nav className="space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.key;
            return (
              <button
                key={item.key}
                onClick={() => setTab(item.key)}
                className={`flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm transition ${
                  active
                    ? "bg-slate-900 text-white"
                    : "text-slate-700 hover:bg-slate-100"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <div>
                  <div className="font-medium leading-tight">{item.label}</div>
                  <div className={`text-[11px] ${active ? "text-slate-300" : "text-slate-400"}`}>
                    {item.sub}
                  </div>
                </div>
              </button>
            );
          })}
        </nav>
      </aside>

      <main className="flex-1 p-6">
        <div className="mx-auto max-w-6xl">
          {tab === "brain" && <KnowledgeBrainView />}
          {tab === "inbox" && <InboxAgentView />}
          {tab === "scope" && <MeetingScopeView />}
          {tab === "health" && <SystemHealthView />}
        </div>
      </main>
    </div>
  );
}

export default App;
