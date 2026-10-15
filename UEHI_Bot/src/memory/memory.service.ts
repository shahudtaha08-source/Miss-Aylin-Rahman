import { InputValidationError, DataStoreError } from "../app/errors/app-errors";
import type {
  CreateMemoryInput,
  MemoryRecord,
  MemoryRepository,
  UpdateMemoryInput,
} from "./repositories/memory-repository";

const MAX_MEMORY_LENGTH = 2_000;

export interface MemoryServiceOptions {
  repository: MemoryRepository;
}

export class MemoryService {
  readonly backend: string;

  constructor(
    private readonly repository: MemoryRepository,
    private readonly maxLength = MAX_MEMORY_LENGTH,
  ) {
    this.backend = repository.backend;
  }

  async ensureUser(telegramUserId: string, displayName: string, username?: string): Promise<void> {
    await this.repository.ensureUser(telegramUserId, displayName, username);
  }

  async create(telegramUserId: string, input: CreateMemoryInput): Promise<MemoryRecord> {
    const content = validateContent(input.content, this.maxLength);
    return this.repository.create(telegramUserId, { ...input, content });
  }

  async findById(telegramUserId: string, id: string): Promise<MemoryRecord | null> {
    if (!validId(id)) {
      throw new InputValidationError("Please provide the memory ID to look up.");
    }
    return this.repository.findById(telegramUserId, id);
  }

  async list(telegramUserId: string): Promise<MemoryRecord[]> {
    return this.repository.list(telegramUserId);
  }

  async listRelevant(telegramUserId: string, query: string, limit = 5): Promise<MemoryRecord[]> {
    const trimmed = query.trim();
    if (trimmed.length === 0) return [];
    return this.repository.search(telegramUserId, trimmed.slice(0, 200), limit);
  }

  async listForPrompt(telegramUserId: string, query: string, limit = 5): Promise<MemoryRecord[]> {
    const relevant = await this.listRelevant(telegramUserId, query, limit);
    if (relevant.length >= limit) return relevant;

    const seen = new Set(relevant.map((memory) => memory.id));
    const recent = await this.list(telegramUserId);
    for (const memory of recent) {
      if (relevant.length >= limit) break;
      if (seen.has(memory.id)) continue;
      seen.add(memory.id);
      relevant.push(memory);
    }
    return relevant;
  }

  async update(telegramUserId: string, id: string, patch: UpdateMemoryInput): Promise<MemoryRecord | null> {
    if (!validId(id)) {
      throw new InputValidationError("Please provide the memory ID to update.");
    }
    let content = patch.content;
    let kind = patch.kind;
    if (content !== undefined) content = validateContent(content, this.maxLength);
    if (kind !== undefined) {
      const normalized = kind.trim();
      if (normalized.length === 0) {
        throw new InputValidationError("Memory kind cannot be empty.");
      }
      kind = normalized;
    }
    const updateInput: UpdateMemoryInput = {};
    if (content !== undefined) updateInput.content = content;
    if (kind !== undefined) updateInput.kind = kind;
    if (patch.tags !== undefined) updateInput.tags = patch.tags;
    return this.repository.update(telegramUserId, id, updateInput);
  }

  async delete(telegramUserId: string, id: string): Promise<boolean> {
    if (!validId(id)) {
      throw new InputValidationError("Please provide the memory ID to delete.");
    }
    return this.repository.delete(telegramUserId, id);
  }

  async clear(telegramUserId: string): Promise<number> {
    try {
      return await this.repository.clear(telegramUserId);
    } catch (error) {
      throw new DataStoreError(`Failed to clear memories: ${errorMessage(error)}`);
    }
  }
}

function validateContent(content: string, maxLength: number): string {
  const trimmed = content.trim();
  if (trimmed.length === 0) {
    throw new InputValidationError("Memory content cannot be empty.");
  }
  if (trimmed.length > maxLength) {
    throw new InputValidationError(`Memory content is too long (max ${maxLength} characters).`);
  }
  return trimmed;
}

function validId(id: string): boolean {
  return id.trim().length > 0;
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}