import cors from "cors";
import express, { Express, NextFunction, Request, Response } from "express";
import { ZodError } from "zod";
import { AppHttpError, IInboxLLMBackend, InboxAgentService } from "./agent.js";
import { loadSettings, Task2Settings } from "./config.js";
import { REALISTIC_EMAIL_DATASET } from "./dataset.js";
import { InboxDatabase, utcNowIso } from "./db.js";
import {
  EmailCategorySchema,
  IngestRequestSchema,
  ProcessEmailRequestSchema,
  ReviewEmailRequestSchema,
  RevokeAutonomyRequestSchema,
} from "./schemas.js";
import {
  HttpTask1Client,
  ITask1Client,
  Task1ContractError,
  Task1UnavailableError,
} from "./task1Client.js";

export interface Task2AppDependencies {
  settings?: Task2Settings;
  task1Client?: ITask1Client;
  llmBackend?: IInboxLLMBackend;
}

export interface Task2AppContext {
  app: Express;
  db: InboxDatabase;
  service: InboxAgentService;
  settings: Task2Settings;
  task1Client: ITask1Client;
}

function sendError(
  res: Response,
  statusCode: number,
  code: string,
  message: string,
  details: Record<string, unknown> = {}
): void {
  res.status(statusCode).json({
    error: { code, message, details },
  });
}

export function createTask2App(deps: Task2AppDependencies = {}): Task2AppContext {
  const settings = deps.settings ?? loadSettings();
  const db = new InboxDatabase(settings.dbPath);
  const task1Client =
    deps.task1Client ?? new HttpTask1Client(settings.task1ApiUrl, settings.task1TimeoutMs);
  const service = new InboxAgentService(db, task1Client, settings, deps.llmBackend);

  const app = express();
  app.use(
    cors({
      origin: ["http://localhost:5173", "http://127.0.0.1:5173"],
      credentials: true,
    })
  );
  app.use(express.json({ limit: "2mb" }));

  app.get("/health", async (_req: Request, res: Response) => {
    let task1Reachable = false;
    let task1Error: string | null = null;
    try {
      await task1Client.checkHealth();
      task1Reachable = true;
    } catch (err: unknown) {
      task1Error = err instanceof Error ? err.message : String(err);
    }

    const emailStats = db.getEmailStats();
    const autonomy = db.listAutonomyStates();
    const unlockedCount = autonomy.filter((a) => a.autonomyUnlocked).length;

    res.json({
      status: "ok",
      service: settings.serviceName,
      version: settings.version,
      timestamp: utcNowIso(),
      anthropic_configured: settings.anthropicConfigured,
      default_model: settings.defaultModel,
      task1_api_url: settings.task1ApiUrl,
      task1_reachable: task1Reachable,
      task1_error: task1Error,
      stats: {
        total_emails: emailStats.total,
        by_status: emailStats.byStatus,
        autonomy_threshold: settings.autonomyThreshold,
        unlocked_categories: unlockedCount,
      },
    });
  });

  app.post("/emails/seed", (req: Request, res: Response, next: NextFunction) => {
    try {
      const splitFilter = typeof req.query["split"] === "string" ? req.query["split"] : "all";
      let insertedCount = 0;
      let skippedCount = 0;

      for (const item of REALISTIC_EMAIL_DATASET) {
        if (splitFilter !== "all" && item.dataset_split !== splitFilter) {
          continue;
        }
        const outcome = db.insertEmail({
          externalId: item.external_id,
          datasetSplit: item.dataset_split,
          senderEmail: item.sender_email,
          senderName: item.sender_name,
          subject: item.subject,
          body: item.body,
          receivedAt: item.received_at,
        });
        if (outcome.inserted) {
          insertedCount += 1;
        } else {
          skippedCount += 1;
        }
      }

      res.status(201).json({
        inserted: insertedCount,
        skipped_existing: skippedCount,
        total_dataset_size: REALISTIC_EMAIL_DATASET.length,
      });
    } catch (err) {
      next(err);
    }
  });

  app.post("/emails/ingest", async (req: Request, res: Response, next: NextFunction) => {
    try {
      const parsed = IngestRequestSchema.parse(req.body);
      const createdEmails = [];

      for (const item of parsed.emails) {
        const outcome = db.insertEmail({
          externalId: item.external_id,
          datasetSplit: item.dataset_split,
          senderEmail: item.sender_email,
          senderName: item.sender_name,
          subject: item.subject,
          body: item.body,
          receivedAt: item.received_at,
        });
        if (parsed.auto_process) {
          const processed = await service.processEmail(outcome.email.emailId);
          createdEmails.push(processed.email);
        } else {
          createdEmails.push(outcome.email);
        }
      }

      res.status(201).json({
        count: createdEmails.length,
        items: createdEmails,
      });
    } catch (err) {
      next(err);
    }
  });

  app.get("/emails", (req: Request, res: Response, next: NextFunction) => {
    try {
      const result = db.listEmails({
        status: typeof req.query["status"] === "string" ? req.query["status"] : "all",
        category: typeof req.query["category"] === "string" ? req.query["category"] : "all",
        riskLevel: typeof req.query["risk_level"] === "string" ? req.query["risk_level"] : "all",
        split: typeof req.query["split"] === "string" ? req.query["split"] : "all",
        query: typeof req.query["q"] === "string" ? req.query["q"] : undefined,
        limit: typeof req.query["limit"] === "string" ? Number(req.query["limit"]) : 100,
        offset: typeof req.query["offset"] === "string" ? Number(req.query["offset"]) : 0,
      });
      res.json(result);
    } catch (err) {
      next(err);
    }
  });

  app.get("/emails/:emailId", (req: Request, res: Response, next: NextFunction) => {
    try {
      const emailId = String(req.params["emailId"] ?? "");
      const email = db.getEmailById(emailId);
      if (!email) {
        throw new AppHttpError(404, "EMAIL_NOT_FOUND", `Email '${emailId}' not found.`, {
          email_id: emailId,
        });
      }
      const drafts = db.listDraftsForEmail(emailId);
      const reviews = db.listReviewsForEmail(emailId);
      const autonomyState = email.category ? db.getAutonomyState(email.category) : null;
      res.json({
        email,
        drafts,
        reviews,
        autonomy_state: autonomyState,
      });
    } catch (err) {
      next(err);
    }
  });

  app.post("/emails/:emailId/process", async (req: Request, res: Response, next: NextFunction) => {
    try {
      const emailId = String(req.params["emailId"] ?? "");
      const payload = ProcessEmailRequestSchema.parse(req.body ?? {});
      const result = await service.processEmail(emailId, {
        model: payload.model,
        autoSendIfEligible: payload.auto_send_if_eligible,
        feedbackNote: payload.feedback_note,
      });
      res.json({
        email: result.email,
        draft: result.draft,
        task1_response: result.task1Response,
        auto_sent: result.autoSent,
        autonomy_note: result.autonomyNote,
      });
    } catch (err) {
      next(err);
    }
  });

  app.post("/emails/:emailId/review", async (req: Request, res: Response, next: NextFunction) => {
    try {
      const emailId = String(req.params["emailId"] ?? "");
      const payload = ReviewEmailRequestSchema.parse(req.body);
      const result = await service.reviewEmail(emailId, {
        action: payload.action,
        reviewerName: payload.reviewer_name,
        finalText: payload.final_text,
        feedbackNote: payload.feedback_note,
        saveFeedbackPrompt: payload.save_feedback_prompt,
        model: payload.model,
      });
      res.json({
        email: result.email,
        review: result.review,
        diff: result.diff,
        autonomy_state: result.autonomyState,
        rewritten_draft: result.rewrittenDraft,
        prompt_version_created: result.promptVersionCreated,
        escalation_id: result.escalationId,
      });
    } catch (err) {
      next(err);
    }
  });

  app.get("/autonomy", (_req: Request, res: Response) => {
    res.json({
      threshold: settings.autonomyThreshold,
      categories: db.listAutonomyStates(),
    });
  });

  app.post("/autonomy/:category/revoke", (req: Request, res: Response, next: NextFunction) => {
    try {
      const category = EmailCategorySchema.parse(req.params["category"]);
      const payload = RevokeAutonomyRequestSchema.parse(req.body);
      const updated = service.revokeCategoryAutonomy(category, payload.reason);
      res.json({ category_state: updated });
    } catch (err) {
      next(err);
    }
  });

  app.get("/prompts", (_req: Request, res: Response) => {
    res.json({
      versions: db.listPromptVersions(),
    });
  });

  app.use((err: unknown, _req: Request, res: Response, _next: NextFunction) => {
    if (err instanceof AppHttpError) {
      sendError(res, err.statusCode, err.code, err.message, err.details);
      return;
    }
    if (err instanceof Task1UnavailableError) {
      sendError(res, err.statusCode, "TASK1_UNAVAILABLE", err.message);
      return;
    }
    if (err instanceof Task1ContractError) {
      sendError(res, 502, "TASK1_CONTRACT_ERROR", err.message);
      return;
    }
    if (err instanceof ZodError) {
      sendError(res, 422, "VALIDATION_ERROR", "Request or model output failed schema validation.", {
        issues: err.issues,
      });
      return;
    }
    const message = err instanceof Error ? err.message : "Unexpected internal server error.";
    sendError(res, 500, "INTERNAL_ERROR", message);
  });

  return { app, db, service, settings, task1Client };
}

function isMainModule(): boolean {
  const entry = process.argv[1];
  return Boolean(entry && (entry.endsWith("server.ts") || entry.endsWith("server.js")));
}

if (isMainModule()) {
  const ctx = createTask2App();
  const server = ctx.app.listen(ctx.settings.port, ctx.settings.host, () => {
    console.log(
      `Task 2 Inbox Agent listening on http://${ctx.settings.host}:${ctx.settings.port}`
    );
  });

  const shutdown = (): void => {
    server.close(() => {
      ctx.db.close();
      process.exit(0);
    });
  };
  process.on("SIGINT", shutdown);
  process.on("SIGTERM", shutdown);
}
