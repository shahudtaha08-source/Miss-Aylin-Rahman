import { describe, it, expect, vi, afterEach } from "vitest";
import type { Database } from "../database/client/database";
import { createLogger } from "../app/logging/logger";
import { HealthService } from "./health";
import { probeDatabase, startDatabaseProbe } from "./database-probe";

const logger = createLogger([], "error");

afterEach(() => {
  vi.useRealTimers();
});

function fakeDatabase(reachable: boolean): Database {
  return {
    query: vi.fn(async () => []),
    execute: vi.fn(async () => 0),
    ping: vi.fn(async () => reachable),
    close: vi.fn(async () => undefined),
  };
}

describe("probeDatabase", () => {
  it("reports a reachable database without exposing connection details", async () => {
    const component = await probeDatabase(fakeDatabase(true), "postgres");
    expect(component).toEqual({ ok: true, detail: "postgres (reachable)" });
  });

  it("reports an unreachable database without leaking the connection string", async () => {
    const component = await probeDatabase(fakeDatabase(false), "postgres");
    expect(component.ok).toBe(false);
    expect(component.detail).toBe("postgres (unreachable)");
  });

  it("never throws when the ping itself fails", async () => {
    const database: Database = {
      query: async () => [],
      execute: async () => 0,
      ping: async () => {
        throw new Error("postgres://user:password@host/db boom");
      },
      close: async () => undefined,
    };
    const component = await probeDatabase(database, "postgres");
    expect(component.ok).toBe(false);
    expect(component.detail).not.toContain("password");
    expect(component.detail).not.toContain("postgres://");
  });
});

describe("startDatabaseProbe", () => {
  it("checks the database immediately and refreshes health on an interval", async () => {
    vi.useFakeTimers();
    const health = new HealthService();
    health.report("database", { ok: true, detail: "stale" });
    const stop = startDatabaseProbe({
      database: fakeDatabase(false),
      health,
      logger,
      backendName: "postgres",
      intervalMs: 1000,
    });
    await vi.advanceTimersByTimeAsync(0);
    expect(health.status().components.database).toEqual({ ok: false, detail: "postgres (unreachable)" });
    await vi.advanceTimersByTimeAsync(1000);
    expect(health.status().components.database?.ok).toBe(false);
    stop();
    vi.useRealTimers();
  });

  it("stops checking after the returned stop function is called", async () => {
    vi.useFakeTimers();
    const database = fakeDatabase(true);
    const health = new HealthService();
    const stop = startDatabaseProbe({
      database,
      health,
      logger,
      backendName: "postgres",
      intervalMs: 1000,
    });
    await vi.advanceTimersByTimeAsync(0);
    const callsAfterStart = database.ping.mock.calls.length;
    stop();
    await vi.advanceTimersByTimeAsync(5000);
    expect(database.ping.mock.calls.length).toBe(callsAfterStart);
  });

  it("keeps running when the database check rejects", async () => {
    vi.useFakeTimers();
    const health = new HealthService();
    const database: Database = {
      query: async () => [],
      execute: async () => 0,
      ping: async () => Promise.reject(new Error("pool closed")),
      close: async () => undefined,
    };
    const stop = startDatabaseProbe({ database, health, logger, backendName: "postgres", intervalMs: 1000 });
    await vi.advanceTimersByTimeAsync(0);
    expect(health.status().components.database?.ok).toBe(false);
    stop();
  });
});
