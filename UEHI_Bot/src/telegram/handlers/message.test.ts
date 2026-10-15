import { describe, it, expect, vi, beforeEach } from "vitest";
import type { Bot } from "grammy";
import { createLogger } from "../../app/logging/logger";
import { ContextManager } from "../../companion/context/context-manager";
import { defaultPersonality } from "../../companion/personality/personality";
import { CompanionService } from "../../companion/companion.service";
import { MemoryService } from "../../memory/memory.service";
import { ProfileService } from "../../memory/profile.service";
import { InMemoryMemoryRepository } from "../../memory/repositories/in-memory-memory.repository";
import { InMemoryProfileRepository } from "../../memory/repositories/in-memory-profile.repository";
import { OpenRouterTimeoutError } from "../../app/errors/app-errors";
import type { AIService, ChatMessage } from "../../ai/types";
import { registerMessageHandlers } from "./message";
import { ConversationMessageTracker } from "./conversation-tracker";

type Path = string | string[];
type Handler = (ctx: unknown) => Promise<void>;

function buildBot(): { bot: Bot; handlers: Map<string, Handler> } {
  const handlers = new Map<string, Handler>();
  const bot = {
    on(path: Path, handler: Handler) {
      handlers.set(Array.isArray(path) ? String(path[0]) : path, handler);
    },
  };
  return { bot: bot as unknown as Bot, handlers };
}

interface FakeCtxOptions {
  text?: string | undefined;
  message?: Record<string, unknown>;
}

function fakeCtx(options: FakeCtxOptions = {}) {
  const replies: string[] = [];
  const typing = vi.fn(async () => undefined);
  const ctx = {
    from: { id: 1001, first_name: "Aylin", last_name: undefined, username: undefined },
    chat: { id: 500, type: "private" },
    message: {
      message_id: 42,
      text: options.text,
      ...(options.message ?? {}),
    },
    replyWithChatAction: typing,
    reply: async (text: string) => {
      replies.push(text);
      return { message_id: 1000 + replies.length };
    },
  };
  return { ctx, replies, typing };
}

class StubAI implements AIService {
  readonly configured = true;
  calls = 0;
  reply = "A calm, human-sounding reply.";
  error: Error | null = null;

  async chat(_messages: ChatMessage[]): Promise<string> {
    this.calls += 1;
    if (this.error) throw this.error;
    return this.reply;
  }
}

describe("Telegram message handler", () => {
  let handlers: Map<string, Handler>;
  let ai: StubAI;
  let tracker: ConversationMessageTracker;

  beforeEach(() => {
    ai = new StubAI();
    tracker = new ConversationMessageTracker();
    const companion = new CompanionService({
      ai,
      contextManager: new ContextManager(10),
      memoryService: new MemoryService(new InMemoryMemoryRepository()),
      profileService: new ProfileService(new InMemoryProfileRepository()),
      personality: defaultPersonality,
      logger: createLogger([], "error"),
    });
    const built = buildBot();
    registerMessageHandlers(built.bot, {
      logger: createLogger([], "error"),
      companion,
      tracker,
    });
    handlers = built.handlers;
  });

  it("shows a typing indicator and replies with the generated text", async () => {
    const { ctx, replies, typing } = fakeCtx({ text: "hey there" });
    await handlers.get("message:text")!(ctx);
    expect(typing).toHaveBeenCalled();
    expect(replies).toEqual(["A calm, human-sounding reply."]);
    expect(ai.calls).toBe(1);
  });

  it("turns an AI timeout into a clean user-facing message", async () => {
    ai.error = new OpenRouterTimeoutError("timed out", 504);
    const { ctx, replies } = fakeCtx({ text: "hey there" });
    await handlers.get("message:text")!(ctx);
    expect(replies).toEqual(["The AI service is busy right now. Please wait a moment and try again."]);
  });

  it("turns an unexpected failure into a generic user-facing message", async () => {
    ai.error = new Error("boom: secret internal detail");
    const { ctx, replies } = fakeCtx({ text: "hey there" });
    await handlers.get("message:text")!(ctx);
    expect(replies).toHaveLength(1);
    expect(replies[0]).not.toContain("secret internal detail");
    expect(replies[0]).toContain("try again");
  });

  it("ignores whitespace-only text without calling the AI", async () => {
    const { ctx, replies } = fakeCtx({ text: "   " });
    await handlers.get("message:text")!(ctx);
    expect(replies).toEqual([]);
    expect(ai.calls).toBe(0);
  });

  it("answers unsupported message types with a short note", async () => {
    const { ctx, replies } = fakeCtx({ message: { sticker: { file_id: "x" } } });
    await handlers.get("message:photo")!(ctx);
    expect(replies).toEqual(["Text works best with me — I can't read that kind of message yet."]);
    expect(ai.calls).toBe(0);
  });

  it("tracks user and bot message ids for later /clear cleanup", async () => {
    const { ctx } = fakeCtx({ text: "hey there" });
    await handlers.get("message:text")!(ctx);
    expect(tracker.incomingCount(500)).toBe(1);
    expect(tracker.outgoingCount(500)).toBe(1);
    expect(tracker.incomingCount(600)).toBe(0);
    expect(tracker.outgoingCount(600)).toBe(0);
  });

  it("tracks its error replies as bot messages too", async () => {
    ai.error = new Error("boom");
    const { ctx } = fakeCtx({ text: "hey there" });
    await handlers.get("message:text")!(ctx);
    expect(tracker.incomingCount(500)).toBe(1);
    expect(tracker.outgoingCount(500)).toBe(1);
  });

  it("tracks nothing for whitespace-only messages", async () => {
    const { ctx } = fakeCtx({ text: "   " });
    await handlers.get("message:text")!(ctx);
    expect(tracker.incomingCount(500)).toBe(0);
    expect(tracker.outgoingCount(500)).toBe(0);
  });
});
