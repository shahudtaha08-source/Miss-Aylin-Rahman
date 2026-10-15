import { describe, it, expect, beforeEach } from "vitest";
import type { AIService, ChatMessage } from "../ai/types";
import { UnconfiguredAIService } from "../ai/ai.service";
import { AIServiceError, InputValidationError } from "../app/errors/app-errors";
import { createLogger } from "../app/logging/logger";
import { ContextManager } from "./context/context-manager";
import { defaultPersonality } from "./personality/personality";
import { MemoryService } from "../memory/memory.service";
import { ProfileService } from "../memory/profile.service";
import { InMemoryMemoryRepository } from "../memory/repositories/in-memory-memory.repository";
import { InMemoryProfileRepository } from "../memory/repositories/in-memory-profile.repository";
import { CompanionService, captureMemoryRequest, type UserIdentity } from "./companion.service";

class StubAI implements AIService {
  readonly configured: boolean;
  readonly calls: ChatMessage[][] = [];
  reply = "Okay.";
  error: Error | null = null;

  constructor(configured = true) {
    this.configured = configured;
  }

  async chat(messages: ChatMessage[]): Promise<string> {
    this.calls.push(messages.map((message) => ({ ...message })));
    if (this.error) throw this.error;
    return this.reply;
  }

  get lastMessages(): ChatMessage[] {
    return this.calls[this.calls.length - 1] ?? [];
  }

  get systemPrompt(): string {
    return String(this.lastMessages[0]?.content ?? "");
  }

  get conversationMessages(): ChatMessage[] {
    return this.lastMessages.slice(1);
  }
}

const aylin: UserIdentity = { userId: "1001", displayName: "Aylin", username: "aylin" };
const sam: UserIdentity = { userId: "2002", displayName: "Sam", username: undefined };

function buildCompanion(ai: AIService) {
  const memoryService = new MemoryService(new InMemoryMemoryRepository());
  const profileService = new ProfileService(new InMemoryProfileRepository());
  const companion = new CompanionService({
    ai,
    contextManager: new ContextManager(20),
    memoryService,
    profileService,
    personality: defaultPersonality,
    logger: createLogger([], "error"),
  });
  return { companion, memoryService, profileService };
}

describe("CompanionService", () => {
  let ai: StubAI;
  let companion: CompanionService;
  let memoryService: MemoryService;

  beforeEach(() => {
    ai = new StubAI();
    const built = buildCompanion(ai);
    companion = built.companion;
    memoryService = built.memoryService;
  });

  it("builds a UEHI personality system prompt for every reply", async () => {
    await companion.generateReply(aylin, "hey there");
    expect(ai.systemPrompt).toContain("UEHI");
    expect(ai.systemPrompt).toContain("HARD BOUNDARIES");
    expect(ai.systemPrompt).toContain("REPETITION TO AVOID");
    expect(ai.lastMessages[0]?.role).toBe("system");
  });

  it("passes the recent conversation as ordered chat history", async () => {
    await companion.generateReply(aylin, "first message");
    await companion.generateReply(aylin, "second message");

    expect(ai.conversationMessages).toEqual([
      { role: "user", content: "first message" },
      { role: "assistant", content: "Okay." },
      { role: "user", content: "second message" },
    ]);
    expect(ai.systemPrompt).toContain('This session began with: "first message"');
    expect(ai.systemPrompt).toContain("Messages in this session so far: 3");
  });

  it("inserts stored long-term memories into the prompt", async () => {
    await companion.remember(aylin, "Prefers tea over coffee.");
    await companion.generateReply(aylin, "what should I drink?");

    expect(ai.systemPrompt).toContain("Prefers tea over coffee.");
    expect(ai.systemPrompt).not.toContain("Nothing stored yet");
  });

  it("states that nothing is stored when no memories exist", async () => {
    await companion.generateReply(aylin, "hello");
    expect(ai.systemPrompt).toContain("Nothing stored yet. Do not invent memories.");
    expect(await companion.listMemories(aylin.userId)).toEqual([]);
  });

  it("does not save ordinary conversation turns as memories", async () => {
    await companion.generateReply(aylin, "I had a pretty average Tuesday.");
    await companion.generateReply(aylin, "anyway, how are you?");
    expect(await companion.listMemories(aylin.userId)).toEqual([]);
  });

  it("stores an explicitly requested memory and uses it on the next turn", async () => {
    await companion.generateReply(aylin, "Remember that I prefer tea over coffee.");

    const memories = await companion.listMemories(aylin.userId);
    expect(memories).toHaveLength(1);
    expect(memories[0]?.content).toBe("I prefer tea over coffee.");

    await companion.generateReply(aylin, "what should I drink?");
    expect(ai.systemPrompt).toContain("I prefer tea over coffee.");
  });

  it("does not store a duplicate when the same memory is requested twice", async () => {
    await companion.generateReply(aylin, "Remember that I prefer tea over coffee.");
    await companion.generateReply(aylin, "remember that I prefer tea over coffee.");
    expect(await companion.listMemories(aylin.userId)).toHaveLength(1);
  });

  it("keeps one user's conversation out of another user's prompt", async () => {
    await companion.generateReply(aylin, "my secret plan is nearly done");
    await companion.generateReply(sam, "hello there");

    expect(ai.systemPrompt).not.toContain("my secret plan is nearly done");
    expect(ai.conversationMessages).toEqual([{ role: "user", content: "hello there" }]);
  });

  it("keeps one user's memories away from another user", async () => {
    await companion.remember(aylin, "Aylin's private note");
    await companion.generateReply(sam, "any memories about me?");
    expect(ai.systemPrompt).not.toContain("Aylin's private note");
    expect(await companion.listMemories(sam.userId)).toEqual([]);
  });

  it("inserts profile details into the prompt", async () => {
    await companion.setProfile(aylin, "name", "Aylin");
    await companion.setProfile(aylin, "style", "short answers");
    await companion.generateReply(aylin, "hi");

    expect(ai.systemPrompt).toContain("name: Aylin");
    expect(ai.systemPrompt).toContain("style: short answers");
    expect(ai.systemPrompt).toContain("This person's name in Telegram is Aylin");
  });

  it("resets short-term context but keeps long-term memories", async () => {
    await companion.generateReply(aylin, "something I will forget");
    await companion.remember(aylin, "keepsake memory");

    companion.resetConversation(aylin.userId);
    await companion.generateReply(aylin, "we back?");

    expect(ai.conversationMessages).toEqual([{ role: "user", content: "we back?" }]);
    expect(ai.systemPrompt).toContain('This session began with: "we back?"');
    expect(ai.systemPrompt).not.toContain("something I will forget");
    expect(await companion.listMemories(aylin.userId)).toHaveLength(1);
  });

  it("returns a development response without calling the AI when it is unconfigured", async () => {
    const unconfigured = new UnconfiguredAIService();
    const { companion: devCompanion } = buildCompanion(unconfigured);
    const response = await devCompanion.generateReply(aylin, "hello there");
    expect(response).toContain("AI engine is not configured");
    expect(response).toContain("hello there");
  });

  it("throws a friendly error when the AI returns an empty response", async () => {
    ai.reply = "   ";
    await expect(companion.generateReply(aylin, "hi")).rejects.toThrow(AIServiceError);
  });

  it("propagates AI failures so the caller can report them", async () => {
    ai.error = new Error("OpenRouter exploded");
    await expect(companion.generateReply(aylin, "hi")).rejects.toThrow("OpenRouter exploded");
  });

  it("rejects empty and oversized messages", async () => {
    await expect(companion.generateReply(aylin, "   ")).rejects.toThrow(InputValidationError);
    await expect(companion.generateReply(aylin, "a".repeat(3_001))).rejects.toThrow(
      InputValidationError,
    );
  });

  it("round-trips a memory through remember, forget and clear", async () => {
    const memory = await companion.remember(aylin, "loves rainy days");
    expect(await companion.listMemories(aylin.userId)).toHaveLength(1);

    const byId = await companion.forgetMemory(aylin.userId, memory.id);
    expect(byId.status).toBe("deleted");
    expect(await companion.listMemories(aylin.userId)).toEqual([]);

    await companion.remember(aylin, "loves rainy days");
    const byText = await companion.forgetMemory(aylin.userId, "rainy days");
    expect(byText.status).toBe("deleted");
    expect(await companion.listMemories(aylin.userId)).toEqual([]);
  });

  it("reports missing and ambiguous forget references", async () => {
    await companion.remember(aylin, "drinks green tea");
    await companion.remember(aylin, "drinks chai tea");

    expect((await companion.forgetMemory(aylin.userId, "   ")).status).toBe("empty");
    expect((await companion.forgetMemory(aylin.userId, "9999")).status).toBe("not-found");
    const ambiguous = await companion.forgetMemory(aylin.userId, "drinks");
    expect(ambiguous.status).toBe("ambiguous");
    expect(ambiguous.candidates).toHaveLength(2);
    expect(await companion.listMemories(aylin.userId)).toHaveLength(2);
  });

  it("never lets one user forget another user's memory", async () => {
    const memory = await companion.remember(aylin, "Aylin only");
    const result = await companion.forgetMemory(sam.userId, memory.id);
    expect(result.status).toBe("not-found");
    expect(await companion.listMemories(aylin.userId)).toHaveLength(1);
  });

  it("clears only the requesting user's memories", async () => {
    await companion.remember(aylin, "a1");
    await companion.remember(sam, "b1");
    expect(await companion.clearMemories(aylin.userId)).toBe(1);
    expect(await companion.listMemories(aylin.userId)).toEqual([]);
    expect(await companion.listMemories(sam.userId)).toHaveLength(1);
  });
});

describe("captureMemoryRequest", () => {
  it("captures explicit remember requests", () => {
    expect(captureMemoryRequest("Remember that I prefer tea over coffee.")).toBe(
      "I prefer tea over coffee.",
    );
    expect(captureMemoryRequest("please remember my flight lands at 6")).toBe(
      "my flight lands at 6",
    );
    expect(captureMemoryRequest("remember: call mum on sunday")).toBe("call mum on sunday");
    expect(captureMemoryRequest("don't forget that I hate cilantro")).toBe("I hate cilantro");
    expect(captureMemoryRequest("Remember my favourite colour is teal")).toBe(
      "my favourite colour is teal",
    );
  });

  it("leaves ordinary conversation alone", () => {
    expect(captureMemoryRequest("hey")).toBeNull();
    expect(captureMemoryRequest("what should I drink?")).toBeNull();
    expect(captureMemoryRequest("do you remember what I said?")).toBeNull();
    expect(captureMemoryRequest("remember when we went to the lake")).toBeNull();
    expect(captureMemoryRequest("I remember that feeling")).toBeNull();
    expect(captureMemoryRequest("remember?")).toBeNull();
  });

  it("ignores questions phrased as remember requests", () => {
    expect(captureMemoryRequest("remember that thing from yesterday?")).toBeNull();
  });
});
