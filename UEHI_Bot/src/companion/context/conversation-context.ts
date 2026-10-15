import type { ChatMessage } from "../../ai/types";

const SESSION_START_PREVIEW_LENGTH = 160;

export class ConversationContext {
  private readonly items: ChatMessage[] = [];
  private sessionStart: string | undefined;

  constructor(private readonly maxMessages: number) {}

  add(role: ChatMessage["role"], content: string): void {
    const trimmed = content.trim();
    this.items.push({ role, content: trimmed });
    if (role === "user" && this.sessionStart === undefined) {
      this.sessionStart = preview(trimmed);
    }
    const overflow = this.items.length - this.maxMessages;
    if (overflow > 0) {
      this.items.splice(0, overflow);
    }
  }

  toApiMessages(): ChatMessage[] {
    return this.items.map((message) => ({ role: message.role, content: message.content }));
  }

  get firstUserMessage(): string | undefined {
    return this.sessionStart;
  }

  get size(): number {
    return this.items.length;
  }

  clear(): void {
    this.items.length = 0;
    this.sessionStart = undefined;
  }
}

function preview(text: string): string {
  return text.length > SESSION_START_PREVIEW_LENGTH
    ? `${text.slice(0, SESSION_START_PREVIEW_LENGTH)}...`
    : text;
}
