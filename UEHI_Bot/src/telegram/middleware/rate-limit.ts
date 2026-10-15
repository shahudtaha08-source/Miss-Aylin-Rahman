import type { Middleware, Context } from "grammy";
import type { Logger } from "../../app/logging/logger";

interface Bucket {
  count: number;
  resetAt: number;
}

export interface RateLimitOptions {
  windowMs: number;
  max: number;
  logger: Logger;
}

const SOFT_LIMIT_REPLY =
  "I got a burst of messages just now. Let me catch my breath — send me the next one in a few seconds.";

export function rateLimit(options: RateLimitOptions): Middleware {
  const buckets = new Map<string, Bucket>();
  const { windowMs, max, logger } = options;

  return async (ctx: Context, next): Promise<void> => {
    const user = ctx.from;
    if (!user) return next();

    const now = Date.now();
    let bucket = buckets.get(String(user.id));
    if (!bucket || now >= bucket.resetAt) {
      bucket = { count: 0, resetAt: now + windowMs };
      buckets.set(String(user.id), bucket);
    }

    bucket.count += 1;
    if (bucket.count > max) {
      logger.warn("Rate limit exceeded", { userId: user.id });
      if (bucket.count === max + 1) {
        await ctx.reply(SOFT_LIMIT_REPLY).catch(() => undefined);
      }
      return;
    }

    prune(buckets, now);
    return next();
  };
}

function prune(buckets: Map<string, Bucket>, now: number): void {
  if (buckets.size < 10_000) return;
  const expired: string[] = [];
  for (const [key, bucket] of buckets) {
    if (now >= bucket.resetAt) expired.push(key);
  }
  for (const key of expired) {
    buckets.delete(key);
  }
}