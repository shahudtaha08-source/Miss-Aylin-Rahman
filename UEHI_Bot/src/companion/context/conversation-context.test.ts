import { describe, it, expect } from "vitest";
import { ConversationContext } from "./conversation-context";

describe("ConversationContext", () => {
  it("keeps messages in insertion order with roles", () => {
    const context = new ConversationContext(10);
    context.add("user", "hi");
    context.add("assistant", "hello");
    expect(context.toApiMessages()).toEqual([
      { role: "user", content: "hi" },
      { role: "assistant", content: "hello" },
    ]);
  });

  it("trims the oldest messages over the window", () => {
    const context = new ConversationContext(3);
    context.add("user", "1");
    context.add("assistant", "2");
    context.add("user", "3");
    context.add("assistant", "4");
    const messages = context.toApiMessages();
    expect(messages).toHaveLength(3);
    expect(messages[0]).toEqual({ role: "assistant", content: "2" });
  });

  it("reports size and can be cleared", () => {
    const context = new ConversationContext(5);
    context.add("user", "a");
    context.add("user", "b");
    expect(context.size).toBe(2);
    context.clear();
    expect(context.size).toBe(0);
    expect(context.toApiMessages()).toEqual([]);
  });

  it("returns a copy that cannot mutate internal state", () => {
    const context = new ConversationContext(5);
    context.add("user", "original");
    const view = context.toApiMessages();
    (view[0] as { content: string }).content = "corrupted";
    expect(context.toApiMessages()[0]?.content).toBe("original");
  });

  it("records the first user message as the session start", () => {
    const context = new ConversationContext(10);
    expect(context.firstUserMessage).toBeUndefined();
    context.add("assistant", "I spoke first");
    expect(context.firstUserMessage).toBeUndefined();
    context.add("user", "hey, rough day");
    expect(context.firstUserMessage).toBe("hey, rough day");
    context.add("user", "another thought");
    expect(context.firstUserMessage).toBe("hey, rough day");
  });

  it("keeps the session start even after the message window trims", () => {
    const context = new ConversationContext(3);
    context.add("user", "the very first thing I said");
    context.add("assistant", "one");
    context.add("user", "two");
    context.add("assistant", "three");
    expect(context.size).toBe(3);
    expect(context.firstUserMessage).toBe("the very first thing I said");
    expect(context.toApiMessages()[0]?.content).not.toBe("the very first thing I said");
  });

  it("truncates a very long session start", () => {
    const context = new ConversationContext(10);
    context.add("user", "x".repeat(500));
    expect(context.firstUserMessage?.length).toBeLessThan(200);
    expect(context.firstUserMessage?.endsWith("...")).toBe(true);
  });

  it("clears the session start along with the messages", () => {
    const context = new ConversationContext(10);
    context.add("user", "hey");
    context.clear();
    expect(context.firstUserMessage).toBeUndefined();
    expect(context.size).toBe(0);
  });
});