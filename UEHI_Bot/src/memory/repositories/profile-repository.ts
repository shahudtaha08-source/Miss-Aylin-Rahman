export type ProfilePreferences = Record<string, string>;

export interface ProfileRepository {
  readonly backend: string;
  get(telegramUserId: string): Promise<ProfilePreferences | null>;
  set(telegramUserId: string, preferences: ProfilePreferences): Promise<void>;
}
