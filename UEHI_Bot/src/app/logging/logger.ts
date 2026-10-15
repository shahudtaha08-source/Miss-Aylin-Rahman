export type LogLevel = "debug" | "info" | "warn" | "error";

const LEVEL_PRIORITY: Record<LogLevel, number> = {
  debug: 10,
  info: 20,
  warn: 30,
  error: 40,
};

const TELEGRAM_TOKEN_PATTERN = /\d{5,15}:[A-Za-z0-9_-]{20,}/g;
const URL_CREDENTIALS_PATTERN = /([a-z][a-z0-9+.-]*:\/\/)[^\s/@]+:[^\s/@]+@/gi;

export function redactText(text: string, secrets: readonly string[] = []): string {
  let out = text;
  for (const secret of secrets) {
    if (secret && secret.length >= 4) {
      out = out.split(secret).join("[REDACTED]");
    }
  }
  return out
    .replace(URL_CREDENTIALS_PATTERN, "$1[REDACTED]@")
    .replace(TELEGRAM_TOKEN_PATTERN, "[REDACTED]");
}

export class Logger {
  constructor(
    private readonly secrets: readonly string[],
    private readonly minLevel: LogLevel = "info",
  ) {}

  private redact(value: string): string {
    return redactText(value, this.secrets);
  }

  private write(level: LogLevel, message: string, data?: unknown): void {
    if (LEVEL_PRIORITY[level] < LEVEL_PRIORITY[this.minLevel]) return;
    const safeMessage = this.redact(message);
    const safeData = data === undefined ? undefined : this.redact(safeSerialize(data));
    const entry: Record<string, unknown> = { ts: new Date().toISOString(), level, msg: safeMessage };
    if (safeData !== undefined) entry.data = safeData;
    // eslint-disable-next-line no-console
    console.log(JSON.stringify(entry));
  }

  debug(message: string, data?: unknown): void {
    this.write("debug", message, data);
  }

  info(message: string, data?: unknown): void {
    this.write("info", message, data);
  }

  warn(message: string, data?: unknown): void {
    this.write("warn", message, data);
  }

  error(message: string, data?: unknown): void {
    this.write("error", message, data);
  }
}

function safeSerialize(data: unknown): string {
  try {
    return JSON.stringify(data);
  } catch {
    return String(data);
  }
}

export function createLogger(secrets: string[], minLevel: LogLevel = "info"): Logger {
  return new Logger(secrets, minLevel);
}