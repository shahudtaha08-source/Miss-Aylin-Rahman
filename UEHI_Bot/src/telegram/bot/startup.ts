import type { Bot, PollingOptions } from "grammy";
import type { Logger } from "../../app/logging/logger";

export const TELEGRAM_CONNECT_TIMEOUT_MS = 15_000;
export const TELEGRAM_CONNECT_RETRY_DELAY_MS = 30_000;
export const TELEGRAM_POLLING_START_TIMEOUT_MS = 15_000;
export const TELEGRAM_STOP_TIMEOUT_MS = 5_000;

export interface TelegramStatus {
  ok: boolean;
  detail: string;
}

export interface TelegramStartupOptions {
  logger: Logger;
  isShuttingDown?: () => boolean;
  onStatus?: (status: TelegramStatus) => void;
  startOptions?: PollingOptions;
  connectTimeoutMs?: number;
  retryDelayMs?: number;
  pollingStartTimeoutMs?: number;
  stopTimeoutMs?: number;
}

export interface TelegramStartupResult {
  started: boolean;
  detail: string;
  attempts: number;
}

interface ConnectOutcome {
  connected: boolean;
  detail: string;
}

interface PollingOutcome {
  started: boolean;
  detail: string;
  completion?: Promise<PollingOutcome>;
}

export function sanitizeTelegramText(text: string): string {
  return text
    .replace(/https?:\/\/api\.telegram\.org\/bot[^\s'"`)]*/gi, "https://api.telegram.org/bot[REDACTED]")
    .replace(/\d{5,15}:[A-Za-z0-9_-]{20,}/g, "[REDACTED]");
}

export function describeTelegramError(
  error: unknown,
  context?: { timedOut?: boolean; timeoutMs?: number },
): string {
  if (context?.timedOut) {
    const timeoutMs = context.timeoutMs ?? TELEGRAM_CONNECT_TIMEOUT_MS;
    return (
      `Timed out after ${timeoutMs}ms waiting for the Telegram API at api.telegram.org. ` +
      "Outbound HTTPS to Telegram is blocked or unreachable from this machine."
    );
  }
  const candidate = error as { name?: string; message?: string; error_code?: number; description?: string } | null;
  if (typeof candidate?.error_code === "number") {
    const description = candidate.description ?? "unknown error";
    const base = `Telegram API rejected the request (${candidate.error_code}: ${sanitizeTelegramText(description)}).`;
    if (candidate.error_code === 401) {
      return `${base} The bot token is invalid or revoked - check TELEGRAM_BOT_TOKEN.`;
    }
    if (candidate.error_code === 409) {
      return (
        `${base} Another instance of this bot is already polling with this token. ` +
        "Stop the other instance (and any second deployment) before starting this one."
      );
    }
    return base;
  }
  const message = candidate?.message ?? String(error);
  if (candidate?.name === "AbortError" || /aborted/i.test(message)) {
    return "The Telegram connection attempt was cancelled.";
  }
  if (/Network request for '(\w+)' failed/i.test(message)) {
    return (
      `Could not reach the Telegram API (api.telegram.org): ${sanitizeTelegramText(message)}. ` +
      "Check outbound HTTPS access to api.telegram.org."
    );
  }
  return sanitizeTelegramText(message);
}

async function interruptibleSleep(ms: number, isShuttingDown: () => boolean): Promise<void> {
  const step = Math.min(250, ms);
  let waited = 0;
  while (waited < ms) {
    if (isShuttingDown()) return;
    await new Promise<void>((resolve) => setTimeout(resolve, step));
    waited += step;
  }
}

async function attemptConnect(bot: Pick<Bot, "init">, timeoutMs: number): Promise<ConnectOutcome> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    await bot.init(controller.signal as Parameters<Bot["init"]>[0]);
    return { connected: true, detail: "Connected to the Telegram API." };
  } catch (error) {
    return {
      connected: false,
      detail: describeTelegramError(error, { timedOut: controller.signal.aborted, timeoutMs }),
    };
  } finally {
    clearTimeout(timer);
  }
}

export async function stopTelegram(
  bot: Pick<Bot, "stop">,
  timeoutMs: number = TELEGRAM_STOP_TIMEOUT_MS,
  logger?: Logger,
): Promise<void> {
  let timer: NodeJS.Timeout | undefined;
  const timeout = new Promise<void>((resolve) => {
    timer = setTimeout(resolve, timeoutMs);
  });
  try {
    await Promise.race([bot.stop(), timeout]);
  } catch (error) {
    logger?.warn("Telegram shutdown step failed", { error: describeTelegramError(error) });
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

async function attemptPollingStart(
  bot: Pick<Bot, "start" | "stop">,
  timeoutMs: number,
  stopTimeoutMs: number,
  startOptions: PollingOptions | undefined,
): Promise<PollingOutcome> {
  let markStarted!: () => void;
  const started = new Promise<void>((resolve) => {
    markStarted = resolve;
  });

  let timer: NodeJS.Timeout | undefined;
  const timeoutOutcome = new Promise<PollingOutcome>((resolve) => {
    timer = setTimeout(() => {
      resolve({
        started: false,
        detail: `Telegram long polling did not start within ${timeoutMs}ms (api.telegram.org unreachable or very slow).`,
      });
    }, timeoutMs);
  });

  const startPromise = bot.start({
    ...startOptions,
    onStart: async (botInfo) => {
      await startOptions?.onStart?.(botInfo);
      markStarted();
    },
  });

  const completion = new Promise<PollingOutcome>((resolve) => {
    void startPromise
      .then(() => resolve({ started: false, detail: "Telegram long polling stopped." }))
      .catch((error: unknown) => resolve({ started: false, detail: describeTelegramError(error) }));
  });

  try {
    const outcome = await Promise.race([
      started.then<PollingOutcome>(() => ({
        started: true,
        detail: "Telegram long polling is running.",
        completion,
      })),
      completion.then((stopped) => ({
        started: false,
        detail:
          stopped.detail === "Telegram long polling stopped."
            ? "Telegram long polling stopped before it finished starting."
            : stopped.detail,
      })),
      timeoutOutcome,
    ]);
    if (!outcome.started) {
      await stopTelegram(bot, stopTimeoutMs);
      return outcome;
    }
    return { ...outcome, completion };
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

export async function startTelegram(bot: Bot, options: TelegramStartupOptions): Promise<TelegramStartupResult> {
  const { logger } = options;
  const isShuttingDown = options.isShuttingDown ?? (() => false);
  const onStatus = options.onStatus ?? (() => undefined);
  const connectTimeoutMs = options.connectTimeoutMs ?? TELEGRAM_CONNECT_TIMEOUT_MS;
  const retryDelayMs = options.retryDelayMs ?? TELEGRAM_CONNECT_RETRY_DELAY_MS;
  const pollingStartTimeoutMs = options.pollingStartTimeoutMs ?? TELEGRAM_POLLING_START_TIMEOUT_MS;
  const stopTimeoutMs = options.stopTimeoutMs ?? TELEGRAM_STOP_TIMEOUT_MS;

  let attempts = 0;
  onStatus({
    ok: false,
    detail: `Connecting to api.telegram.org (timeout ${connectTimeoutMs}ms).`,
  });

  let connected = false;
  while (!isShuttingDown()) {
    attempts += 1;
    const outcome = await attemptConnect(bot, connectTimeoutMs);
    if (outcome.connected) {
      connected = true;
      break;
    }
    if (attempts === 1) {
      logger.error("Telegram connection failed", { attempt: attempts, error: outcome.detail });
    } else {
      logger.warn("Telegram connection retry failed", { attempt: attempts, error: outcome.detail });
    }
    onStatus({ ok: false, detail: `Not connected (attempt ${attempts}): ${outcome.detail}` });
    await interruptibleSleep(retryDelayMs, isShuttingDown);
  }

  if (!connected) {
    const detail = "Telegram startup cancelled because the application is shutting down.";
    onStatus({ ok: false, detail });
    return { started: false, detail, attempts };
  }

  logger.info("Telegram API reachable", { attempts });

  const reportPollingStopped = (detail: string): void => {
    logger.error("Telegram long polling stopped unexpectedly", { error: detail });
    onStatus({ ok: false, detail: `Long polling stopped: ${detail}` });
  };

  const supervise = (completion: Promise<PollingOutcome>): void => {
    void (async () => {
      try {
        let stopped = await completion;
        while (!isShuttingDown()) {
          reportPollingStopped(stopped.detail);
          await interruptibleSleep(retryDelayMs, isShuttingDown);
          if (isShuttingDown()) return;
          attempts += 1;
          const retry = await attemptPollingStart(
            bot,
            pollingStartTimeoutMs,
            stopTimeoutMs,
            options.startOptions,
          );
          if (retry.started) {
            logger.info("Telegram long polling restarted", { attempt: attempts });
            onStatus({ ok: true, detail: retry.detail });
            stopped = retry.completion ? await retry.completion : retry;
            continue;
          }
          logger.error("Telegram long polling failed to restart", {
            attempt: attempts,
            error: retry.detail,
          });
          onStatus({ ok: false, detail: `Not polling (attempt ${attempts}): ${retry.detail}` });
          stopped = retry;
        }
      } catch (error) {
        logger.error("Telegram polling supervisor stopped", {
          error: describeTelegramError(error),
        });
      }
    })();
  };

  while (!isShuttingDown()) {
    const outcome = await attemptPollingStart(
      bot,
      pollingStartTimeoutMs,
      stopTimeoutMs,
      options.startOptions,
    );
    if (outcome.started) {
      onStatus({ ok: true, detail: outcome.detail });
      if (outcome.completion) supervise(outcome.completion);
      return { started: true, detail: outcome.detail, attempts };
    }
    logger.error("Telegram long polling failed to start", { attempt: attempts, error: outcome.detail });
    onStatus({ ok: false, detail: `Not polling (attempt ${attempts}): ${outcome.detail}` });
    await interruptibleSleep(retryDelayMs, isShuttingDown);
  }

  const detail = "Telegram startup cancelled because the application is shutting down.";
  onStatus({ ok: false, detail });
  return { started: false, detail, attempts };
}
