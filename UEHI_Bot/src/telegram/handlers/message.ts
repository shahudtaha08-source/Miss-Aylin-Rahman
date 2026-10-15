import type { Bot, Context } from "grammy";
import type { Logger } from "../../app/logging/logger";
import type { CompanionService } from "../../companion/companion.service";
import { toUserMessage } from "../../app/errors/app-errors";
import type { HandlerDeps } from "./commands";

const TYPING_REFRESH_MS = 4_000;
const UNSUPPORTED_MESSAGE_REPLY =
  "Text works best with me — I can't read that kind of message yet.";

function keepTyping(ctx: Context): () => void {
  const send = () => {
    void ctx.replyWithChatAction("typing").catch(() => undefined);
  };
  send();
  const timer = setInterval(send, TYPING_REFRESH_MS);
  timer.unref?.();
  return () => clearInterval(timer);
}

export function registerMessageHandlers(
  bot: Bot,
  deps: Pick<HandlerDeps, "logger" | "companion" | "tracker">,
): void {
  const { logger, companion, tracker } = deps;

  bot.on("message:text", async (ctx) => {
    const from = ctx.from;
    if (!from) return;

    const text = ctx.message.text;
    if (!text || text.trim().length === 0) return;

    const chatId = ctx.chat?.id;
    const messageId = ctx.message.message_id;
    if (typeof chatId === "number" && typeof messageId === "number") {
      tracker.recordIncoming(chatId, messageId);
    }

    const identity = {
      userId: String(from.id),
      displayName:
        [from.first_name, from.last_name].filter((part) => part && part.length > 0).join(" ") ||
        String(from.id),
      username: from.username,
    };

    const replyTracked = async (replyText: string): Promise<void> => {
      const sent = await ctx.reply(replyText);
      if (typeof chatId === "number" && typeof sent?.message_id === "number") {
        tracker.recordOutgoing(chatId, sent.message_id);
      }
    };

    logger.debug("Handling text message", { userId: from.id, chars: text.length });
    const stopTyping = keepTyping(ctx);
    try {
      const reply = await companion.generateReply(identity, text);
      await replyTracked(reply);
    } catch (error) {
      logger.warn("Failed to generate reply", {
        userId: from.id,
        error: error instanceof Error ? error.message : String(error),
      });
      await replyTracked(toUserMessage(error)).catch((replyError: unknown) => {
        logger.error("Failed to send error reply", {
          error: (replyError as Error).message,
        });
      });
    } finally {
      stopTyping();
    }
  });

  bot.on(
    [
      "message:photo",
      "message:sticker",
      "message:voice",
      "message:audio",
      "message:video",
      "message:video_note",
      "message:document",
      "message:contact",
      "message:location",
      "message:venue",
      "message:poll",
      "message:dice",
    ],
    async (ctx) => {
      await ctx.reply(UNSUPPORTED_MESSAGE_REPLY).catch(() => undefined);
    },
  );
}
