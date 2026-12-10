import {
  Task1ErrorEnvelopeSchema,
  Task1EscalationCreateResponse,
  Task1EscalationCreateResponseSchema,
  Task1Health,
  Task1HealthSchema,
  Task1QueryResponse,
  Task1QueryResponseSchema,
} from "./schemas.js";

export class Task1UnavailableError extends Error {
  public readonly statusCode: number;

  constructor(message: string, statusCode: number = 503) {
    super(message);
    this.name = "Task1UnavailableError";
    this.statusCode = statusCode;
  }
}

export class Task1ContractError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "Task1ContractError";
  }
}

export interface Task1QueryInput {
  question: string;
  topK?: number;
  model?: string | null;
  includeImages?: boolean;
  createEscalationOnAbstain?: boolean;
}

export interface Task1EscalationInput {
  question: string;
  context: string | null;
  sourceRefId: string | null;
}

export interface ITask1Client {
  checkHealth(): Promise<Task1Health>;
  queryKnowledge(input: Task1QueryInput): Promise<Task1QueryResponse>;
  createEscalation(input: Task1EscalationInput): Promise<Task1EscalationCreateResponse>;
}

/**
 * Strictly typed HTTP-only client for Task 1 (Knowledge Brain).
 * Zero shared Python imports or direct SQLite access.
 */
export class HttpTask1Client implements ITask1Client {
  private readonly baseUrl: string;
  private readonly timeoutMs: number;
  private readonly fetchImpl: typeof fetch;

  constructor(
    baseUrl: string,
    timeoutMs: number = 15000,
    fetchImpl: typeof fetch = fetch
  ) {
    this.baseUrl = baseUrl.replace(/\/+$/, "");
    this.timeoutMs = timeoutMs;
    this.fetchImpl = fetchImpl;
  }

  public async checkHealth(): Promise<Task1Health> {
    const json = await this.requestJson("/health", { method: "GET" });
    const parsed = Task1HealthSchema.safeParse(json);
    if (!parsed.success) {
      throw new Task1ContractError(
        `Task 1 /health schema mismatch: ${parsed.error.message}`
      );
    }
    return parsed.data;
  }

  public async queryKnowledge(input: Task1QueryInput): Promise<Task1QueryResponse> {
    const json = await this.requestJson("/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: input.question,
        top_k: input.topK ?? 5,
        model: input.model ?? null,
        include_images: input.includeImages ?? true,
        caller_service: "task2-inbox-agent",
        create_escalation_on_abstain: input.createEscalationOnAbstain ?? false,
      }),
    });

    const parsed = Task1QueryResponseSchema.safeParse(json);
    if (!parsed.success) {
      throw new Task1ContractError(
        `Task 1 /query schema mismatch: ${parsed.error.message}`
      );
    }
    return parsed.data;
  }

  public async createEscalation(
    input: Task1EscalationInput
  ): Promise<Task1EscalationCreateResponse> {
    const json = await this.requestJson("/escalations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        question: input.question,
        context: input.context,
        source_service: "task2-inbox-agent",
        source_ref_id: input.sourceRefId,
      }),
    });

    const parsed = Task1EscalationCreateResponseSchema.safeParse(json);
    if (!parsed.success) {
      throw new Task1ContractError(
        `Task 1 /escalations schema mismatch: ${parsed.error.message}`
      );
    }
    return parsed.data;
  }

  private async requestJson(pathName: string, init: RequestInit): Promise<unknown> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), this.timeoutMs);

    try {
      const response = await this.fetchImpl(`${this.baseUrl}${pathName}`, {
        ...init,
        signal: controller.signal,
      });

      const text = await response.text();
      let payload: unknown = null;
      if (text.length > 0) {
        try {
          payload = JSON.parse(text) as unknown;
        } catch {
          throw new Task1ContractError(
            `Task 1 returned non-JSON response (${response.status}) for ${pathName}.`
          );
        }
      }

      if (!response.ok) {
        const errParsed = Task1ErrorEnvelopeSchema.safeParse(payload);
        const msg = errParsed.success
          ? `Task 1 error [${errParsed.data.error.code}]: ${errParsed.data.error.message}`
          : `Task 1 HTTP ${response.status} on ${pathName}`;
        throw new Task1UnavailableError(msg, response.status >= 500 ? 503 : response.status);
      }

      return payload;
    } catch (err: unknown) {
      if (err instanceof Task1UnavailableError || err instanceof Task1ContractError) {
        throw err;
      }
      const message = err instanceof Error ? err.message : String(err);
      throw new Task1UnavailableError(
        `Cannot reach Task 1 Knowledge Brain at ${this.baseUrl}: ${message}`,
        503
      );
    } finally {
      clearTimeout(timer);
    }
  }
}
