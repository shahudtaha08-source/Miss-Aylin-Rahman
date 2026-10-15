import { InputValidationError } from "../app/errors/app-errors";
import type { ProfilePreferences, ProfileRepository } from "./repositories/profile-repository";

export const MAX_PROFILE_KEYS = 16;
export const MAX_PROFILE_KEY_LENGTH = 25;
export const MAX_PROFILE_VALUE_LENGTH = 200;

const KEY_PATTERN = /^[a-z][a-z0-9_-]*$/;

const SENSITIVE_KEYS = new Set([
  "age",
  "address",
  "birthday",
  "birth",
  "dob",
  "email",
  "ethnicity",
  "gender",
  "health",
  "diagnosis",
  "income",
  "location",
  "marital_status",
  "medical",
  "nationality",
  "phone",
  "password",
  "political",
  "politics",
  "race",
  "religion",
  "salary",
  "sex",
  "sexual_orientation",
  "ssn",
  "telephone",
]);

export class ProfileService {
  readonly backend: string;

  constructor(private readonly repository: ProfileRepository) {
    this.backend = repository.backend;
  }

  async get(telegramUserId: string): Promise<ProfilePreferences> {
    return (await this.repository.get(telegramUserId)) ?? {};
  }

  async set(telegramUserId: string, key: string, value: string): Promise<ProfilePreferences> {
    const normalizedKey = validateKey(key);
    const normalizedValue = validateValue(value);
    const current = await this.get(telegramUserId);
    if (
      current[normalizedKey] === undefined &&
      Object.keys(current).length >= MAX_PROFILE_KEYS
    ) {
      throw new InputValidationError(
        `You already have ${MAX_PROFILE_KEYS} profile details. Remove one with "/profile unset ${normalizedKey}" first.`,
      );
    }
    const next: ProfilePreferences = { ...current, [normalizedKey]: normalizedValue };
    await this.repository.set(telegramUserId, next);
    return next;
  }

  async remove(telegramUserId: string, key: string): Promise<boolean> {
    const normalizedKey = validateKey(key);
    const current = await this.get(telegramUserId);
    if (current[normalizedKey] === undefined) return false;
    delete current[normalizedKey];
    await this.repository.set(telegramUserId, current);
    return true;
  }
}

function validateKey(raw: string): string {
  const key = raw.trim().toLowerCase();
  if (key.length === 0) {
    throw new InputValidationError(
      'Tell me which detail, e.g. "/profile name Aylin" or "/profile style short answers".',
    );
  }
  if (key.length > MAX_PROFILE_KEY_LENGTH || !KEY_PATTERN.test(key)) {
    throw new InputValidationError(
      "Profile keys need to be a single lowercase word, like name, style or interests.",
    );
  }
  if (SENSITIVE_KEYS.has(key)) {
    throw new InputValidationError(
      `I would rather not store "${key}" as a profile detail. I keep profile notes to light, non-sensitive preferences — you can still just tell me in conversation.`,
    );
  }
  return key;
}

function validateValue(raw: string): string {
  const value = raw.replace(/\s+/g, " ").trim();
  if (value.length === 0) {
    throw new InputValidationError("That profile detail needs a value.");
  }
  if (value.length > MAX_PROFILE_VALUE_LENGTH) {
    throw new InputValidationError(
      `Profile values are limited to ${MAX_PROFILE_VALUE_LENGTH} characters.`,
    );
  }
  return value;
}
