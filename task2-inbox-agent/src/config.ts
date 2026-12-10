import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const CURRENT_DIR = path.dirname(fileURLToPath(import.meta.url));
export const SERVICE_ROOT = path.resolve(CURRENT_DIR, "..");
export const WORKSPACE_ROOT = path.resolve(SERVICE_ROOT, "..");

function resolveWorkspacePath(raw: string | undefined, fallbackRelative: string): string {
  const chosen = raw && raw.trim().length > 0 ? raw.trim() : fallbackRelative;
  return path.isAbsolute(chosen) ? chosen : path.resolve(WORKSPACE_ROOT, chosen);
}

export function loadRootDotenv(): void {
  const envPath = path.join(WORKSPACE_ROOT, ".env");
  if (!fs.existsSync(envPath)) {
    return;
  }
  const raw = fs.readFileSync(envPath, "utf8").replace(/^\uFEFF/, "");
  for (const lineRaw of raw.split(/\r?\n/)) {
    const line = lineRaw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) {
      continue;
    }
    const eqIdx = line.indexOf("=");
    const key = line.slice(0, eqIdx).trim();
    const val = line
      .slice(eqIdx + 1)
      .trim()
      .replace(/^["']|["']$/g, "");
    if (!process.env[key]) {
      process.env[key] = val;
    }
  }
}

export interface Task2Settings {
  serviceName: string;
  version: string;
  host: string;
  port: number;
  dbPath: string;
  task1ApiUrl: string;
  task1TimeoutMs: number;
  autonomyThreshold: number;
  defaultModel: string;
  smartModel: string;
  anthropicApiKey: string;
  anthropicConfigured: boolean;
}

const MODEL_PRICING_PER_1M: Record<string, readonly [number, number]> = {
  "claude-haiku-4-5-20251001": [0.8, 4.0],
  "claude-3-5-haiku-20241022": [0.8, 4.0],
  "claude-sonnet-4-6": [3.0, 15.0],
  "claude-sonnet-4-5-20250929": [3.0, 15.0],
};

export function estimateCostUsd(
  model: string,
  inputTokens: number,
  outputTokens: number
): number {
  const rates = MODEL_PRICING_PER_1M[model] ?? [1.0, 5.0];
  const cost = (inputTokens / 1_000_000) * rates[0] + (outputTokens / 1_000_000) * rates[1];
  return Number(cost.toFixed(6));
}

export function loadSettings(overrides: Partial<Task2Settings> = {}): Task2Settings {
  loadRootDotenv();
  const apiKey = (overrides.anthropicApiKey ?? process.env["ANTHROPIC_API_KEY"] ?? "").trim();
  const configured = Boolean(apiKey && apiKey !== "your_anthropic_api_key_here");

  return {
    serviceName: "task2-inbox-agent",
    version: "1.0.0",
    host: overrides.host ?? process.env["TASK2_HOST"] ?? "127.0.0.1",
    port: overrides.port ?? Number(process.env["TASK2_PORT"] ?? "8002"),
    dbPath:
      overrides.dbPath ??
      resolveWorkspacePath(process.env["TASK2_DB_PATH"], "task2-inbox-agent/data/inbox_agent.db"),
    task1ApiUrl: (overrides.task1ApiUrl ?? process.env["TASK1_API_URL"] ?? "http://localhost:8001").replace(
      /\/+$/,
      ""
    ),
    task1TimeoutMs: overrides.task1TimeoutMs ?? Number(process.env["TASK1_TIMEOUT_MS"] ?? "15000"),
    autonomyThreshold:
      overrides.autonomyThreshold ?? Number(process.env["TASK2_AUTONOMY_THRESHOLD"] ?? "20"),
    defaultModel:
      overrides.defaultModel ??
      process.env["CLAUDE_DEFAULT_MODEL"] ??
      "claude-haiku-4-5-20251001",
    smartModel: overrides.smartModel ?? process.env["CLAUDE_SMART_MODEL"] ?? "claude-sonnet-4-6",
    anthropicApiKey: apiKey,
    anthropicConfigured: configured,
  };
}
