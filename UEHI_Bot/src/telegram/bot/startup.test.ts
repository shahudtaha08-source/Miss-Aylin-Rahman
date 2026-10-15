import { describe, it, expect, vi } from "vitest";
import type { Bot, PollingOptions } from "grammy";
import { createLogger } from "../../app/logging/logger";
import {
  describeTelegramError,
  sanitizeTelegramText,
  startTelegram,
  type TelegramStatus,
} from "./startup";

const logger = createLogger([], "error");

interface FakeBotOverrides {
  init?: (signal?: AbortSignal) => Promise<unknown>;
  start?: (options?: PollingOptions) => Promise<unknown>;
  stop?: () => Promise<unknown>;
}

function fakeBot(overrides: FakeBotOverrides = {}): Bot {
  const bot = {
    init: overrides.init ?? vi.fn(async () => undefined),
    start: overrides.start ?? vi.fn((options?: PollingOptions) => {
      const result = options?.onStart?.({ username: "uehi_test_bot", is_bot: true, first_name: "UEHI" });
      if (result instanceof Promise) void result.catch(() => undefined);
      return new Promise<never>(() => undefined);
    }),
    stop: overrides.stop ?? vi.fn(async () => undefined),
  };
  return bot as unknown as Bot;
}

function hangingInit(signal?: AbortSignal): Promise<never> {
  return new Promise((_resolve, reject) => {
    signal?.addEventListener("abort", () => reject(new Error("Aborted delay")));
  });
}

describe("sanitizeTelegramText", () => {
  it("redacts bot IDs/tokens embedded in URLs", () => {
    const input = "ho: https://api.telegram.org/bot123456789:AAHfakeTokenSecretXYZ123456789abcxyzf/getMe failed!";
    const output = sanitizeTelegramText(input);
    expect(output).not.toContain("AAHfakeTokenSecretXYZ123456789abcxyzf");
    expect(output).toContain("https://api.telegram.org/bot[REDACTED]");
  });

  it("redacts bare telegram token-looking strings", () => {
    const token = "123456789:AAHfakeTokenSecretXYZ123456789abcxyzf";
    const output = sanitizeTelegramText(`unexpected: ${token}`);
    expect(output).not.toContain(token);
    expect(output).toContain("[REDACTED]");
  });

  it("leaves normal messages untouched", () => {
    const text = "Network request failed: connection refused";
    expect(sanitizeTelegramText(text)).toBe(text);
  });
});

describe("describeTelegramError", () => {
  it("reports a clear timeout message when aborted by the startup timeout", () => {
    const detail = describeTelegramError(new Error("Aborted delay"), { timedOut: true, timeoutMs: 5000 });
    expect(detail).toContain("Timed out after 5000ms");
    expect(detail).toContain("api.telegram.org");
  });

  it("describes Telegram API status errors without leaking secrets", () => {
    const error = Object.assign(new Error("whatever"), {
      error_code: 401,
      description: "Unauthorized",
    });
    const detail = describeTelegramError(error);
    expect(detail).toMatch(/401: Unauthorized/);
  });

  it("describes network failures and strips embedded tokens", () => {
    const error = Object.assign(new Error("Network request for 'getMe' failed!"), { name: "HttpError" });
    const detail = describeTelegramError(error);
    expect(detail).toContain("Could not reach the Telegram API");
    expect(detail).toContain("api.telegram.org");
  });

  it("sanitizes unknown error messages", () => {
    const token = "987654321:AAHfakeTokenSecretXYZ123456789abcxyzf";
    const detail = describeTelegramError(new Error(`fetch to bot${token}/getMe went wrong`));
    expect(detail).not.toContain(token);
  });

  it("explains an unauthorized bot token", () => {
    const error = Object.assign(new Error("401: Unauthorized"), {
      error_code: 401,
      description: "Unauthorized",
    });
    const detail = describeTelegramError(error);
    expect(detail).toMatch(/401: Unauthorized/);
    expect(detail).toContain("TELEGRAM_BOT_TOKEN");
    expect(detail).toContain("invalid or revoked");
  });

  it("explains a duplicate polling instance on 409", () => {
    const error = Object.assign(new Error("409: Conflict"), {
      error_code: 409,
      description: "Conflict: terminated by other getUpdates request",
    });
    const detail = describeTelegramError(error);
    expect(detail).toMatch(/409: Conflict/);
    expect(detail).toContain("Another instance");
    expect(detail).toContain("already polling");
  });
});

describe("startTelegram", () => {
  it("connects and starts polling on the first attempt", async () => {
    const statuses: TelegramStatus[] = [];
    const bot = fakeBot();
    const result = await startTelegram(bot, {
      logger,
      onStatus: (status) => statuses.push(status),
      connectTimeoutMs: 500,
      retryDelayMs: 10,
      pollingStartTimeoutMs: 500,
    });
    expect(result.started).toBe(true);
    expect(result.attempts).toBe(1);
    expect(statuses.at(-1)?.ok).toBe(true);
    expect(statuses.every((status) => status.detail.length > 0)).toBe(true);
  });

  it("runs the caller's onStart callback with bot info", async () => {
    const onStart = vi.fn();
    const bot = fakeBot();
    const result = await startTelegram(bot, {
      logger,
      startOptions: { onStart },
      connectTimeoutMs: 500,
      pollingStartTimeoutMs: 500,
    });
    expect(result.started).toBe(true);
    expect(onStart).toHaveBeenCalledTimes(1);
    expect(onStart.mock.calls[0]?.[0]).toMatchObject({ username: "uehi_test_bot" });
  });

  it("times out a hanging init, aborts the attempt, and retries", async () => {
    let attempts = 0;
    const signals: AbortSignal[] = [];
    const bot = fakeBot({
      init: async (signal?: AbortSignal) => {
        attempts += 1;
        if (signal !== undefined) signals.push(signal);
        if (attempts === 1) await hangingInit(signal);
      },
    });
    const result = await startTelegram(bot, {
      logger,
      connectTimeoutMs: 100,
      retryDelayMs: 10,
      pollingStartTimeoutMs: 500,
    });
    expect(result.started).toBe(true);
    expect(result.attempts).toBe(2);
    expect(signals).toHaveLength(2);
    expect(signals[0]?.aborted).toBe(true);
  });

  it("keeps reporting not connected and stops cleanly when shutting down", async () => {
    const statuses: TelegramStatus[] = [];
    let shuttingDown = false;
    const timer = setTimeout(() => {
      shuttingDown = true;
    }, 300);
    const bot = fakeBot({ init: (signal?: AbortSignal) => hangingInit(signal) });
    const result = await startTelegram(bot, {
      logger,
      isShuttingDown: () => shuttingDown,
      onStatus: (status) => statuses.push(status),
      connectTimeoutMs: 80,
      retryDelayMs: 10,
    });
    clearTimeout(timer);
    expect(result.started).toBe(false);
    expect(result.detail).toContain("shutting down");
    expect(statuses.every((status) => !status.ok)).toBe(true);
  });

  it("times out when long polling never starts", async () => {
    const statuses: TelegramStatus[] = [];
    let shuttingDown = false;
    const timer = setTimeout(() => {
      shuttingDown = true;
    }, 200);
    const bot = fakeBot({
      start: vi.fn(() => new Promise<never>(() => undefined)),
    });
    const result = await startTelegram(bot, {
      logger,
      isShuttingDown: () => shuttingDown,
      onStatus: (status) => statuses.push(status),
      connectTimeoutMs: 200,
      retryDelayMs: 10,
      pollingStartTimeoutMs: 80,
    });
    clearTimeout(timer);
    expect(result.started).toBe(false);
    expect(statuses.some((status) => status.detail.includes("did not start within 80ms"))).toBe(true);
    expect(bot.stop).toHaveBeenCalled();
  });

  it("reports a clear failure when polling start rejects", async () => {
    const statuses: TelegramStatus[] = [];
    let shuttingDown = false;
    const timer = setTimeout(() => {
      shuttingDown = true;
    }, 200);
    const stop = vi.fn(async () => undefined);
    const bot = {
      init: vi.fn(async () => undefined),
      start: vi.fn(() =>
        Promise.reject(Object.assign(new Error("Network request for 'deleteWebhook' failed!"), { name: "HttpError" })),
      ),
      stop,
    } as unknown as Bot;
    const result = await startTelegram(bot, {
      logger,
      isShuttingDown: () => shuttingDown,
      onStatus: (status) => statuses.push(status),
      connectTimeoutMs: 200,
      retryDelayMs: 10,
      pollingStartTimeoutMs: 200,
    });
    clearTimeout(timer);
    expect(result.started).toBe(false);
    expect(statuses.some((status) => status.detail.includes("Could not reach the Telegram API"))).toBe(true);
    expect(stop).toHaveBeenCalled();
  });

  it("keeps polling alive by restarting after an unexpected stop", async () => {
    const statuses: TelegramStatus[] = [];
    let shuttingDown = false;
    let starts = 0;
    let failFirstPolling!: (error: unknown) => void;
    const bot = {
      init: vi.fn(async () => undefined),
      start: vi.fn((options?: PollingOptions) => {
        starts += 1;
        const attempt = starts;
        void Promise.resolve(
          options?.onStart?.({ username: "uehi_test_bot", is_bot: true, first_name: "UEHI" }),
        ).catch(() => undefined);
        if (attempt === 1) {
          return new Promise<void>((_resolve, reject) => {
            failFirstPolling = reject;
          });
        }
        return new Promise<void>(() => undefined);
      }),
      stop: vi.fn(async () => undefined),
    } as unknown as Bot;

    try {
      const result = await startTelegram(bot, {
        logger,
        isShuttingDown: () => shuttingDown,
        onStatus: (status) => statuses.push(status),
        connectTimeoutMs: 500,
        retryDelayMs: 5,
        pollingStartTimeoutMs: 500,
      });
      expect(result.started).toBe(true);

      failFirstPolling(
        Object.assign(new Error("Network request for 'getMe' failed!"), { name: "HttpError" }),
      );

      await vi.waitFor(
        () => {
          expect(starts).toBe(2);
        },
        { timeout: 3000, interval: 10 },
      );
      expect(statuses.some((status) => status.detail.includes("Long polling stopped"))).toBe(true);
      expect(statuses.at(-1)?.ok).toBe(true);
      expect(statuses.at(-1)?.detail).toContain("running");
    } finally {
      shuttingDown = true;
    }
  });

  it("does not restart polling while shutting down", async () => {
    const statuses: TelegramStatus[] = [];
    let shuttingDown = false;
    let starts = 0;
    let failPolling!: (error: unknown) => void;
    const bot = {
      init: vi.fn(async () => undefined),
      start: vi.fn((options?: PollingOptions) => {
        starts += 1;
        void Promise.resolve(
          options?.onStart?.({ username: "uehi_test_bot", is_bot: true, first_name: "UEHI" }),
        ).catch(() => undefined);
        return new Promise<void>((_resolve, reject) => {
          failPolling = reject;
        });
      }),
      stop: vi.fn(async () => undefined),
    } as unknown as Bot;

    const result = await startTelegram(bot, {
      logger,
      isShuttingDown: () => shuttingDown,
      onStatus: (status) => statuses.push(status),
      connectTimeoutMs: 500,
      retryDelayMs: 5,
      pollingStartTimeoutMs: 500,
    });
    expect(result.started).toBe(true);

    shuttingDown = true;
    failPolling(Object.assign(new Error("Network request for 'getMe' failed!"), { name: "HttpError" }));
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(starts).toBe(1);
    expect(statuses.some((status) => status.detail.includes("Long polling stopped"))).toBe(false);
  });
});