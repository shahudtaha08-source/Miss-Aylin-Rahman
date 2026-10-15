import type { ChatMessage, AIService } from "../ai/types";
import type { Logger } from "../app/logging/logger";
import { AIServiceError, InputValidationError } from "../app/errors/app-errors";
import type { Personality } from "./personality/personality";
import { buildSystemPrompt } from "./personality/system-prompt";
import type { ContextManager } from "./context/context-manager";
import type { MemoryService } from "../memory/memory.service";
import type { MemoryRecord } from "../memory/repositories/memory-repository";
import type { ProfileService } from "../memory/profile.service";
import type { ProfilePreferences } from "../memory/repositories/profile-repository";

const MAX_USER_TEXT = 3_000;
const MAX_MEMORIES_IN_PROMPT = 5;
const DEV_RESPONSE_PREVIEW_LENGTH = 120;
const MAX_EXPLICIT_MEMORY_LENGTH = 500;

const REMEMBER_PATTERNS: RegExp[] = [
  /^(?:just\s+)?(?:please\s+)?remember\s+that\s+(.+)$/i,
  /^(?:just\s+)?remember\s*[:\-]\s*(.+)$/i,
  /^please\s+remember\s+(.+)$/i,
  /^(?:don'?t|do\s+not)\s+forget\s+(?:that\s+)?(.+)$/i,
  /^(?:just\s+)?remember\s+(?!when\b|what\b|if\b|how\b|why\b|who\b|where\b|whether\b)(.+)$/i,
];

export interface UserIdentity {
  userId: string;
  displayName: string;
  username: string | undefined;
}

export type ForgetStatus = "empty" | "deleted" | "not-found" | "ambiguous";

export interface ForgetResult {
  status: ForgetStatus;
  memory?: MemoryRecord;
  candidates?: MemoryRecord[];
}

export interface CompanionServiceOptions {
  ai: AIService;
  contextManager: ContextManager;
  memoryService: MemoryService;
  profileService: ProfileService;
  personality: Personality;
  logger: Logger;
}

export class CompanionService {
  private readonly ai: AIService;
  private readonly contextManager: ContextManager;
  private readonly memoryService: MemoryService;
  private readonly profileService: ProfileService;
  private readonly personality: Personality;
  private readonly logger: Logger;

  constructor(options: CompanionServiceOptions) {
    this.ai = options.ai;
    this.contextManager = options.contextManager;
    this.memoryService = options.memoryService;
    this.profileService = options.profileService;
    this.personality = options.personality;
    this.logger = options.logger;
  }

  get aiConfigured(): boolean {
    return this.ai.configured;
  }

  get memoryBackend(): string {
    return this.memoryService.backend;
  }

  get profileBackend(): string {
    return this.profileService.backend;
  }

  async generateReply(user: UserIdentity, text: string): Promise<string> {
    const normalized = validateUserText(text);
    const context = this.contextManager.get(user.userId);
    context.add("user", normalized);

    await this.captureRequestedMemory(user, normalized);

    if (!this.ai.configured) {
      this.logger.info("AI not configured; returning development response", { userId: user.userId });
      const response = developmentResponse(normalized);
      context.add("assistant", response);
      return response;
    }

    await this.memoryService.ensureUser(user.userId, user.displayName, user.username);
    const [profile, memories] = await Promise.all([
      this.profileService.get(user.userId),
      this.memoryService.listForPrompt(user.userId, normalized, MAX_MEMORIES_IN_PROMPT),
    ]);

    const systemPrompt = buildSystemPrompt(this.personality, {
      memories: memories.map((memory) => memory.content),
      user: {
        displayName: user.displayName,
        username: user.username,
        preferences: profile,
      },
      conversation: {
        sessionStart: context.firstUserMessage,
        messageCount: context.size,
      },
    });

    const messages: ChatMessage[] = [
      { role: "system", content: systemPrompt },
      ...context.toApiMessages(),
    ];

    const reply = (await this.ai.chat(messages)).trim();
    if (reply.length === 0) {
      throw new AIServiceError("The AI service returned an empty response.");
    }

    context.add("assistant", reply);
    return reply;
  }

  resetConversation(userId: string): void {
    this.contextManager.reset(userId);
  }

  private async captureRequestedMemory(user: UserIdentity, text: string): Promise<void> {
    const content = captureMemoryRequest(text);
    if (content === null) return;
    try {
      await this.memoryService.ensureUser(user.userId, user.displayName, user.username);
      const existing = await this.memoryService.list(user.userId);
      if (existing.some((memory) => memory.content === content)) return;
      await this.memoryService.create(user.userId, { content });
      this.logger.info("Stored an explicitly requested memory", { userId: user.userId });
    } catch (error) {
      this.logger.warn("Failed to store an explicitly requested memory", {
        userId: user.userId,
        error: error instanceof Error ? error.message : String(error),
      });
    }
  }

  hasConversation(userId: string): boolean {
    return this.contextManager.has(userId);
  }

  async remember(user: UserIdentity, content: string): Promise<MemoryRecord> {
    await this.memoryService.ensureUser(user.userId, user.displayName, user.username);
    return this.memoryService.create(user.userId, { content });
  }

  async listMemories(userId: string): Promise<MemoryRecord[]> {
    return this.memoryService.list(userId);
  }

  async updateMemory(userId: string, id: string, content: string): Promise<MemoryRecord | null> {
    return this.memoryService.update(userId, id, { content });
  }

  async forgetMemory(userId: string, reference: string): Promise<ForgetResult> {
    const trimmed = reference.trim();
    if (trimmed.length === 0) {
      return { status: "empty" };
    }

    if (/^\d+$/.test(trimmed)) {
      const byId = await this.memoryService.findById(userId, trimmed);
      if (byId) {
        await this.memoryService.delete(userId, byId.id);
        return { status: "deleted", memory: byId };
      }
    }

    const needle = trimmed.toLowerCase();
    const matches = (await this.memoryService.list(userId)).filter((memory) =>
      memory.content.toLowerCase().includes(needle),
    );

    if (matches.length === 1) {
      const [match] = matches;
      await this.memoryService.delete(userId, match!.id);
      return { status: "deleted", memory: match! };
    }
    if (matches.length > 1) {
      return { status: "ambiguous", candidates: matches };
    }
    return { status: "not-found" };
  }

  async clearMemories(userId: string): Promise<number> {
    return this.memoryService.clear(userId);
  }

  async getProfile(userId: string): Promise<ProfilePreferences> {
    return this.profileService.get(userId);
  }

  async setProfile(user: UserIdentity, key: string, value: string): Promise<ProfilePreferences> {
    await this.memoryService.ensureUser(user.userId, user.displayName, user.username);
    return this.profileService.set(user.userId, key, value);
  }

  async removeProfile(user: UserIdentity, key: string): Promise<boolean> {
    await this.memoryService.ensureUser(user.userId, user.displayName, user.username);
    return this.profileService.remove(user.userId, key);
  }
}

export function captureMemoryRequest(text: string): string | null {
  for (const pattern of REMEMBER_PATTERNS) {
    const match = pattern.exec(text);
    const captured = match?.[1]?.replace(/\s+/g, " ").trim();
    if (captured === undefined || captured.length < 3) continue;
    if (captured.includes("?")) continue;
    if (captured.length > MAX_EXPLICIT_MEMORY_LENGTH) continue;
    return captured;
  }
  return null;
}

function validateUserText(text: string): string {
  const trimmed = text.trim();
  if (trimmed.length === 0) {
    throw new InputValidationError("Please send a non-empty message.");
  }
  if (trimmed.length > MAX_USER_TEXT) {
    throw new InputValidationError(`Message is too long (max ${MAX_USER_TEXT} characters).`);
  }
  return trimmed;
}

function developmentResponse(normalized: string): string {
  const preview =
    normalized.length > DEV_RESPONSE_PREVIEW_LENGTH
      ? `${normalized.slice(0, DEV_RESPONSE_PREVIEW_LENGTH)}...`
      : normalized;
  return [
    "[Temporary development response — the AI engine is not configured yet.]",
    "",
    `I received your message: "${preview}"`,
    `To make UEHI respond properly, set OPENROUTER_API_KEY and OPENROUTER_MODEL in the environment and restart.`,
  ].join("\n");
}
