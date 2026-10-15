import type {
  CreateMemoryInput,
  MemoryRecord,
  MemoryRepository,
  UpdateMemoryInput,
} from "./memory-repository";

export class InMemoryMemoryRepository implements MemoryRepository {
  readonly backend = "in-memory";
  private readonly store = new Map<string, MemoryRecord[]>();
  private nextId = 1;

  async ensureUser(_telegramUserId: string, _displayName: string, _username?: string): Promise<void> {
    // No-op: in-memory storage does not need a users table.
  }

  private listRaw(userId: string): MemoryRecord[] {
    return this.store.get(userId) ?? [];
  }

  private copy(record: MemoryRecord): MemoryRecord {
    return { ...record, tags: [...record.tags] };
  }

  async create(userId: string, input: CreateMemoryInput): Promise<MemoryRecord> {
    const now = new Date().toISOString();
    const record: MemoryRecord = {
      id: String(this.nextId++),
      userId,
      content: input.content,
      kind: input.kind ?? "fact",
      tags: input.tags ?? [],
      createdAt: now,
      updatedAt: now,
    };
    const existing = this.listRaw(userId);
    existing.push(record);
    this.store.set(userId, existing);
    return this.copy(record);
  }

  async findById(userId: string, id: string): Promise<MemoryRecord | null> {
    const record = this.listRaw(userId).find((item) => item.id === id);
    return record ? this.copy(record) : null;
  }

  async list(userId: string): Promise<MemoryRecord[]> {
    const records = this.listRaw(userId).slice().sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));
    return records.map((r) => this.copy(r));
  }

  async search(userId: string, query: string, limit: number): Promise<MemoryRecord[]> {
    const terms = tokenize(query);
    if (terms.length === 0) return [];
    const scored = this.listRaw(userId)
      .map((record) => {
        const haystack = tokenize(`${record.content} ${record.tags.join(" ")}`);
        let score = 0;
        for (const term of terms) {
          if (haystack.includes(term)) score += 1;
        }
        return { record, score };
      })
      .filter((entry) => entry.score > 0)
      .sort((a, b) => b.score - a.score || b.record.updatedAt.localeCompare(a.record.updatedAt));
    return scored.slice(0, limit).map((entry) => this.copy(entry.record));
  }

  async update(userId: string, id: string, patch: UpdateMemoryInput): Promise<MemoryRecord | null> {
    const records = this.listRaw(userId);
    const index = records.findIndex((item) => item.id === id);
    if (index === -1) return null;
    const current = records[index] as MemoryRecord;
    const updated: MemoryRecord = {
      ...current,
      content: patch.content ?? current.content,
      kind: patch.kind ?? current.kind,
      tags: patch.tags ?? current.tags,
      updatedAt: new Date().toISOString(),
    };
    records[index] = updated;
    this.store.set(userId, records);
    return this.copy(updated);
  }

  async delete(userId: string, id: string): Promise<boolean> {
    const records = this.listRaw(userId);
    const index = records.findIndex((item) => item.id === id);
    if (index === -1) return false;
    records.splice(index, 1);
    this.store.set(userId, records);
    return true;
  }

  async clear(userId: string): Promise<number> {
    const count = this.listRaw(userId).length;
    this.store.delete(userId);
    return count;
  }
}

function tokenize(text: string): string[] {
  return text
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0);
}