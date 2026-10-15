import { describe, it, expect, beforeEach } from "vitest";
import { MemoryService } from "./memory.service";
import { InMemoryMemoryRepository } from "./repositories/in-memory-memory.repository";
import { InputValidationError } from "../app/errors/app-errors";

describe("MemoryService with in-memory repository", () => {
  let service: MemoryService;

  beforeEach(() => {
    service = new MemoryService(new InMemoryMemoryRepository());
  });

  it("creates and lists memories for a user", async () => {
    const created = await service.create("user-a", { content: "loves hiking" });
    expect(created.content).toBe("loves hiking");
    expect(created.kind).toBe("fact");
    const all = await service.list("user-a");
    expect(all).toHaveLength(1);
    expect(all[0]?.id).toBe(created.id);
  });

  it("isolates memories between users", async () => {
    await service.create("user-a", { content: "secret of A" });
    await service.create("user-b", { content: "secret of B" });
    expect(await service.list("user-a")).toHaveLength(1);
    expect(await service.list("user-b")).toHaveLength(1);
    expect((await service.list("user-a"))[0]?.content).toBe("secret of A");
    expect((await service.list("user-b"))[0]?.content).toBe("secret of B");
  });

  it("does not allow a user to delete or update another user's memory", async () => {
    const memory = await service.create("user-a", { content: "A's fact" });
    const removed = await service.delete("user-b", memory.id);
    expect(removed).toBe(false);
    const updated = await service.update("user-b", memory.id, { content: "hacked" });
    expect(updated).toBeNull();
    expect((await service.list("user-a"))[0]?.content).toBe("A's fact");
  });

  it("finds relevant memories by keyword search", async () => {
    await service.create("user-a", { content: "prefers flat white coffee", tags: ["coffee"] });
    await service.create("user-a", { content: "works as a gardener" });
    const relevant = await service.listRelevant("user-a", "coffee", 5);
    expect(relevant).toHaveLength(1);
    expect(relevant[0]?.content).toContain("coffee");
  });

  it("returns no results for an empty relevance query", async () => {
    await service.create("user-a", { content: "something" });
    expect(await service.listRelevant("user-a", "   ", 5)).toEqual([]);
  });

  it("updates content of a memory", async () => {
    const memory = await service.create("user-a", { content: "old" });
    const updated = await service.update("user-a", memory.id, { content: "new" });
    expect(updated?.content).toBe("new");
  });

  it("clears all memories for one user only", async () => {
    await service.create("user-a", { content: "a1" });
    await service.create("user-a", { content: "a2" });
    await service.create("user-b", { content: "b1" });
    const cleared = await service.clear("user-a");
    expect(cleared).toBe(2);
    expect(await service.list("user-a")).toEqual([]);
    expect(await service.list("user-b")).toHaveLength(1);
  });

  it("rejects empty memory content", async () => {
    await expect(service.create("user-a", { content: "   " })).rejects.toThrow(
      InputValidationError,
    );
  });

  it("exposes the repository backend", () => {
    expect(service.backend).toBe("in-memory");
  });
});

describe("MemoryService.listForPrompt", () => {
  let service: MemoryService;

  beforeEach(() => {
    service = new MemoryService(new InMemoryMemoryRepository());
  });

  it("falls back to recent memories when nothing matches the message", async () => {
    await service.create("user-a", { content: "prefers tea over coffee" });
    await service.create("user-a", { content: "works as a gardener" });
    const promptMemories = await service.listForPrompt("user-a", "what should I drink?", 5);
    expect(promptMemories).toHaveLength(2);
    expect(promptMemories.map((memory) => memory.content)).toContain("prefers tea over coffee");
  });

  it("puts keyword matches first and still fills up to the limit", async () => {
    await service.create("user-a", { content: "unrelated fact" });
    await service.create("user-a", { content: "another unrelated fact" });
    await service.create("user-a", { content: "drinks green tea daily" });
    const promptMemories = await service.listForPrompt("user-a", "tea", 2);
    expect(promptMemories).toHaveLength(2);
    expect(promptMemories[0]?.content).toBe("drinks green tea daily");
  });

  it("respects the requested limit", async () => {
    for (let index = 0; index < 10; index += 1) {
      await service.create("user-a", { content: `fact number ${index}` });
    }
    const promptMemories = await service.listForPrompt("user-a", "nothing matches here", 3);
    expect(promptMemories).toHaveLength(3);
  });

  it("returns nothing for a user with no memories", async () => {
    expect(await service.listForPrompt("user-a", "hello", 5)).toEqual([]);
  });

  it("never crosses the user boundary", async () => {
    await service.create("user-a", { content: "Aylin only fact" });
    expect(await service.listForPrompt("user-b", "Aylin only fact", 5)).toEqual([]);
  });
});