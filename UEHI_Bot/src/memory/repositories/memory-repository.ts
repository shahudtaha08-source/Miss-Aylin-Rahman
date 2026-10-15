export interface MemoryRecord {
  id: string;
  userId: string;
  content: string;
  kind: string;
  tags: string[];
  createdAt: string;
  updatedAt: string;
}

export interface CreateMemoryInput {
  content: string;
  kind?: string;
  tags?: string[];
}

export interface UpdateMemoryInput {
  content?: string;
  kind?: string;
  tags?: string[];
}

export interface MemoryRepository {
  readonly backend: string;
  ensureUser(telegramUserId: string, displayName: string, username?: string): Promise<void>;
  create(userId: string, input: CreateMemoryInput): Promise<MemoryRecord>;
  findById(userId: string, id: string): Promise<MemoryRecord | null>;
  list(userId: string): Promise<MemoryRecord[]>;
  search(userId: string, query: string, limit: number): Promise<MemoryRecord[]>;
  update(userId: string, id: string, patch: UpdateMemoryInput): Promise<MemoryRecord | null>;
  delete(userId: string, id: string): Promise<boolean>;
  clear(userId: string): Promise<number>;
}