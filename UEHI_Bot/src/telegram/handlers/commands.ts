import type { Bot, Context } from "grammy";
import type { Logger } from "../../app/logging/logger";
import type { CompanionService, UserIdentity } from "../../companion/companion.service";
import type { HealthService } from "../../health/health";
import {
  ConversationMessageTracker,
  deleteTelegramMessages,
} from "./conversation-tracker";

export interface HandlerDeps {
  logger: Logger;
  companion: CompanionService;
  health: HealthService;
  tracker: ConversationMessageTracker;
}

const MAX_MEMORY_LINE_LENGTH = 200;
const MAX_LISTED_MEMORIES = 30;

function identity(ctx: Context): UserIdentity | null {
  const from = ctx.from;
  if (!from) return null;
  const displayName =
    [from.first_name, from.last_name].filter((part) => part && part.length > 0).join(" ") ||
    String(from.id);
  return {
    userId: String(from.id),
    displayName,
    username: from.username,
  };
}

function clip(text: string, max: number): string {
  return text.length > max ? `${text.slice(0, max)}...` : text;
}

export function registerCommands(bot: Bot, deps: HandlerDeps): void {
  const { logger, companion, tracker } = deps;

  bot.command("start", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    const aiState = companion.aiConfigured ? "my AI engine is connected" : "my AI engine is not connected yet";
    await ctx.reply(
      [
        `Hi ${user.displayName}! I'm UEHI, your AI companion.`,
        "",
        "I'm here for natural conversation, not just commands. Tell me how your day is going, or ask me anything.",
        "",
        `Right now ${aiState}.`,
        "New here? Try /help to see what I can do.",
      ].join("\n"),
    );
  });

  bot.command("help", async (ctx) => {
    await ctx.reply(
      [
        "Here's what I can do:",
        "",
        "/start - introduce yourself to me",
        "/help - show this message",
        "/about - learn about UEHI",
        "/reset - start a fresh conversation (I'll forget context but keep long-term memories)",
        "/clear - clear the current conversation and tidy up my messages (/clear all also removes yours)",
        "/remember <text> - save something for later",
        "/memories - list what I remember about you",
        "/forget <id or text> - delete a specific memory",
        "/clearmemory - delete all your memories",
        "/profile - see or set your profile details",
        "/health - check my status",
        "",
        "Otherwise, just talk to me naturally.",
      ].join("\n"),
    );
  });

  bot.command("about", async (ctx) => {
    await ctx.reply(
      [
        "UEHI is an AI companion for Telegram, designed to feel like a steady, warm presence rather than a fixed bot.",
        "",
        "It keeps short-term conversation context so it remembers what you said recently, and it keeps long-term memory so it can carry important things across days.",
        "",
        `Right now: AI engine ${companion.aiConfigured ? "ready" : "not configured yet"}, memory backend: ${companion.memoryBackend}, profile backend: ${companion.profileBackend}.`,
      ].join("\n"),
    );
  });

  bot.command("reset", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    companion.resetConversation(user.userId);
    await ctx.reply(
      "Fresh start — I've cleared our short-term conversation context. Your long-term memories and profile are untouched.",
    );
  });

  bot.command("clear", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    const removeAllUserMessages =
      ctx.match.trim().toLowerCase() === "all" && ctx.chat?.type === "private";

    // Shared conversation-clearing operation, same one /reset uses.
    // Long-term memories, profile and identity are never touched here.
    companion.resetConversation(user.userId);

    const chatId = ctx.chat?.id;
    if (typeof chatId === "number") {
      const outgoing = tracker.takeOutgoing(chatId);
      await deleteTelegramMessages(ctx, chatId, outgoing, logger);
      if (removeAllUserMessages) {
        const incoming = tracker.takeIncoming(chatId);
        await deleteTelegramMessages(ctx, chatId, incoming, logger);
      }
    }

    const confirmation = await ctx.reply(
      "Conversation cleared. Fresh start. Your memories and profile are still here.",
    );
    if (typeof chatId === "number" && typeof confirmation?.message_id === "number") {
      tracker.recordOutgoing(chatId, confirmation.message_id);
    }
  });

  bot.command("remember", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    const content = ctx.match.trim();
    if (content.length === 0) {
      await ctx.reply("Tell me what to remember, e.g. /remember My favorite coffee is a flat white.");
      return;
    }
    try {
      await companion.remember(user, content);
      await ctx.reply("Noted — I'll keep that in mind.");
    } catch (error) {
      logger.warn("Failed to remember", { userId: user.userId, error: (error as Error).message });
      await ctx.reply(error instanceof Error ? error.message : "I couldn't save that memory. Please try again.");
    }
  });

  bot.command("forget", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    const reference = ctx.match.trim();
    if (reference.length === 0) {
      await ctx.reply("Which memory should I forget? Send /memories first, then /forget <id> — or /forget <a few words from it>.");
      return;
    }
    try {
      const result = await companion.forgetMemory(user.userId, reference);
      if (result.status === "deleted") {
        await ctx.reply(`Done — forgotten: "${clip(result.memory?.content ?? reference, 80)}"`);
        return;
      }
      if (result.status === "ambiguous") {
        const lines = (result.candidates ?? []).map(
          (memory) => `#${memory.id} ${clip(memory.content, 80)}`,
        );
        await ctx.reply(
          `That matches more than one memory — which one did you mean?\n\n${lines.join("\n")}\n\nSend /forget <id>.`,
        );
        return;
      }
      await ctx.reply(`I couldn't find a memory matching "${clip(reference, 60)}". /memories shows what I have.`);
    } catch (error) {
      logger.warn("Failed to forget", { userId: user.userId, error: (error as Error).message });
      await ctx.reply(error instanceof Error ? error.message : "I couldn't delete that memory. Please try again.");
    }
  });

  bot.command("memories", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    try {
      const memories = await companion.listMemories(user.userId);
      if (memories.length === 0) {
        await ctx.reply("I don't have any long-term memories about you yet. Save one with /remember <text>.");
        return;
      }
      const listed = memories.slice(0, MAX_LISTED_MEMORIES);
      const lines = listed.map((memory) => `#${memory.id} ${clip(memory.content, MAX_MEMORY_LINE_LENGTH)}`);
      const hidden = memories.length - listed.length;
      const footer =
        hidden > 0
          ? `\n\n(+${hidden} more — delete a specific one with /forget <id>)`
          : "\n\nOnly you can see this list. Delete one with /forget <id>.";
      await ctx.reply(`I remember these things about you:\n\n${lines.join("\n")}${footer}`);
    } catch (error) {
      logger.warn("Failed to list memories", { userId: user.userId, error: (error as Error).message });
      await ctx.reply("I couldn't read your memories just now. Please try again.");
    }
  });

  bot.command("clearmemory", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    try {
      const count = await companion.clearMemories(user.userId);
      await ctx.reply(
        count === 0
          ? "There were no long-term memories to clear."
          : `Cleared — all ${count} long-term memor${count === 1 ? "y" : "ies"} are gone.`,
      );
    } catch (error) {
      logger.warn("Failed to clear memories", { userId: user.userId, error: (error as Error).message });
      await ctx.reply("I couldn't clear your memories just now. Please try again.");
    }
  });

  bot.command("profile", async (ctx) => {
    const user = identity(ctx);
    if (!user) return;
    const raw = ctx.match.trim();
    try {
      if (raw.length === 0) {
        const preferences = await companion.getProfile(user.userId);
        const keys = Object.keys(preferences).sort();
        if (keys.length === 0) {
          await ctx.reply(
            [
              "I don't have any profile details from you yet.",
              "",
              'Set one with /profile name Aylin, /profile style short answers, or /profile interests hiking, tea.',
              "Anything you want kept for later but not as a full memory can live here.",
            ].join("\n"),
          );
          return;
        }
        const lines = keys.map((key) => `${key}: ${clip(preferences[key] ?? "", MAX_MEMORY_LINE_LENGTH)}`);
        await ctx.reply(
          [
            "Here's what I've got on file for you:",
            "",
            ...lines,
            "",
            'Change one with "/profile <key> <value>", or remove it with "/profile unset <key>".',
          ].join("\n"),
        );
        return;
      }

      const [first, ...rest] = raw.split(/\s+/);
      const key = (first ?? "").toLowerCase();

      if (key === "unset") {
        const target = rest.join(" ");
        const removed = await companion.removeProfile(user, target);
        await ctx.reply(removed ? `Removed "${target.trim().toLowerCase()}" from your profile.` : `You don't have a "${target.trim().toLowerCase()}" profile detail.`);
        return;
      }

      const value = rest.join(" ");
      if (value.length === 0) {
        await ctx.reply('Tell me the value too, e.g. /profile name Aylin. Send /profile alone to see what I have.');
        return;
      }
      await companion.setProfile(user, key, value);
      await ctx.reply(`Saved — ${key}: ${clip(value, MAX_MEMORY_LINE_LENGTH)}`);
    } catch (error) {
      logger.warn("Failed to update profile", { userId: user.userId, error: (error as Error).message });
      await ctx.reply(error instanceof Error ? error.message : "I couldn't update your profile. Please try again.");
    }
  });

  bot.command("health", async (ctx) => {
    const status = deps.health.status();
    const lines = Object.entries(status.components).map(
      ([name, component]) => `• ${name}: ${component.ok ? "ok" : "problem"}${component.detail ? ` (${component.detail})` : ""}`,
    );
    await ctx.reply(
      [
        `UEHI status: ${status.status}`,
        `uptime: ${status.uptimeSeconds}s`,
        ...lines,
      ].join("\n"),
    );
  });
}
