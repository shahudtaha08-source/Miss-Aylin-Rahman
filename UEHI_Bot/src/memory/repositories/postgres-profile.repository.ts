import type { Database } from "../../database/client/database";
import { DataStoreError } from "../../app/errors/app-errors";
import type { ProfilePreferences, ProfileRepository } from "./profile-repository";

interface ProfileRow {
  preferences: unknown;
}

function normalizePreferences(raw: unknown): ProfilePreferences {
  if (raw === null || typeof raw !== "object" || Array.isArray(raw)) return {};
  const preferences: ProfilePreferences = {};
  for (const [key, value] of Object.entries(raw as Record<string, unknown>)) {
    if (typeof value === "string" && value.trim().length > 0) {
      preferences[key] = value.trim();
    }
  }
  return preferences;
}

export class PostgresProfileRepository implements ProfileRepository {
  readonly backend = "postgres";

  constructor(private readonly db: Database) {}

  async get(telegramUserId: string): Promise<ProfilePreferences | null> {
    const rows = await this.db.query<ProfileRow>(
      `SELECT p.preferences FROM user_preferences p
       JOIN users u ON u.id = p.user_id
       WHERE u.telegram_id = $1`,
      [telegramUserId],
    );
    const row = rows[0];
    if (!row) return null;
    const preferences = normalizePreferences(row.preferences);
    return Object.keys(preferences).length > 0 ? preferences : null;
  }

  async set(telegramUserId: string, preferences: ProfilePreferences): Promise<void> {
    const affected = await this.db.execute(
      `INSERT INTO user_preferences (user_id, preferences)
       SELECT id, $2::jsonb FROM users WHERE telegram_id = $1
       ON CONFLICT (user_id) DO UPDATE
         SET preferences = EXCLUDED.preferences, updated_at = now()`,
      [telegramUserId, JSON.stringify(preferences)],
    );
    if (affected === 0) {
      throw new DataStoreError("Could not save the profile because the user record is missing.");
    }
  }
}
