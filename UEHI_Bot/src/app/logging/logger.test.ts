import { describe, it, expect, vi, afterEach } from "vitest";
import { createLogger, redactText } from "./logger";

const TELEGRAM_TOKEN = "1234567890:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw";
const OPENROUTER_KEY = "sk-or-v1-abcdef0123456789abcdef0123456789abcdef01";
const DATABASE_URL = "postgres://uehi:supersecretpw@db.internal:5432/uehi";

afterEach(() => {
  vi.restoreAllMocks();
});

function captureConsole(): string[] {
  const lines: string[] = [];
  vi.spyOn(console, "log").mockImplementation((line: unknown) => {
    lines.push(String(line));
  });
  return lines;
}

describe("redactText", () => {
  it("removes every configured secret", () => {
    const text = `token=${TELEGRAM_TOKEN} key=${OPENROUTER_KEY} url=${DATABASE_URL}`;
    const out = redactText(text, [TELEGRAM_TOKEN, OPENROUTER_KEY, DATABASE_URL]);
    expect(out).not.toContain(TELEGRAM_TOKEN);
    expect(out).not.toContain(OPENROUTER_KEY);
    expect(out).not.toContain("supersecretpw");
    expect(out).not.toContain(DATABASE_URL);
  });

  it("removes credentials embedded in any URL even when not configured", () => {
    const out = redactText("connect failed: postgres://user:pghunter@host:5432/db");
    expect(out).not.toContain("pghunter");
    expect(out).toContain("postgres://[REDACTED]@host:5432/db");
  });

  it("removes telegram bot tokens even when not configured", () => {
    const out = redactText(`url https://api.telegram.org/bot${TELEGRAM_TOKEN}/getMe`);
    expect(out).not.toContain(TELEGRAM_TOKEN);
    expect(out).toContain("[REDACTED]");
  });

  it("leaves ordinary text untouched", () => {
    const text = "Rate limit exceeded for user 6473374132";
    expect(redactText(text, [TELEGRAM_TOKEN])).toBe(text);
  });

  it("ignores empty and too-short secrets", () => {
    expect(redactText("abcdef", ["", "ab"])).toBe("abcdef");
  });
});

describe("Logger", () => {
  it("emits json lines with ts, level and msg", () => {
    const lines = captureConsole();
    const logger = createLogger([], "info");
    logger.info("hello", { userId: 1 });
    expect(lines).toHaveLength(1);
    const entry = JSON.parse(lines[0] as string) as Record<string, unknown>;
    expect(entry.level).toBe("info");
    expect(entry.msg).toBe("hello");
    expect(typeof entry.ts).toBe("string");
    expect(entry.data).toBe('{"userId":1}');
  });

  it("redacts secrets from messages and data payloads", () => {
    const lines = captureConsole();
    const logger = createLogger([TELEGRAM_TOKEN, DATABASE_URL], "info");
    logger.error("startup failed", {
      error: `connect ECONNREFUSED for ${DATABASE_URL}`,
      hint: `retry with ${TELEGRAM_TOKEN}`,
    });
    const raw = lines.join("\n");
    expect(raw).not.toContain(TELEGRAM_TOKEN);
    expect(raw).not.toContain("supersecretpw");
    expect(raw).toContain("[REDACTED]");
  });

  it("applies the minimum log level", () => {
    const lines = captureConsole();
    const logger = createLogger([], "warn");
    logger.debug("debug line");
    logger.info("info line");
    logger.warn("warn line");
    logger.error("error line");
    expect(lines).toHaveLength(2);
    expect(lines[0]).toContain("warn line");
    expect(lines[1]).toContain("error line");
  });

  it("survives unserializable data", () => {
    const lines = captureConsole();
    const logger = createLogger([], "info");
    const circular: Record<string, unknown> = {};
    circular.self = circular;
    logger.info("circular", circular);
    expect(lines[0]).toContain("circular");
  });
});
