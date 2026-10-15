import type { ProfilePreferences, ProfileRepository } from "./profile-repository";

export class InMemoryProfileRepository implements ProfileRepository {
  readonly backend = "in-memory";
  private readonly store = new Map<string, ProfilePreferences>();

  async get(telegramUserId: string): Promise<ProfilePreferences | null> {
    const stored = this.store.get(telegramUserId);
    return stored ? { ...stored } : null;
  }

  async set(telegramUserId: string, preferences: ProfilePreferences): Promise<void> {
    this.store.set(telegramUserId, { ...preferences });
  }
}
