import { describe, it, expect, vi } from "vitest";
import type { Database } from "../client/database";
import type { Logger } from "../../app/logging/logger";
import { createLogger } from "../../app/logging/logger";
import { migrations, runMigrations } from "./index";
import { initialSql } from "./0001-initial";

const logger: Logger = createLogger([], "error");

interface FakeDatabase extends Database {
  executed: string[];
  applied: Set<string>;
}

function fakeDatabase(initiallyApplied: string[] = []): FakeDatabase {
  const applied = new Set(initiallyApplied);
  const executed: string[] = [];
  return {
    executed,
    applied,
    async query<T>(text: string): Promise<T[]> {
      if (text.includes("FROM schema_migrations")) {
        return [...applied].map((name) => ({ name })) as T[];
      }
      return [] as T[];
    },
    async execute(text: string, params?: readonly unknown[]): Promise<number> {
      executed.push(text);
      if (text.includes("INSERT INTO schema_migrations") && params?.[0] !== undefined) {
        applied.add(String(params[0]));
      }
      return 1;
    },
    async ping(): Promise<boolean> {
      return true;
    },
    async close(): Promise<void> {},
  };
}

describe("migrations", () => {
  it("registers the initial migration with its SQL", () => {
    expect(migrations.map((migration) => migration.name)).toEqual(["0001-initial"]);
    expect(migrations[0]?.up).toBe(initialSql);
    expect(new Set(migrations.map((migration) => migration.name)).size).toBe(migrations.length);
  });

  it("creates the tracking table and applies pending migrations once", async () => {
    const database = fakeDatabase();
    await runMigrations(database, logger);
    expect(database.executed).toHaveLength(3);
    expect(database.executed[0]).toContain("CREATE TABLE IF NOT EXISTS schema_migrations");
    expect(database.executed[1]).toBe(initialSql);
    expect(database.executed[2]).toContain("INSERT INTO schema_migrations");
    expect(database.applied.has("0001-initial")).toBe(true);
  });

  it("is idempotent: already applied migrations are skipped", async () => {
    const database = fakeDatabase(["0001-initial"]);
    await runMigrations(database, logger);
    expect(database.executed).toHaveLength(1);
    expect(database.executed[0]).toContain("CREATE TABLE IF NOT EXISTS schema_migrations");
    expect(database.executed.some((sql) => sql === initialSql)).toBe(false);
  });

  it("applies nothing new when run a second time", async () => {
    const database = fakeDatabase();
    await runMigrations(database, logger);
    const firstRunCount = database.executed.length;
    await runMigrations(database, logger);
    expect(database.executed).toHaveLength(firstRunCount + 1);
    expect(database.executed.at(-1)).toContain("CREATE TABLE IF NOT EXISTS schema_migrations");
    expect(database.executed.filter((sql) => sql === initialSql)).toHaveLength(1);
  });

  it("reports completion through the logger", async () => {
    const lines: string[] = [];
    const log = {
      debug: vi.fn(),
      info: (message: string) => lines.push(message),
      warn: (message: string) => lines.push(message),
      error: (message: string) => lines.push(message),
    } as unknown as Logger;
    await runMigrations(fakeDatabase(), log);
    expect(lines.join("\n")).toContain("Database migrations are up to date.");
  });
});
