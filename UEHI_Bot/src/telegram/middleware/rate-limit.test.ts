import { describe, it, expect, vi, afterEach } from "vitest";
import type { Context } from "grammy";
import { rateLimit } from "./rate-limit";
import { createLogger } from "../../app/logging/logger";

const logger = createLogger([], "error");

type Handler = (ctx: Context, next: () => Promise<void>) => Promise<void>;

function limiter(max: number, windowMs = 60_000): Handler {
  return rateLimit({ windowMs, max, logger }) as unknown as Handler;
}

function fakeContext(userId: number | undefined = 1): { ctx: Context; reply: ReturnType<typeof vi.fn> } {
  const reply = vi.fn(async (_text: string) => ({}));
  const ctx = {
    ...(userId === undefined ? {} : { from: { id: userId } }),
    reply,
  } as unknown as Context;
  return { ctx, reply };
}

afterEach(() => {
  vi.useRealTimers();
});

describe("rateLimit", () => {
  it("passes messages until the limit is exceeded", async () => {
    const handler = limiter(2);
    const { ctx, reply } = fakeContext();
    const next = vi.fn(async () => undefined);

    await handler(ctx, next);
    await handler(ctx, next);
    expect(next).toHaveBeenCalledTimes(2);
    expect(reply).not.toHaveBeenCalled();
  });

  it("blocks further messages and warns only once per window", async () => {
    const handler = limiter(2);
    const { ctx, reply } = fakeContext();
    const next = vi.fn(async () => undefined);

    for (let i = 0; i < 6; i += 1) {
      await handler(ctx, next);
    }
    expect(next).toHaveBeenCalledTimes(2);
    expect(reply).toHaveBeenCalledTimes(1);
    expect(reply.mock.calls[0]?.[0]).toContain("catch my breath");
  });

  it("keeps counters separate per user", async () => {
    const handler = limiter(1);
    const first = fakeContext(111);
    const second = fakeContext(222);
    const next = vi.fn(async () => undefined);

    await handler(first.ctx, next);
    await handler(first.ctx, next);
    await handler(second.ctx, next);
    expect(next).toHaveBeenCalledTimes(2);
    expect(first.reply).toHaveBeenCalledTimes(1);
    expect(second.reply).not.toHaveBeenCalled();
  });

  it("starts a fresh window after the window elapses", async () => {
    vi.useFakeTimers();
    const handler = limiter(1, 1000);
    const { ctx, reply } = fakeContext();
    const next = vi.fn(async () => undefined);

    await handler(ctx, next);
    await handler(ctx, next);
    expect(next).toHaveBeenCalledTimes(1);
    expect(reply).toHaveBeenCalledTimes(1);

    vi.advanceTimersByTime(1001);
    await handler(ctx, next);
    expect(next).toHaveBeenCalledTimes(2);
  });

  it("does not throw when the warning reply fails", async () => {
    const handler = limiter(0);
    const { ctx } = fakeContext();
    ctx.reply = vi.fn(async () => {
      throw new Error("network down");
    }) as unknown as Context["reply"];
    const next = vi.fn(async () => undefined);

    await expect(handler(ctx, next)).resolves.toBeUndefined();
    expect(next).not.toHaveBeenCalled();
  });

  it("passes updates without a sender through", async () => {
    const handler = limiter(1);
    const { ctx } = fakeContext(undefined);
    const next = vi.fn(async () => undefined);
    await handler(ctx, next);
    expect(next).toHaveBeenCalledTimes(1);
  });
});
