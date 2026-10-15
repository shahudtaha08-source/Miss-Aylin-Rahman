import { Pool } from "pg";
import type { Logger } from "../../app/logging/logger";

export interface Database {
  query<T = Record<string, unknown>>(text: string, params?: readonly unknown[]): Promise<T[]>;
  execute(text: string, params?: readonly unknown[]): Promise<number>;
  ping(): Promise<boolean>;
  close(): Promise<void>;
}

export class PgDatabase implements Database {
  private readonly pool: Pool;
  private closed = false;

  constructor(url: string, max: number, logger: Logger) {
    const isLocal = /localhost|127\.0\.0\.1/.test(url);
    const poolConfig: ConstructorParameters<typeof Pool>[0] = { connectionString: url, max };
    if (!isLocal) {
      poolConfig.ssl = { rejectUnauthorized: false };
    }
    this.pool = new Pool(poolConfig);
    this.pool.on("error", (error) => {
      logger.error("PostgreSQL pool error", { message: error.message });
    });
  }

  async query<T = Record<string, unknown>>(
    text: string,
    params?: readonly unknown[],
  ): Promise<T[]> {
    const result = await this.pool.query(text, params as unknown[] as never[]);
    return result.rows as T[];
  }

  async execute(text: string, params?: readonly unknown[]): Promise<number> {
    const result = await this.pool.query(text, params as unknown[] as never[]);
    return result.rowCount ?? 0;
  }

  async ping(): Promise<boolean> {
    try {
      await this.pool.query("SELECT 1");
      return true;
    } catch {
      return false;
    }
  }

  async close(): Promise<void> {
    if (this.closed) return;
    this.closed = true;
    await this.pool.end();
  }
}