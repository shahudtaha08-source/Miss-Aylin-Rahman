import { Bot } from "grammy";
import type { Logger } from "../../app/logging/logger";
import type { CompanionService } from "../../companion/companion.service";
import type { HealthService } from "../../health/health";
import type { EnvConfig } from "../../app/config/env";
import { toUserMessage } from "../../app/errors/app-errors";
import { rateLimit } from "../middleware/rate-limit";
import { registerHandlers } from "../handlers";
import { ConversationMessageTracker } from "../handlers/conversation-tracker";

export interface CreateBotParams {
  config: EnvConfig;
  logger: Logger;
  companion: CompanionService;
  health: HealthService;
}

export function createBot(params: CreateBotParams): Bot {
  const { config, logger } = params;
  const bot = new Bot(config.telegramBotToken);

  bot.use(rateLimit({ windowMs: 60_000, max: 25, logger }));

  bot.catch(async (error) => {
    logger.error("Telegram handler failed", {
      userId: error.ctx.from?.id,
      error: (error.error as Error).message,
    });
    try {
      await error.ctx.reply(toUserMessage(error.error));
    } catch (replyError) {
      logger.error("Failed to send error reply", { error: (replyError as Error).message });
    }
  });

  registerHandlers(bot, {
    logger,
    companion: params.companion,
    health: params.health,
    tracker: new ConversationMessageTracker(),
  });

  return bot;
}