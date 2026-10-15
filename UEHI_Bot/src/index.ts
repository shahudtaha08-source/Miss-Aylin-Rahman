import http from "node:http";
import { loadEnv } from "./app/config/env";
import { createLogger, redactText } from "./app/logging/logger";
import { createAIService } from "./ai/ai.service";
import { CompanionService } from "./companion/companion.service";
import { ContextManager } from "./companion/context/context-manager";
import { defaultPersonality } from "./companion/personality/personality";
import { MemoryService } from "./memory/memory.service";
import { ProfileService } from "./memory/profile.service";
import { InMemoryMemoryRepository } from "./memory/repositories/in-memory-memory.repository";
import { InMemoryProfileRepository } from "./memory/repositories/in-memory-profile.repository";
import { PostgresMemoryRepository } from "./memory/repositories/postgres-memory.repository";
import { PostgresProfileRepository } from "./memory/repositories/postgres-profile.repository";
import { PgDatabase } from "./database/client/database";
import { runMigrations } from "./database/migrations";
import { HealthService } from "./health/health";
import { closeHealthServer, startHealthServer } from "./health/server";
import { probeDatabase, startDatabaseProbe } from "./health/database-probe";
import { createBot } from "./telegram/bot/bot";
import {
  startTelegram,
  stopTelegram,
  TELEGRAM_STOP_TIMEOUT_MS,
} from "./telegram/bot/startup";

async function main(): Promise<void> {
  const { config, missingOptional } = loadEnv();

  const secrets = [
    config.telegramBotToken,
    config.openRouterApiKey ?? "",
    config.databaseUrl ?? "",
  ].filter(Boolean);
  const logger = createLogger(secrets, config.nodeEnv === "production" ? "info" : "debug");

  for (const name of missingOptional) {
    logger.info(`Optional environment variable not set: ${name}`);
  }
  if (!config.openRouterApiKey || !config.openRouterModel) {
    logger.warn(
      "OpenRouter is not configured (OPENROUTER_API_KEY / OPENROUTER_MODEL). AI replies will be unavailable and a temporary development response is used instead.",
    );
  }

  const health = new HealthService(config.nodeEnv);

  let database: PgDatabase | null = null;
  let stopDatabaseProbe: (() => void) | null = null;
  let memoryRepository;
  let profileRepository;
  if (config.databaseUrl) {
    database = new PgDatabase(config.databaseUrl, config.databaseMaxConnections, logger);
    const connectivity = await probeDatabase(database, "postgres");
    health.report("database", connectivity);
    if (connectivity.ok) {
      logger.info("Database connection verified", { detail: connectivity.detail });
    } else {
      logger.error("Database connection check failed", {
        detail: connectivity.detail,
        hint: "Check DATABASE_URL, credentials and network access. The migration step reports the exact error.",
      });
    }
    if (config.autoMigrate) {
      await runMigrations(database, logger);
    }
    stopDatabaseProbe = startDatabaseProbe({
      database,
      health,
      logger,
      backendName: "postgres",
    });
    memoryRepository = new PostgresMemoryRepository(database);
    profileRepository = new PostgresProfileRepository(database);
  } else {
    logger.warn("DATABASE_URL is not set; using in-memory memory. Data will be lost on restart.");
    memoryRepository = new InMemoryMemoryRepository();
    profileRepository = new InMemoryProfileRepository();
    health.report("database", { ok: false, detail: "not configured (DATABASE_URL missing)" });
  }

  const memoryService = new MemoryService(memoryRepository);
  const profileService = new ProfileService(profileRepository);
  const ai = createAIService(config, logger);
  health.report("ai", {
    ok: ai.configured,
    detail: ai.configured
      ? `configured with OPENROUTER_MODEL`
      : "not configured (set OPENROUTER_API_KEY and OPENROUTER_MODEL)",
  });
  health.report("memory", { ok: true, detail: memoryService.backend });
  health.report("profile", { ok: true, detail: profileService.backend });

  const contextManager = new ContextManager(config.contextMaxMessages);
  const companion = new CompanionService({
    ai,
    contextManager,
    memoryService,
    profileService,
    personality: defaultPersonality,
    logger,
  });

  const bot = createBot({ config, logger, companion, health });
  health.report("telegram", { ok: false, detail: "connecting to api.telegram.org" });

  logger.info("Starting UEHI bot", {
    nodeEnv: config.nodeEnv,
    port: config.port ?? null,
    database: config.databaseUrl ? "postgres" : "in-memory",
    autoMigrate: config.autoMigrate,
    memoryBackend: memoryService.backend,
    profileBackend: profileService.backend,
    ai: ai.configured ? "openrouter" : "not configured (development fallback)",
    model: config.openRouterModel ?? null,
    contextMaxMessages: config.contextMaxMessages,
  });

  let healthServer: http.Server | null = null;
  if (config.port) {
    healthServer = startHealthServer(config.port, health, logger);
  } else {
    logger.info("PORT is not set; health HTTP server is disabled (set PORT for Render).");
  }

  let shuttingDown = false;
  async function shutdown(exitCode: number): Promise<void> {
    if (shuttingDown) return;
    shuttingDown = true;
    logger.info("Shutting down gracefully...");
    try {
      await stopTelegram(bot, TELEGRAM_STOP_TIMEOUT_MS, logger);
    } catch (error) {
      logger.error("Error stopping bot", { error: (error as Error).message });
    }
    if (stopDatabaseProbe) stopDatabaseProbe();
    if (healthServer) {
      await closeHealthServer(healthServer);
    }
    if (database) {
      try {
        await database.close();
      } catch (error) {
        logger.error("Error closing database pool", {
          error: redactText((error as Error).message, secrets),
        });
      }
    }
    process.exit(exitCode);
  }

  process.once("SIGINT", () => void shutdown(0));
  process.once("SIGTERM", () => void shutdown(0));
  process.once("uncaughtException", (error) => {
    logger.error("Uncaught exception", { error: error.message });
    void shutdown(1);
  });
  process.once("unhandledRejection", (reason) => {
    logger.error("Unhandled rejection", { error: reason instanceof Error ? reason.message : String(reason) });
    void shutdown(1);
  });

  const telegramResult = await startTelegram(bot, {
    logger,
    isShuttingDown: () => shuttingDown,
    onStatus: (status) => health.report("telegram", status),
    startOptions: {
      onStart: (botInfo) => {
        logger.info("UEHI bot started", { username: botInfo.username, nodeEnv: config.nodeEnv });
      },
    },
  });

  if (!telegramResult.started) {
    logger.warn("Telegram long polling is not running", { detail: telegramResult.detail });
    return;
  }

  health.report("telegram", { ok: true, detail: `polling as @${bot.botInfo.username}` });
}

const STARTUP_SECRETS = [
  process.env.TELEGRAM_BOT_TOKEN,
  process.env.OPENROUTER_API_KEY,
  process.env.DATABASE_URL,
].filter((value): value is string => Boolean(value));

main().catch((error) => {
  const message = error instanceof Error ? error.message : String(error);
  console.error("Application failed to start:", redactText(message, STARTUP_SECRETS));
  process.exit(1);
});