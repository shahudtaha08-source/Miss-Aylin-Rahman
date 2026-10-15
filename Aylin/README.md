# Aylin Rahman — Discord AI Companion

Production-ready Discord AI companion with long-term memory, personality engine, emotion system, and proactive conversation capabilities.

## Architecture

```
Aylin/
├── app/              # Dependency injection container
├── bot/              # Discord client, events, typing simulation
├── brain/            # LLM client, context builder, conversation manager
├── personality/      # Personality traits and dynamic modulation
├── memory/           # Short-term, long-term, extraction, ranking
├── emotions/         # Emotional state machine with decay
├── scheduler/        # Daily routines and proactive messaging
├── database/         # SQLite schema, repositories
├── voice/            # Future-ready TTS interface
├── config/           # Pydantic settings
├── prompts/          # System and task prompts
├── utils/            # Logging, text processing, time utilities
├── main.py           # Application entry point
└── requirements.txt
```

## Features

| Feature | Status |
|---------|--------|
| Discord DM integration | ✅ |
| OpenRouter LLM (Gemini, Llama, etc.) | ✅ |
| Short-term conversation memory | ✅ |
| Long-term memory with LLM extraction | ✅ |
| Memory retrieval and ranking | ✅ |
| Conversation summarization | ✅ |
| Personality engine (Roman Urdu + English) | ✅ |
| Emotion engine (9 states) | ✅ |
| Typing delay simulation | ✅ |
| Proactive morning/evening messages | ✅ |
| Idle conversation initiation | ✅ |
| Image understanding (vision model) | ✅ |
| Voice support | 🔜 Stub ready |
| Mood tracking | ✅ |

## Quick Start

### 1. Prerequisites

- Python 3.11+
- Discord Bot Token ([Discord Developer Portal](https://discord.com/developers/applications))
- OpenRouter API Key ([OpenRouter](https://openrouter.ai/))

### 2. Setup

```bash
cd Aylin
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env

# Linux/macOS
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

> **Always invoke the virtual environment's interpreter by path.**
> Plain `python` may resolve to a different global installation, which will not
> see packages installed in `.venv`. This matters for Discord voice: a global
> interpreter reports `RuntimeError: PyNaCl library needed in order to use
> voice` even when PyNaCl is installed correctly in `.venv`.
>
> Activating the venv (`.\.venv\Scripts\activate`) also works, but the explicit
> path below is unambiguous and is what the commands in this README use.

### 3. Configure `.env`

```env
DISCORD_TOKEN=your_bot_token
DISCORD_OWNER_ID=your_discord_user_id
OPENROUTER_API_KEY=your_openrouter_key
OPENROUTER_MODEL=google/gemini-2.0-flash-001
SCHEDULER_TIMEZONE=Asia/Karachi
```

**Discord Bot Setup:**
1. Create application at Discord Developer Portal
2. Enable **Message Content Intent** under Bot settings
3. Invite bot with permissions: `Send Messages`, `Read Message History`
4. DM the bot once after it starts (or set `DISCORD_DM_CHANNEL_ID`)

For voice (`!tts_chatterbox`) the bot additionally needs **Connect**, **Speak**,
and **View Channel** on the target voice channel. `discord.py[voice]` in
`requirements.txt` supplies the PyNaCl and davey libraries the voice handshake
requires; verify them with:

```bash
.\.venv\Scripts\python.exe -c "from discord.voice_client import has_nacl, has_dave; print('has_nacl=', has_nacl, 'has_dave=', has_dave)"
```

### 4. Run

Always use the project venv interpreter, not bare `python`:

```bash
# Windows (PowerShell)
.\.venv\Scripts\python.exe main.py

# Linux/macOS
.venv/bin/python main.py
```

Run the test suite the same way:

```bash
.\.venv\Scripts\python.exe -m unittest discover -s tests -t .
```

### 5. Chatterbox TTS service (separate process)

`!tts_chatterbox` needs the Chatterbox HTTP service running as a **second
process** on port `8001` (matches `CHATTERBOX_TTS_URL` in `.env`):

```bash
# from the project root
.\.venv\Scripts\python.exe -m uvicorn services.chatterbox.app:app --host 127.0.0.1 --port 8001
```

**The two processes use different interpreters on purpose:**

| Process | Interpreter | Needs | Why |
|---|---|---|---|
| Aylin bot | `.\.venv\Scripts\python.exe` | `discord.py[voice]`, PyNaCl, davey | Discord voice handshake |
| Chatterbox | `python` (global) | `torch`, `chatterbox-tts`, `fastapi`, `uvicorn` | ML model + HTTP server |

The ML stack (`torch`, `chatterbox`) is installed in the **global** interpreter
and is not in `.venv`, while PyNaCl/davey are installed in **`.venv`** and not
globally. Installing either set into the wrong interpreter breaks the feature it
belongs to. Confirm which interpreter you are on with:

```bash
.\.venv\Scripts\python.exe -c "import sys; print(sys.executable)"
```

## Module Overview

### `bot/` — Discord Integration
- `client.py` — Bot client with intents
- `events.py` — Message handling, owner-only DMs
- `typing_simulator.py` — Human-like typing delays

### `brain/` — AI Layer
- `llm_client.py` — OpenRouter async HTTP client
- `context_builder.py` — Assembles system prompt + history + memories
- `response_generator.py` — Reply generation, memory extraction, summarization
- `conversation_manager.py` — Central orchestrator

### `memory/` — Memory System
- `short_term.py` — Recent message window (configurable limit)
- `long_term.py` — Persistent memory store
- `extractor.py` — LLM-based important memory extraction
- `retriever.py` — Keyword-based memory search
- `ranker.py` — Importance + recency + relevance scoring
- `summarizer.py` — Periodic conversation compression

### `emotions/` — Emotion Engine
- 9 states: Happy, Curious, Playful, Sleepy, Excited, Worried, Thoughtful, Romantic, Embarrassed
- Time-based influence (sleepy at night, curious during day)
- Message stimulus detection
- Intensity decay over time

### `personality/` — Personality Engine
- Dynamic trait modulation based on emotion and relationship level
- Behavior notes injected into system prompt
- Follow-up question suggestions

### `scheduler/` — Proactive Messaging
- Morning greeting (default 8 AM)
- Evening check-in (default 9 PM)
- Idle reach-out (default after 3 hours)
- Quiet hours (1 AM – 7 AM)

## Configuration Reference

| Variable | Default | Description |
|----------|---------|-------------|
| `SHORT_TERM_MESSAGE_LIMIT` | 20 | Recent messages in context |
| `LONG_TERM_MEMORY_TOP_K` | 8 | Memories injected per reply |
| `MEMORY_IMPORTANCE_THRESHOLD` | 0.55 | Min score to store memory |
| `TYPING_DELAY_MIN_MS` | 800 | Minimum typing delay |
| `TYPING_DELAY_MAX_MS` | 3500 | Maximum typing delay |
| `IDLE_PROACTIVE_MINUTES` | 180 | Minutes before idle message |
| `PROACTIVE_MESSAGES_ENABLED` | true | Enable/disable scheduler |

## Design Principles

- **Single Responsibility** — Each module owns one concern
- **Dependency Injection** — Wired via `app/container.py`
- **Repository Pattern** — Database access isolated in repositories
- **Async Throughout** — Non-blocking I/O for Discord and LLM
- **Future-Ready** — Voice and vision interfaces abstracted

## Extending

### Add a Voice Provider

Implement `voice/interface.py` → `VoiceProvider` abstract class:

```python
from voice.interface import VoiceProvider, VoiceRequest, VoiceResponse

class ElevenLabsProvider(VoiceProvider):
    async def synthesize(self, request: VoiceRequest) -> VoiceResponse:
        ...
```

Wire in `app/container.py`.

### Swap LLM Model

Change `OPENROUTER_MODEL` in `.env`. Supports any OpenRouter model:
- `google/gemini-2.0-flash-001`
- `anthropic/claude-3.5-sonnet`
- `meta-llama/llama-3.1-70b-instruct`

## License

Private project — Aylin Rahman AI Companion for Taha Shahud.
