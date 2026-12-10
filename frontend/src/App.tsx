import { useEffect, useState } from "react";
import { Activity, BookOpen, FileText, Mail, Moon, Sun } from "lucide-react";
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
  const [isDark, setIsDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("theme");
    return saved ? saved === "dark" : true;
  });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", isDark);
    localStorage.setItem("theme", isDark ? "dark" : "light");
  }, [isDark]);

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <aside className="flex w-60 shrink-0 flex-col justify-between border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div>
          <div className="border-b border-slate-200 px-4 py-4 dark:border-slate-800">
            <div className="text-sm font-bold tracking-tight text-slate-900 dark:text-slate-100">
              AI Tech Consultant
            </div>
            <div className="text-xs text-slate-500 dark:text-slate-400">
              Agency Operations Console
            </div>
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
                      ? "bg-slate-900 text-white dark:bg-slate-800 dark:text-slate-100 dark:ring-1 dark:ring-slate-700"
                      : "text-slate-700 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800/60 dark:hover:text-slate-200"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" />
                  <div>
                    <div className="font-medium leading-tight">{item.label}</div>
                    <div
                      className={`text-[11px] ${
                        active
                          ? "text-slate-300 dark:text-slate-300"
                          : "text-slate-400 dark:text-slate-500"
                      }`}
                    >
                      {item.sub}
                    </div>
                  </div>
                </button>
              );
            })}
          </nav>
        </div>

        <div className="border-t border-slate-200 p-3 dark:border-slate-800">
          <button
            type="button"
            onClick={() => setIsDark((prev) => !prev)}
            className="flex w-full items-center justify-between rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <span className="inline-flex items-center gap-2">
              {isDark ? <Moon className="h-3.5 w-3.5 text-slate-300" /> : <Sun className="h-3.5 w-3.5 text-amber-500" />}
              {isDark ? "Dark Theme" : "Light Theme"}
            </span>
            <span className="rounded bg-slate-200 px-1.5 py-0.5 text-[10px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
              Switch
            </span>
          </button>
        </div>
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
