import { describe, it, expect, afterEach, vi } from "vitest";
import { loadEnv } from "./env";
import { ConfigurationError } from "../errors/app-errors";

const VALID_TOKEN = "12345678901234567890123456789012:ABCDEFGHIJKLMNOPQRST";

afterEach(() => {
  vi.unstubAllEnvs();
});

function setEnv(entries: Record<string, string | undefined>): void {
  for (const [key, value] of Object.entries(entries)) {
    vi.stubEnv(key, value);
  }
}

describe("loadEnv", () => {
  it("throws a clear ConfigurationError when the telegram token is missing", () => {
    setEnv({ TELEGRAM_BOT_TOKEN: undefined });
    expect(() => loadEnv()).toThrow(ConfigurationError);
  });

  it("throws when the token is too short", () => {
    setEnv({ TELEGRAM_BOT_TOKEN: "short" });
    expect(() => loadEnv()).toThrow(ConfigurationError);
  });

  it("applies defaults for optional values", () => {
    setEnv({
      TELEGRAM_BOT_TOKEN: VALID_TOKEN,
      NODE_ENV: undefined,
      OPENROUTER_API_KEY: undefined,
      OPENROUTER_MODEL: undefined,
      OPENROUTER_MAX_TOKENS: undefined,
      OPENROUTER_TIMEOUT_MS: undefined,
      DATABASE_URL: undefined,
      DATABASE_MAX_CONNECTIONS: undefined,
      CONTEXT_MAX_MESSAGES: undefined,
      PORT: undefined,
      AUTO_MIGRATE: undefined,
    });
    const { config, missingOptional } = loadEnv();
    expect(config.telegramBotToken).toBe(VALID_TOKEN);
    expect(config.openRouterApiKey).toBeUndefined();
    expect(config.openRouterModel).toBeUndefined();
    expect(config.databaseUrl).toBeUndefined();
    expect(config.nodeEnv).toBe("development");
    expect(config.port).toBeUndefined();
    expect(config.contextMaxMessages).toBe(40);
    expect(config.openRouterTimeoutMs).toBe(60_000);
    expect(config.autoMigrate).toBe(false);
    expect(missingOptional).toContain("OPENROUTER_API_KEY");
    expect(missingOptional).toContain("OPENROUTER_MODEL");
    expect(missingOptional).toContain("DATABASE_URL");
  });

  it("reads explicit values", () => {
    setEnv({
      TELEGRAM_BOT_TOKEN: VALID_TOKEN,
      OPENROUTER_API_KEY: "sk-abc123",
      OPENROUTER_MODEL: "some-vendor/some-model:free",
      OPENROUTER_MAX_TOKENS: "512",
      OPENROUTER_TIMEOUT_MS: "10000",
      DATABASE_URL: "postgres://localhost:5432/uehi",
      CONTEXT_MAX_MESSAGES: "12",
      NODE_ENV: "production",
      PORT: "8080",
    });
    const { config } = loadEnv();
    expect(config.openRouterApiKey).toBe("sk-abc123");
    expect(config.openRouterModel).toBe("some-vendor/some-model:free");
    expect(config.openRouterMaxTokens).toBe(512);
    expect(config.openRouterTimeoutMs).toBe(10_000);
    expect(config.databaseUrl).toBe("postgres://localhost:5432/uehi");
    expect(config.contextMaxMessages).toBe(12);
    expect(config.nodeEnv).toBe("production");
    expect(config.port).toBe(8080);
  });

  it("rejects an invalid NODE_ENV", () => {
    setEnv({ TELEGRAM_BOT_TOKEN: VALID_TOKEN, NODE_ENV: "staging" });
    expect(() => loadEnv()).toThrow(/Invalid NODE_ENV/);
  });

  it("rejects a non-numeric PORT", () => {
    setEnv({ TELEGRAM_BOT_TOKEN: VALID_TOKEN, PORT: "not-a-port" });
    expect(() => loadEnv()).toThrow(ConfigurationError);
  });
});