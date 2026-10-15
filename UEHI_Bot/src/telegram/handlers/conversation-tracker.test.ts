import { describe, it, expect } from "vitest";
import type { Context } from "grammy";
import { createLogger } from "../../app/logging/logger";
import {
  ConversationMessageTracker,
  deleteTelegramMessages,
} from "./conversation-tracker";

const logger = createLogger([], "error");

function fakeCtx(
  options: { failOn?: number[] } = {},
): { ctx: Context; deleted: number[] } {
  const deleted: number[] = [];
  const ctx = {
    api: {
      deleteMessage: async (_chatId: number, messageId: number) => {
        if (options.failOn?.includes(messageId)) {
          throw new Error("Bad Request: message can't be deleted");
        }
        deleted.push(messageId);
        return true;
      },
    },
  };
  return { ctx: ctx as unknown as Context, deleted };
}

describe("ConversationMessageTracker", () => {
  it("records and takes incoming and outgoing ids separately", () => {
    const tracker = new ConversationMessageTracker();
    tracker.recordIncoming(1, 10);
    tracker.recordOutgoing(1, 20);
    tracker.recordIncoming(1, 11);
    tracker.recordOutgoing(1, 21);

    expect(tracker.takeOutgoing(1)).toEqual([20, 21]);
    expect(tracker.takeOutgoing(1)).toEqual([]);
    expect(tracker.takeIncoming(1)).toEqual([10, 11]);
    expect(tracker.takeIncoming(1)).toEqual([]);
  });

  it("keeps chats isolated", () => {
    const tracker = new ConversationMessageTracker();
    tracker.recordOutgoing(1, 10);
    tracker.recordOutgoing(2, 20);

    expect(tracker.takeOutgoing(1)).toEqual([10]);
    expect(tracker.takeOutgoing(2)).toEqual([20]);
    expect(tracker.takeOutgoing(3)).toEqual([]);
  });

  it("caps the number of tracked ids per chat", () => {
    const tracker = new ConversationMessageTracker(3, 10);
    for (let id = 1; id <= 6; id += 1) {
      tracker.recordIncoming(1, id);
      tracker.recordOutgoing(1, id * 10);
    }
    expect(tracker.incomingCount(1)).toBe(3);
    expect(tracker.takeIncoming(1)).toEqual([4, 5, 6]);
    expect(tracker.takeOutgoing(1)).toEqual([40, 50, 60]);
  });

  it("evicts the oldest chat when the chat limit is reached", () => {
    const tracker = new ConversationMessageTracker(5, 2);
    tracker.recordOutgoing(1, 10);
    tracker.recordOutgoing(2, 20);
    tracker.recordOutgoing(3, 30);

    expect(tracker.outgoingCount(1)).toBe(0);
    expect(tracker.outgoingCount(2)).toBe(1);
    expect(tracker.outgoingCount(3)).toBe(1);
  });
});

describe("deleteTelegramMessages", () => {
  it("deletes every message and reports the count", async () => {
    const { ctx, deleted } = fakeCtx();
    const count = await deleteTelegramMessages(ctx, 1, [10, 11, 12], logger);
    expect(count).toBe(3);
    expect(deleted).toEqual([10, 11, 12]);
  });

  it("swallows per-message failures and keeps deleting the rest", async () => {
    const { ctx, deleted } = fakeCtx({ failOn: [11] });
    const count = await deleteTelegramMessages(ctx, 1, [10, 11, 12], logger);
    expect(count).toBe(2);
    expect(deleted).toEqual([10, 12]);
  });

  it("returns zero for an empty list without calling the API", async () => {
    const { ctx, deleted } = fakeCtx();
    const count = await deleteTelegramMessages(ctx, 1, [], logger);
    expect(count).toBe(0);
    expect(deleted).toEqual([]);
  });
});
