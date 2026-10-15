import type { Database } from "../database/client/database";
import type { Logger } from "../app/logging/logger";
import type { ComponentHealth, HealthService } from "./health";

export const DATABASE_PROBE_INTERVAL_MS = 30_000;

export async function probeDatabase(
  database: Database,
  backendName: string,
): Promise<ComponentHealth> {
  try {
    const reachable = await database.ping();
    return { ok: reachable, detail: `${backendName} (${reachable ? "reachable" : "unreachable"})` };
  } catch {
    return { ok: false, detail: `${backendName} (unreachable)` };
  }
}

export interface DatabaseProbeOptions {
  database: Database;
  health: HealthService;
  logger: Logger;
  backendName: string;
  intervalMs?: number;
}

export function startDatabaseProbe(options: DatabaseProbeOptions): () => void {
  const { database, health, logger, backendName } = options;
  const intervalMs = options.intervalMs ?? DATABASE_PROBE_INTERVAL_MS;

  const run = (): void => {
    void probeDatabase(database, backendName).then(
      (component) => {
        health.report("database", component);
        if (!component.ok) {
          logger.warn("Database health check failed", { detail: component.detail });
        }
      },
      (error: unknown) => {
        logger.warn("Database health check errored", {
          error: error instanceof Error ? error.message : String(error),
        });
      },
    );
  };

  run();
  const timer = setInterval(run, intervalMs);
  timer.unref?.();

  return () => clearInterval(timer);
}
