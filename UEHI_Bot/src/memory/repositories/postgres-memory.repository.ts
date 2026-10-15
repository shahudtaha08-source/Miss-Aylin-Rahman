import type { Database } from "../../database/client/database";
import { DataStoreError } from "../../app/errors/app-errors";
import type {
  CreateMemoryInput,
  MemoryRecord,
  MemoryRepository,
  UpdateMemoryInput,
} from "./memory-repository";

interface MemoryRow {
  id: string;
  content: string;
  kind: string;
  tags: string[] | null;
  created_at: Date | string;
  updated_at: Date | string;
}

const USER_ID_SUBQUERY = "(SELECT id FROM users WHERE telegram_id = $1)";

function toRecord(row: MemoryRow, userId: string): MemoryRecord {
  return {
    id: String(row.id),
    userId,
    content: row.content,
    kind: row.kind,
    tags: row.tags ?? [],
    createdAt: toIso(row.created_at),
    updatedAt: toIso(row.updated_at),
  };
}

function toIso(value: Date | string): string {
  if (value instanceof Date) return value.toISOString();
  return new Date(value).toISOString();
}

export class PostgresMemoryRepository implements MemoryRepository {
  readonly backend = "postgres";

  constructor(private readonly db: Database) {}

  async ensureUser(telegramUserId: string, displayName: string, username?: string): Promise<void> {
    await this.db.execute(
      `INSERT INTO users (telegram_id, display_name, username)
       VALUES ($1, $2, $3)
       ON CONFLICT (telegram_id) DO UPDATE
         SET display_name = EXCLUDED.display_name, username = EXCLUDED.username, updated_at = now()`,
      [telegramUserId, displayName, username ?? null],
    );
  }

  async create(userId: string, input: CreateMemoryInput): Promise<MemoryRecord> {
    const rows = await this.db.query<MemoryRow>(
      `INSERT INTO memories (user_id, content, kind, tags)
       VALUES (${USER_ID_SUBQUERY}, $2, $3, $4)
       RETURNING id, content, kind, tags, created_at, updated_at`,
      [userId, input.content, input.kind ?? "fact", input.tags ?? []],
    );
    const row = rows[0];
    if (!row) {
      throw new DataStoreError("Failed to create memory: user was not initialized.");
    }
    return toRecord(row, userId);
  }

  async findById(userId: string, id: string): Promise<MemoryRecord | null> {
    const rows = await this.db.query<MemoryRow>(
      `SELECT id, content, kind, tags, created_at, updated_at FROM memories
       WHERE user_id = ${USER_ID_SUBQUERY} AND id = $2`,
      [userId, id],
    );
    const row = rows[0];
    return row ? toRecord(row, userId) : null;
  }

  async list(userId: string): Promise<MemoryRecord[]> {
    const rows = await this.db.query<MemoryRow>(
      `SELECT id, content, kind, tags, created_at, updated_at FROM memories
       WHERE user_id = ${USER_ID_SUBQUERY}
       ORDER BY updated_at DESC`,
      [userId],
    );
    return rows.map((row) => toRecord(row, userId));
  }

  async search(userId: string, query: string, limit: number): Promise<MemoryRecord[]> {
    const pattern = `%${query.trim()}%`;
    const rows = await this.db.query<MemoryRow>(
      `SELECT id, content, kind, tags, created_at, updated_at FROM memories
       WHERE user_id = ${USER_ID_SUBQUERY}
         AND (content ILIKE $2 OR EXISTS (SELECT 1 FROM unnest(tags) AS t WHERE t ILIKE $2))
       ORDER BY updated_at DESC
       LIMIT $3`,
      [userId, pattern, limit],
    );
    return rows.map((row) => toRecord(row, userId));
  }

  async update(userId: string, id: string, patch: UpdateMemoryInput): Promise<MemoryRecord | null> {
    const rows = await this.db.query<MemoryRow>(
      `UPDATE memories
       SET content = COALESCE($3, content),
           kind = COALESCE($4, kind),
           tags = COALESCE($5, tags),
           updated_at = now()
       WHERE id = $2 AND user_id = ${USER_ID_SUBQUERY}
       RETURNING id, content, kind, tags, created_at, updated_at`,
      [userId, id, patch.content ?? null, patch.kind ?? null, patch.tags ?? null],
    );
    const row = rows[0];
    return row ? toRecord(row, userId) : null;
  }

  async delete(userId: string, id: string): Promise<boolean> {
    const affected = await this.db.execute(
      `DELETE FROM memories WHERE id = $2 AND user_id = ${USER_ID_SUBQUERY}`,
      [userId, id],
    );
    return affected > 0;
  }

  async clear(userId: string): Promise<number> {
    return this.db.execute(`DELETE FROM memories WHERE user_id = ${USER_ID_SUBQUERY}`, [userId]);
  }
}