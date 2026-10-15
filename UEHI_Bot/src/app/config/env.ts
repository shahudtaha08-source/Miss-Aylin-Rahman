import path from "node:path";
import dotenv from "dotenv";
import { ConfigurationError } from "../errors/app-errors";

dotenv.config({ path: path.resolve(process.cwd(), ".env"), quiet: true });

export type NodeEnv = "development" | "production" | "test";

export interface EnvConfig {
  telegramBotToken: string;
  openRouterApiKey: string | undefined;
  openRouterModel: string | undefined;
  openRouterMaxTokens: number | undefined;
  openRouterTimeoutMs: number;
  databaseUrl: string | undefined;
  databaseMaxConnections: number;
  nodeEnv: NodeEnv;
  port: number | undefined;
  contextMaxMessages: number;
  autoMigrate: boolean;
}

export interface ConfigResult {
  config: EnvConfig;
  missingOptional: string[];
}

const OPTIONAL_VARS = [
  "OPENROUTER_API_KEY",
  "OPENROUTER_MODEL",
  "OPENROUTER_MAX_TOKENS",
  "DATABASE_URL",
  "NODE_ENV",
  "PORT",
] as const;

function read(name: string): string | undefined {
  const value = process.env[name];
  return value !== undefined && value.trim().length > 0 ? value.trim() : undefined;
}

function requireString(name: string): string {
  const value = read(name);
  if (value === undefined) {
    throw new ConfigurationError(
      `Missing required environment variable: ${name}. Check your .env file.`,
    );
  }
  return value;
}

function readInt(name: string, fallback: number): number {
  const value = read(name);
  if (value === undefined) return fallback;
  const parsed = Number.parseInt(value, 10);
  if (!Number.isSafeInteger(parsed) || parsed <= 0) {
    throw new ConfigurationError(`${name} must be a positive integer (got "${value}").`);
  }
  return parsed;
}

function readBool(name: string, fallback: boolean): boolean {
  const value = read(name);
  if (value === undefined) return fallback;
  if (value === "true" || value === "1") return true;
  if (value === "false" || value === "0") return false;
  throw new ConfigurationError(`${name} must be "true" or "false" (got "${value}").`);
}

function readOptionalInt(name: string): number | undefined {
  const value = read(name);
  if (value === undefined) return undefined;
  const parsed = Number.parseInt(value, 10);
  if (!Number.isSafeInteger(parsed) || parsed <= 0) {
    throw new ConfigurationError(`${name} must be a positive integer (got "${value}").`);
  }
  return parsed;
}

export function loadEnv(): ConfigResult {
  const missingOptional: string[] = [];
  for (const name of OPTIONAL_VARS) {
    if (read(name) === undefined) missingOptional.push(name);
  }

  const token = requireString("TELEGRAM_BOT_TOKEN");
  if (token.length < 32) {
    throw new ConfigurationError(
      "TELEGRAM_BOT_TOKEN looks invalid (shorter than 32 characters).",
    );
  }
  if (token.includes(":")) {
    const [prefix] = token.split(":");
    if (prefix && prefix.length > 0 && !/^\d+$/.test(prefix)) {
      throw new ConfigurationError("TELEGRAM_BOT_TOKEN looks invalid. Copy it exactly from @BotFather.");
    }
  }

  const rawNodeEnv = read("NODE_ENV") ?? "development";
  if (!["development", "production", "test"].includes(rawNodeEnv)) {
    throw new ConfigurationError(`Invalid NODE_ENV "${rawNodeEnv}". Use development, production or test.`);
  }

  return {
    config: {
      telegramBotToken: token,
      openRouterApiKey: read("OPENROUTER_API_KEY"),
      openRouterModel: read("OPENROUTER_MODEL"),
      openRouterMaxTokens: readOptionalInt("OPENROUTER_MAX_TOKENS"),
      openRouterTimeoutMs: readInt("OPENROUTER_TIMEOUT_MS", 60_000),
      databaseUrl: read("DATABASE_URL"),
      databaseMaxConnections: readInt("DATABASE_MAX_CONNECTIONS", 10),
      nodeEnv: rawNodeEnv as NodeEnv,
      port: readOptionalInt("PORT"),
      contextMaxMessages: readInt("CONTEXT_MAX_MESSAGES", 40),
      autoMigrate: readBool("AUTO_MIGRATE", false),
    },
    missingOptional,
  };
}