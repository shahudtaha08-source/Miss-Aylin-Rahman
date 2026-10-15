import { ConversationContext } from "./conversation-context";

export class ContextManager {
  private readonly sessions = new Map<string, ConversationContext>();

  constructor(
    private readonly maxMessages: number,
    private readonly maxSessions = 10_000,
  ) {}

  get(userKey: string): ConversationContext {
    let session = this.sessions.get(userKey);
    if (!session) {
      this.evictIfNeeded();
      session = new ConversationContext(this.maxMessages);
      this.sessions.set(userKey, session);
    }
    return session;
  }

  has(userKey: string): boolean {
    return this.sessions.has(userKey);
  }

  reset(userKey: string): void {
    this.sessions.delete(userKey);
  }

  get sessionCount(): number {
    return this.sessions.size;
  }

  private evictIfNeeded(): void {
    if (this.sessions.size < this.maxSessions) return;
    const oldestKey = this.sessions.keys().next();
    if (!oldestKey.done && oldestKey.value !== undefined) {
      this.sessions.delete(oldestKey.value);
    }
  }
}