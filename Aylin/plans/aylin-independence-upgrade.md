# Aylin Independence Upgrade — Plan

Goal: make Aylin feel like an independent fictional personality with initiative, moods,
optional questions, occasional tasks and controlled proactive messages — **without**
rewriting the conversation manager, memory, OpenRouter integration, personality or
Discord lifecycle.

Principle: extend existing components; no parallel conversation manager; no new LLM
calls in the hot path except what already exists (one chat completion per turn).

---

## 0. Baseline (verified before editing)

- `.\.venv\Scripts\python.exe -m unittest discover -s tests -t .` → **122 tests OK**
- `.\.venv\Scripts\python.exe test_continuity_units.py` → **4 tests OK**
- Re-run both after every phase.

## 1. Architecture inspected (files)

| Area | File(s) |
|---|---|
| Conversation manager | `brain/conversation_manager.py` |
| Response generation | `brain/response_generator.py`, `brain/llm_client.py` |
| Prompt/context | `brain/context_builder.py`, `personality/engine.py`, `personality/traits.py`, `prompts/system.txt` |
| Memory retrieval/injection | `memory/manager.py`, `memory/retriever.py`, `memory/ranker.py`, `memory/short_term.py`, `memory/summarizer.py` |
| Emotional state | `emotions/engine.py`, `emotions/states.py`, `emotions/transitions.py` |
| Scheduler | `scheduler/daily_routines.py`, `scheduler/proactive_messenger.py` |
| Discord events / lifecycle | `bot/client.py`, `bot/events.py`, `bot/typing_simulator.py`, `main.py` |
| DB / state persistence | `database/connection.py`, `database/migrations/init_schema.sql`, `database/repositories/*` |
| Config | `config/settings.py`, `.env`, `.env.example` |
| Wiring | `app/container.py` |

## 2. New components (small, single-responsibility)

1. **`brain/initiative.py`** — `ActionType` enum (RESPOND, CONTINUE, ASK, SHARE, TEASE,
   DISAGREE, SCOLD, COMFORT, JOKE, CHANGE_TOPIC, REMEMBER_AND_BRING_UP, GIVE_TASK,
   CHECK_TASK, END_NATURALLY), `InitiativeSignals` dataclass, `InitiativeDecision`
   (action, allow_question, style_hint, length_hint), `InitiativeEngine.decide(signals)
   -> InitiativeDecision`. Deterministic eligibility filters + weighted choice with an
   injectable `random.Random` for debuggability. Internal labels never leave the system
   prompt.
2. **`emotions/dimensions.py`** — `MoodDimensions` dataclass (energy, playfulness,
   warmth, irritation, curiosity, social_energy) with bounded, incremental evolution
   rules and prompt-section rendering (behaviour hints only, never "my mood is X").
3. **`scheduler/proactive_decision.py`** — `ProactiveDecisionEngine.decide(signals) ->
   Optional[ProactiveIntent]` where intent = (routine_type, reason). Returns `None`
   (silence) unless *all* gates pass and a real reason exists.
4. **`database/repositories/initiative_repo.py`** — initiative log + pending tasks CRUD
   (both new tables).

## 3. Schema additions (`init_schema.sql`, idempotent)

```sql
mood_dimensions(user_id PK, energy, playfulness, warmth, irritation,
                curiosity, social_energy, updated_at)
initiative_log(id PK, user_id, action, created_at)          -- recent-action history
pending_tasks(id PK, user_id, task_text, status, created_at, resolved_at)
```
`CREATE TABLE IF NOT EXISTS` runs on every `connect()` → no migration needed for the
existing `data/aylin.db`. Daily proactive count reuses existing `daily_routine_logs`
(count of all rows for today = total proactive/day).

## 4. Emotional continuity (extend, don't replace)

`EmotionEngine` gains:
- `get_dimensions/save_dimensions` (new table).
- `evolve_dimensions(user_id, user_message, recent_messages)` — deterministic bounded
  deltas: repeated teasing markers → `irritation↑ playfulness↑`; apology markers
  ("sorry", "mafi") → `irritation↓ warmth↑`; sad/emotional share → `warmth↑ energy↓
  playfulness↓`; positive share → `warmth↑ playfulness↑`. Slow decay toward baseline —
  never a reset.
- Fix continuity bug: `apply_time_influence` no longer overwrites `primary` when
  intensity < 0.4 (time-of-day only becomes/updates `secondary`). Prevents "mood resets
  every turn".
- `process_message` keeps its current behaviour otherwise (decay, triggers, persistence).

Dimensions feed the prompt through `EmotionStateData.to_prompt_section()` /
`PersonalityEngine._behavior_notes` as *behavioural* hints (irritable → mild scold
allowed; low energy → shorter replies), never as explicit mood announcements.

## 5. Initiative integration (inside existing flow)

`ConversationManager.handle_message` (unchanged signature) gains a step between
emotion processing and context build:

```
signals = (user_text, short_term, emotion, dimensions, recent_actions(repo),
           pending_task, memories, relationship, question/advice recency)
decision = initiative.decide(signals)
context  = context_builder.build_chat_context(..., initiative=decision)   # new optional arg
reply    = generator.generate_reply(context)                              # unchanged
repo.log_action(user_id, decision.action)                                 # after success
repo.record_task_if_needed(...)  # when action == GIVE_TASK
```

- `ContextBuilder` gets one extra internal system section
  ("## This Turn's Conversational Mode (internal — never mention)") that tells the model
  the chosen move, whether a question is welcome (default: **no**), and a length hint.
  All labels stay in the system prompt only.
- Anti-repeat rules: ASK ineligible if either of the last 2 actions was ASK; GIVE_TASK
  ineligible if one was given in the last 5 actions / 6 h; CHECK_TASK only when a
  pending task exists and ≥ `task_check` age; DISAGREE/SCOLD require model-independent
  triggers (claims to challenge / irritation ≥ threshold / skip-sleep-namaz mentions);
  CHANGE_TOPIC requires recent question fatigue; REMEMBER_AND_BRING_UP requires a
  retrieved memory.
- Fallback path (LLM failure) unchanged.

## 6. Response variation / prompt changes

- `ResponseGenerator._post_process`: drop the 200-char cut; cap at
  `settings.max_reply_length` (**default 300 → 900**); keep assistant-phrase stripping;
  add meta-language guards ("My emotional state…", "internal state…", "As an AI…",
  "I am designed to…") and a guard that strips any leaked mode-label lines
  (`^(RESPOND|ASK|TEASE|…)\s*:`). No question is ever appended.
- `ContextBuilder` "Response Requirements": explicitly allow reaction-only, short ack,
  statement, disagreement, topic change, longer emotional replies; questions optional;
  vary length; no mandatory task/advice/care line.
- `prompts/system.txt`: **append** (never remove existing sections) —
  "You Have Your Own Initiative" (14 moves, choose one, don't announce), "Questions Are
  Optional", "Occasional Tasks", "Language Mix (Roman Urdu default, occasional Gen-Z /
  millennial / English, `tum`, no slang spam)", "No Care-Bot Patterns", "Length Variety",
  "Never expose internal modes". Existing warmth/affection/Roman-Urdu content untouched.

## 7. Proactive conversation (real decision + real Discord path)

`DailyRoutineScheduler._tick` restructured:

```
signals = (now, last_interaction_at, last_proactive_at, proactive_count_today,
           quiet_hours(configured), enabled, dimensions, pending_task,
           recent_memories, active_conversation?)
intent = proactive_engine.decide(signals)
if intent is None: return            # silence is valid
proactive_messenger.send_routine(intent.routine_type)   # existing Discord path
```

Gates (all must pass): `proactive_enabled` **and** `proactive_messages_enabled`;
not in quiet hours (`23:30`–`08:00` configured); ≥ `PROACTIVE_MIN_COOLDOWN_MINUTES`
(90) since `users.last_proactive_at` (persisted → restart-safe); daily count from
`daily_routine_logs` < `PROACTIVE_MAX_PER_DAY` (3); ≥ `PROACTIVE_MIN_IDLE_MINUTES` (25)
since `last_interaction_at` (never right after / while Taha is talking).

Reasons (need ≥1, else `None`): `morning`/`evening` hour windows (existing),
`task_check` (open pending task, age ≥ 90 min), `revisit` (relevant high-importance
memory not recently used), `idle` (≥ `IDLE_PROACTIVE_MINUTES`), `thought` (low-probability
spontaneous gate, curiosity/social_energy ≥ threshold, longer cooldown). Every decision
and every skip reason is logged.

`ConversationManager.PROACTIVE_PROMPTS` extended with `thought`, `revisit`, `task_check`
(reusing existing generate + `routine_sent_today` duplicate guard). **Fix:** proactive
generation currently calls `set_emotion()` which wipes state → change to read the current
emotion state (continuity). Route unchanged:
`ProactiveMessenger.get_dm_channel()` (DISCORD_DM_CHANNEL_ID or owner DM) →
`send_proactive_to_channel → typing_simulator → channel.send`.

## 8. Settings (env-configurable, added to `.env.example`)

```
PROACTIVE_ENABLED=true
PROACTIVE_MIN_COOLDOWN_MINUTES=90
PROACTIVE_MAX_PER_DAY=3
PROACTIVE_QUIET_HOURS_START=23:30
PROACTIVE_QUIET_HOURS_END=08:00
PROACTIVE_MIN_IDLE_MINUTES=25
PROACTIVE_TASK_CHECK_MINUTES=90
```
Plus `MAX_REPLY_LENGTH` default 300 → 900. `utils.time_utils.is_quiet_hours` takes the
configured times (no hardcoded 01:00–07:00).

## 9. Wiring

`app/container.py`: build `InitiativeEngine`, `ProactiveDecisionEngine`,
`InitiativeRepository`; pass into `ConversationManager` (2 new optional-with-default
ctor args so existing call sites/tests keep working) and `DailyRoutineScheduler`.
No changes to `bot/client.py`, `bot/events.py`, `main.py`, voice modules, model name,
or bot identity.

## 10. Tests (unittest, offline, no API)

New, under `tests/` (discovered by `-m unittest discover -s tests -t .`):

- `tests/test_initiative.py` — variety of actions across signal sets; non-question
  actions (`TEASE/DISAGREE/SCOLD/END_NATURALLY/CHANGE_TOPIC`) set `allow_question=False`;
  ASK suppressed after recent ASKs; GIVE_TASK needs actionable context + not recent;
  CHECK_TASK only with pending task; labels never rendered into user-visible text;
  seeded RNG determinism.
- `tests/test_mood_dimensions.py` — dimensions evolve incrementally (no reset);
  primary emotion survives multiple turns (time-influence no longer overwrites);
  apology lowers irritation; teasing raises it; persistence across a reconnect.
- `tests/test_response_variation.py` — `_post_process` keeps short *and* long replies
  (no 200-char cut), enforces `max_reply_length`, strips meta language and leaked
  labels, never forces a trailing question.
- `tests/test_proactive_decision.py` — cooldown, daily limit, quiet hours, active
  conversation, no-reason → `None`, `last_proactive_at` persisted (temp DB).
- `tests/test_proactive_discord_path.py` — scheduler tick → decision →
  conversation manager generate (stubbed generator) → `ProactiveMessenger` → fake
  channel `.send()` called with real text (proves requirement 19 end-to-end).
- Regression: full discovery suite + `test_continuity_units.py`.

## 11. Verification / deliverable report

Run: discovery suite, `test_continuity_units.py`, import smoke test
(`python -c "import main"` / container build with debug settings), and report the
10-point deliverable (files inspected/changed, new components, how initiative /
emotional continuity / proactive works, config, Discord routing, test results,
limitations).

## Limitations to disclose

- Initiative decisions are heuristic (rule + weighted sampling), not model-judged — chosen
  for debuggability/safety per spec.
- "Advice recently given" is approximated by action history rather than a semantic
  classifier.
- Task completion detection is keyword-based ("done/hogaya/…"); CHECK_TASK marks the
  task checked, not automatically resolved.
- Spontaneous `thought` messages use RNG gated by cooldowns — intentionally low
  frequency and logged.
- Prompt-level behaviour (actual wording/variation) still depends on the hosted model;
  tests assert structure and invariants, not specific phrasings.
