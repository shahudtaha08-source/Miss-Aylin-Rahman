import type { Database } from "../client/database";
import type { Logger } from "../../app/logging/logger";
import { initialSql } from "./0001-initial";

export interface Migration {
  name: string;
  up: string;
}

export const migrations: Migration[] = [
  { name: "0001-initial", up: initialSql },
];

export async function runMigrations(database: Database, logger: Logger): Promise<void> {
  await database.execute(
    "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TIMESTAMPTZ NOT NULL DEFAULT now())",
  );
  const appliedRows = await database.query<{ name: string }>("SELECT name FROM schema_migrations");
  const applied = new Set(appliedRows.map((row) => row.name));

  for (const migration of migrations) {
    if (applied.has(migration.name)) continue;
    await database.execute(migration.up);
    await database.execute("INSERT INTO schema_migrations (name) VALUES ($1)", [migration.name]);
    logger.info(`Applied migration: ${migration.name}`);
  }

  logger.info("Database migrations are up to date.");
}