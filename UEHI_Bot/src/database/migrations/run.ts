import { loadEnv } from "../../app/config/env";
import { createLogger } from "../../app/logging/logger";
import { PgDatabase } from "../client/database";
import { runMigrations } from "./index";

async function main(): Promise<void> {
  const { config } = loadEnv();

  if (!config.databaseUrl) {
    console.error("DATABASE_URL is not set. Cannot run migrations.");
    process.exit(1);
  }

  const secrets = [
    config.telegramBotToken,
    config.openRouterApiKey ?? "",
    config.databaseUrl,
  ].filter(Boolean);
  const logger = createLogger(secrets, "info");
  const database = new PgDatabase(config.databaseUrl, config.databaseMaxConnections, logger);

  try {
    await runMigrations(database, logger);
  } finally {
    await database.close();
  }
}

main().catch((error: unknown) => {
  console.error("Migration run failed:", error instanceof Error ? error.message : error);
  process.exit(1);
});