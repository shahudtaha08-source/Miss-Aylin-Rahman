import { describe, it, expect, beforeEach } from "vitest";
import type { Bot } from "grammy";
import { createLogger } from "../../app/logging/logger";
import { ContextManager } from "../../companion/context/context-manager";
import { defaultPersonality } from "../../companion/personality/personality";
import {
  CompanionService,
  type UserIdentity,
} from "../../companion/companion.service";
import { MemoryService } from "../../memory/memory.service";
import { ProfileService } from "../../memory/profile.service";
import { InMemoryMemoryRepository } from "../../memory/repositories/in-memory-memory.repository";
import { InMemoryProfileRepository } from "../../memory/repositories/in-memory-profile.repository";
import { HealthService } from "../../health/health";
import type { AIService, ChatMessage } from "../../ai/types";
import { registerCommands, type HandlerDeps } from "./commands";
import { ConversationMessageTracker } from "./conversation-tracker";

type CommandHandler = (ctx: unknown) => Promise<void> | void;

class StubAI implements AIService {
  readonly configured = true;
  lastSystemPrompt = "";
  lastMessages: ChatMessage[] = [];

  async chat(messages: ChatMessage[]): Promise<string> {
    this.lastMessages = messages;
    this.lastSystemPrompt = String(messages[0]?.content ?? "");
    return "Here you go.";
  }
}

function buildBot(): { bot: Bot; handlers: Map<string, CommandHandler> } {
  const handlers = new Map<string, CommandHandler>();
  const bot = {
    command(name: string, handler: CommandHandler) {
      handlers.set(name, handler);
    },
  };
  return { bot: bot as unknown as Bot, handlers };
}

interface TrackedDeletion {
  chatId: number;
  messageId: number;
}

interface RunOptions {
  match?: string;
  userId?: string;
  firstName?: string;
  username?: string;
  chatId?: number;
  chatType?: "private" | "supergroup";
  deleted?: TrackedDeletion[];
  deleteFails?: boolean;
}

async function run(
  handlers: Map<string, CommandHandler>,
  name: string,
  options: RunOptions = {},
): Promise<string[]> {
  const handler = handlers.get(name);
  if (!handler) throw new Error(`No handler registered for /${name}`);
  const replies: string[] = [];
  const ctx = {
    from: {
      id: Number(options.userId ?? "1001"),
      first_name: options.firstName ?? "Aylin",
      last_name: undefined,
      username: options.username,
    },
    chat: {
      id: options.chatId ?? 500,
      type: options.chatType ?? "private",
    },
    match: options.match ?? "",
    reply: async (text: string) => {
      replies.push(text);
      return { message_id: 9000 + replies.length };
    },
    api: {
      deleteMessage: async (chatId: number, messageId: number) => {
        if (options.deleteFails) throw new Error("message can't be deleted");
        options.deleted?.push({ chatId, messageId });
        return true;
      },
    },
  };
  await handler(ctx);
  return replies;
}

describe("Telegram commands", () => {
  let handlers: Map<string, CommandHandler>;
  let companion: CompanionService;
  let deps: HandlerDeps;
  let ai: StubAI;
  let tracker: ConversationMessageTracker;
  const user: UserIdentity = { userId: "1001", displayName: "Aylin", username: undefined };

  beforeEach(() => {
    ai = new StubAI();
    tracker = new ConversationMessageTracker();
    const memoryService = new MemoryService(new InMemoryMemoryRepository());
    companion = new CompanionService({
      ai,
      contextManager: new ContextManager(10),
      memoryService,
      profileService: new ProfileService(new InMemoryProfileRepository()),
      personality: defaultPersonality,
      logger: createLogger([], "error"),
    });
    deps = {
      logger: createLogger([], "error"),
      companion,
      health: new HealthService(),
      tracker,
    };
    handlers = buildHandlers(deps);
  });

  function buildHandlers(handlerDeps: HandlerDeps): Map<string, CommandHandler> {
    const built = buildBot();
    registerCommands(built.bot, handlerDeps);
    return built.handlers;
  }

  it("registers the documented commands", () => {
    for (const name of [
      "start",
      "help",
      "about",
      "reset",
      "clear",
      "remember",
      "memories",
      "forget",
      "clearmemory",
      "profile",
      "health",
    ]) {
      expect(handlers.has(name), `missing /${name}`).toBe(true);
    }
  });

  it("saves a memory with /remember", async () => {
    const replies = await run(handlers, "remember", { match: "My favorite color is blue." });
    expect(replies).toHaveLength(1);
    expect(replies[0]).toContain("Noted");
    expect(replies[0]).not.toContain("undefined");

    const memories = await companion.listMemories(user.userId);
    expect(memories).toHaveLength(1);
    expect(memories[0]?.content).toBe("My favorite color is blue.");
  });

  it("asks for content when /remember is empty", async () => {
    const replies = await run(handlers, "remember", { match: "   " });
    expect(replies[0]).toContain("Tell me what to remember");
    expect(await companion.listMemories(user.userId)).toEqual([]);
  });

  it("lists memories with /memories and explains the empty case", async () => {
    const empty = await run(handlers, "memories");
    expect(empty[0]).toContain("don't have any long-term memories");

    await companion.remember(user, "Prefers tea over coffee.");
    const filled = await run(handlers, "memories");
    expect(filled[0]).toContain("Prefers tea over coffee.");
    expect(filled[0]).toContain("Only you can see this list");
    expect(filled[0]).toMatch(/#\d+/);
  });

  it("deletes a memory with /forget by id", async () => {
    const memory = await companion.remember(user, "Loves rainy days.");
    const replies = await run(handlers, "forget", { match: memory.id });
    expect(replies[0]).toContain("Done — forgotten");
    expect(await companion.listMemories(user.userId)).toEqual([]);
  });

  it("deletes a memory with /forget by text", async () => {
    await companion.remember(user, "Loves rainy days.");
    const replies = await run(handlers, "forget", { match: "rainy days" });
    expect(replies[0]).toContain("Done — forgotten");
    expect(await companion.listMemories(user.userId)).toEqual([]);
  });

  it("reports missing and ambiguous forget references", async () => {
    const missing = await run(handlers, "forget", { match: "nothing-like-this" });
    expect(missing[0]).toContain("couldn't find a memory");

    const blank = await run(handlers, "forget", { match: "" });
    expect(blank[0]).toContain("/memories");

    await companion.remember(user, "drinks green tea");
    await companion.remember(user, "drinks chai tea");
    const ambiguous = await run(handlers, "forget", { match: "drinks" });
    expect(ambiguous[0]).toContain("more than one memory");
    expect(await companion.listMemories(user.userId)).toHaveLength(2);
  });

  it("keeps long-term memories across /reset", async () => {
    await companion.generateReply(user, "something personal");
    await companion.remember(user, "Keepsake.");

    const replies = await run(handlers, "reset");
    expect(replies[0]).toContain("long-term memories");

    await companion.generateReply(user, "we back?");
    expect(await companion.listMemories(user.userId)).toHaveLength(1);
  });

  it("clears short-term context with /clear", async () => {
    await companion.generateReply(user, "my favorite meal is biryani");
    await companion.generateReply(user, "and I love rainy weather");
    expect(companion.hasConversation(user.userId)).toBe(true);

    const replies = await run(handlers, "clear");
    expect(replies[0]).toContain("Conversation cleared");
    expect(replies[0]).toContain("memories and profile are still here");
    expect(companion.hasConversation(user.userId)).toBe(false);

    await companion.generateReply(user, "hello again");
    const history = ai.lastMessages.filter((message) => message.role !== "system");
    expect(history).toHaveLength(1);
    expect(history[0]?.content).toBe("hello again");
    expect(ai.lastMessages.some((message) => message.content.includes("biryani"))).toBe(false);
  });

  it("keeps long-term memories and profile across /clear", async () => {
    await companion.remember(user, "Keepsake.");
    await companion.setProfile(user, "name", "Aylin");

    const replies = await run(handlers, "clear");
    expect(replies[0]).toContain("memories and profile are still here");

    expect(await companion.listMemories(user.userId)).toHaveLength(1);
    expect(await companion.getProfile(user.userId)).toEqual({ name: "Aylin" });

    await companion.generateReply(user, "what is my name?");
    expect(ai.lastSystemPrompt).toContain("Aylin");
  });

  it("resets the active session with /clear and starts a fresh one", async () => {
    await companion.generateReply(user, "first thing");
    expect(companion.hasConversation(user.userId)).toBe(true);

    await run(handlers, "clear");
    expect(companion.hasConversation(user.userId)).toBe(false);

    await companion.generateReply(user, "fresh start");
    expect(companion.hasConversation(user.userId)).toBe(true);
    expect(ai.lastMessages.filter((message) => message.role !== "system")).toHaveLength(1);
  });

  it("clears only the requesting user's conversation with /clear", async () => {
    const other: UserIdentity = { userId: "2002", displayName: "Sam", username: undefined };
    await companion.generateReply(user, "aylin context");
    await companion.generateReply(other, "sam context");

    await run(handlers, "clear");

    expect(companion.hasConversation(user.userId)).toBe(false);
    expect(companion.hasConversation(other.userId)).toBe(true);
  });

  it("deletes only the bot's own tracked messages with /clear", async () => {
    const deleted: TrackedDeletion[] = [];
    tracker.recordOutgoing(500, 11);
    tracker.recordOutgoing(500, 12);
    tracker.recordIncoming(500, 77);
    tracker.recordIncoming(500, 78);
    tracker.recordOutgoing(600, 21);

    const replies = await run(handlers, "clear", { deleted });
    expect(replies[0]).toContain("Conversation cleared");
    expect(deleted).toEqual([
      { chatId: 500, messageId: 11 },
      { chatId: 500, messageId: 12 },
    ]);
    expect(tracker.incomingCount(500)).toBe(2);
    expect(tracker.outgoingCount(600)).toBe(1);
  });

  it("deletes the user's own messages only with /clear all in a private chat", async () => {
    const deleted: TrackedDeletion[] = [];
    tracker.recordOutgoing(500, 11);
    tracker.recordIncoming(500, 77);

    await run(handlers, "clear", { match: "all", deleted });
    expect(deleted).toEqual([
      { chatId: 500, messageId: 11 },
      { chatId: 500, messageId: 77 },
    ]);
    expect(tracker.incomingCount(500)).toBe(0);
  });

  it("never tries to delete user messages outside a private chat", async () => {
    const deleted: TrackedDeletion[] = [];
    tracker.recordOutgoing(500, 11);
    tracker.recordIncoming(500, 77);

    await run(handlers, "clear", { match: "all", deleted, chatType: "supergroup" });
    expect(deleted).toEqual([{ chatId: 500, messageId: 11 }]);
    expect(tracker.incomingCount(500)).toBe(1);
  });

  it("still clears the conversation when Telegram refuses message deletion", async () => {
    const replies = await run(handlers, "clear", { deleteFails: true });
    expect(replies).toHaveLength(1);
    expect(replies[0]).toContain("Conversation cleared");
    expect(companion.hasConversation(user.userId)).toBe(false);
  });

  it("clears everything with /clearmemory", async () => {
    await companion.remember(user, "one");
    await companion.remember(user, "two");
    const replies = await run(handlers, "clearmemory");
    expect(replies[0]).toContain("2");
    expect(await companion.listMemories(user.userId)).toEqual([]);

    const again = await run(handlers, "clearmemory");
    expect(again[0]).toContain("no long-term memories");
  });

  it("shows and updates the profile with /profile", async () => {
    const empty = await run(handlers, "profile");
    expect(empty[0]).toContain("don't have any profile details");

    const saved = await run(handlers, "profile", { match: "name Aylin" });
    expect(saved[0]).toContain("Saved — name: Aylin");

    const shown = await run(handlers, "profile");
    expect(shown[0]).toContain("name: Aylin");
    expect(shown[0]).toContain("/profile unset");

    const missingValue = await run(handlers, "profile", { match: "style" });
    expect(missingValue[0]).toContain("value too");

    const removed = await run(handlers, "profile", { match: "unset name" });
    expect(removed[0]).toContain("Removed");
    expect(await companion.getProfile(user.userId)).toEqual({});
  });

  it("surfaces profile validation errors without crashing", async () => {
    const replies = await run(handlers, "profile", { match: "age 30" });
    expect(replies[0]).toContain("would rather not store");
    expect(await companion.getProfile(user.userId)).toEqual({});
  });

  it("lists the companion commands in /help", async () => {
    const replies = await run(handlers, "help");
    for (const command of ["/reset", "/clear", "/remember", "/memories", "/forget", "/profile"]) {
      expect(replies[0]).toContain(command);
    }
  });

  it("reports component health in /health", async () => {
    deps.health.report("ai", { ok: true, detail: "stub" });
    const replies = await run(handlers, "health");
    expect(replies[0]).toContain("UEHI status");
    expect(replies[0]).toContain("ai: ok");
  });

  it("greets a user in /start", async () => {
    const replies = await run(handlers, "start", { firstName: "Aylin" });
    expect(replies[0]).toContain("Aylin");
    expect(replies[0]).toContain("UEHI");
  });

  it("keeps profiles and memories isolated between Telegram users", async () => {
    await run(handlers, "remember", { match: "Aylin's secret" });
    await run(handlers, "profile", { match: "name Aylin" });

    const otherMemories = await run(handlers, "memories", { userId: "2002", firstName: "Sam" });
    expect(otherMemories[0]).toContain("don't have any long-term memories");

    const otherProfile = await run(handlers, "profile", { userId: "2002", firstName: "Sam" });
    expect(otherProfile[0]).toContain("don't have any profile details");
  });
});
