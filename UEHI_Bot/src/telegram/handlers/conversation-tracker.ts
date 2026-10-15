import type { Context } from "grammy";
import type { Logger } from "../../app/logging/logger";

const DEFAULT_MAX_PER_LIST = 200;
const DEFAULT_MAX_CHATS = 5_000;

interface TrackedChat {
  incoming: number[];
  outgoing: number[];
}

/**
 * Remembers message IDs of the current conversation per chat so that /clear
 * can delete them later. Incoming (user) and outgoing (bot) IDs are tracked
 * separately because Telegram only allows a bot to delete its own messages
 * everywhere, and incoming messages only in private chats.
 */
export class ConversationMessageTracker {
  private readonly chats = new Map<string, TrackedChat>();

  constructor(
    private readonly maxPerList: number = DEFAULT_MAX_PER_LIST,
    private readonly maxChats: number = DEFAULT_MAX_CHATS,
  ) {}

  recordIncoming(chatId: number, messageId: number): void {
    this.bucket(chatId).incoming.push(messageId);
    this.trim(chatId);
  }

  recordOutgoing(chatId: number, messageId: number): void {
    this.bucket(chatId).outgoing.push(messageId);
    this.trim(chatId);
  }

  takeIncoming(chatId: number): number[] {
    const bucket = this.chats.get(String(chatId));
    if (!bucket) return [];
    const ids = bucket.incoming;
    bucket.incoming = [];
    return ids;
  }

  takeOutgoing(chatId: number): number[] {
    const bucket = this.chats.get(String(chatId));
    if (!bucket) return [];
    const ids = bucket.outgoing;
    bucket.outgoing = [];
    return ids;
  }

  incomingCount(chatId: number): number {
    return this.chats.get(String(chatId))?.incoming.length ?? 0;
  }

  outgoingCount(chatId: number): number {
    return this.chats.get(String(chatId))?.outgoing.length ?? 0;
  }

  private bucket(chatId: number): TrackedChat {
    const key = String(chatId);
    let bucket = this.chats.get(key);
    if (!bucket) {
      if (this.chats.size >= this.maxChats) {
        const oldest = this.chats.keys().next();
        if (!oldest.done && oldest.value !== undefined) {
          this.chats.delete(oldest.value);
        }
      }
      bucket = { incoming: [], outgoing: [] };
      this.chats.set(key, bucket);
    }
    return bucket;
  }

  private trim(chatId: number): void {
    const bucket = this.chats.get(String(chatId));
    if (!bucket) return;
    if (bucket.incoming.length > this.maxPerList) {
      bucket.incoming.splice(0, bucket.incoming.length - this.maxPerList);
    }
    if (bucket.outgoing.length > this.maxPerList) {
      bucket.outgoing.splice(0, bucket.outgoing.length - this.maxPerList);
    }
  }
}

/**
 * Best-effort deletion of specific messages in a chat.
 *
 * Telegram rules (Bot API deleteMessage): every message must be less than 48h
 * old; bots can always delete their own outgoing messages; incoming messages
 * can only be deleted in private chats. Failures (already deleted, too old,
 * unsupported) are swallowed — clearing the internal conversation must never
 * fail because a message could not be deleted.
 */
export async function deleteTelegramMessages(
  ctx: Context,
  chatId: number,
  messageIds: number[],
  logger: Logger,
): Promise<number> {
  let deleted = 0;
  for (const messageId of messageIds) {
    try {
      await ctx.api.deleteMessage(chatId, messageId);
      deleted += 1;
    } catch (error) {
      logger.debug("Skipped message deletion during clear", {
        chatId,
        messageId,
        error: error instanceof Error ? error.message : String(error),
      });
    }
  }
  return deleted;
}
