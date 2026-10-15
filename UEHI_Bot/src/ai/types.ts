export type ChatRole = "system" | "user" | "assistant";

export interface ChatMessage {
  role: ChatRole;
  content: string;
}

export interface AIService {
  readonly configured: boolean;
  chat(messages: ChatMessage[]): Promise<string>;
}