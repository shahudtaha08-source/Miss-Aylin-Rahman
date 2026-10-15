-- Aylin Rahman AI Companion - Initial Schema
-- SQLite with WAL mode for concurrent reads

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,
    current_mood TEXT NOT NULL DEFAULT 'thoughtful',
    relationship_level REAL NOT NULL DEFAULT 0.5,
    last_interaction_at TEXT,
    last_proactive_at TEXT,
    total_messages INTEGER NOT NULL DEFAULT 0,
    preferences TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
    content TEXT NOT NULL,
    channel_id INTEGER,
    emotion TEXT,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_conversations_user_created
    ON conversations(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS long_term_memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'fact',
    importance REAL NOT NULL DEFAULT 0.5,
    access_count INTEGER NOT NULL DEFAULT 0,
    last_accessed_at TEXT,
    source_message_id INTEGER,
    embedding_hint TEXT,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE,
    FOREIGN KEY (source_message_id) REFERENCES conversations(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_memories_user_importance
    ON long_term_memories(user_id, importance DESC, is_active);

CREATE TABLE IF NOT EXISTS emotion_states (
    user_id INTEGER PRIMARY KEY,
    primary_emotion TEXT NOT NULL,
    intensity REAL NOT NULL DEFAULT 0.5,
    secondary_emotion TEXT,
    secondary_intensity REAL NOT NULL DEFAULT 0.0,
    triggers TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS daily_routine_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    routine_type TEXT NOT NULL,
    sent_at TEXT NOT NULL DEFAULT (datetime('now')),
    message_content TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_routine_user_type_date
    ON daily_routine_logs(user_id, routine_type, sent_at DESC);

CREATE TABLE IF NOT EXISTS conversation_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    summary TEXT NOT NULL,
    message_count INTEGER NOT NULL,
    period_start TEXT NOT NULL,
    period_end TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mood_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    mood TEXT NOT NULL,
    intensity REAL NOT NULL DEFAULT 0.5,
    recorded_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_mood_history_user
    ON mood_history(user_id, recorded_at DESC);

-- Companion mood dimensions. Separate from emotion_states (which holds the
-- primary/secondary EmotionType) so behaviour variation can evolve
-- incrementally with continuity instead of being reset per turn.
CREATE TABLE IF NOT EXISTS mood_dimensions (
    user_id INTEGER PRIMARY KEY,
    energy REAL NOT NULL DEFAULT 0.6,
    playfulness REAL NOT NULL DEFAULT 0.6,
    warmth REAL NOT NULL DEFAULT 0.8,
    irritation REAL NOT NULL DEFAULT 0.1,
    curiosity REAL NOT NULL DEFAULT 0.6,
    social_energy REAL NOT NULL DEFAULT 0.6,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

-- Recent conversational actions chosen by the initiative layer. Used to stop
-- Aylin repeating the same move (question -> question -> question).
CREATE TABLE IF NOT EXISTS initiative_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_initiative_user_created
    ON initiative_log(user_id, created_at DESC);

-- Small lightweight tasks Aylin gives Taha, optionally checked later.
CREATE TABLE IF NOT EXISTS pending_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    task_text TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'checked', 'done', 'dropped')),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_pending_tasks_user_status
    ON pending_tasks(user_id, status, created_at DESC);
