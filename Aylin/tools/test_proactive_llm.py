"""Safe real-model test for Phase 3 meaningfully-natural proactive initiation.

Runs a SMALL number of real OpenRouter calls through the production
``ConversationManager.generate_proactive_message`` path (same prompts, same
gates, same quality guards) but NEVER sends anything to Discord — there is no
Discord client here at all. Each scenario prints what would have happened.

    .venv\\Scripts\\python.exe tools\\test_proactive_llm.py

Scenarios:
  A  no genuine context  -> expect silence or a very short natural line
  B  unfinished thread   -> expect a natural callback reference
  C  relevant memory     -> expect a natural follow-up
  D  recent conversation -> decision gate blocks it (no LLM call needed)
"""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from brain.context_builder import ContextBuilder  # noqa: E402
from brain.conversation_manager import ConversationManager  # noqa: E402
from brain.llm_client import LLMClient  # noqa: E402
from brain.response_generator import ResponseGenerator  # noqa: E402
from config.settings import Settings  # noqa: E402
from database.connection import DatabaseConnection  # noqa: E402
from database.repositories.initiative_repo import InitiativeRepository  # noqa: E402
from database.repositories.user_repo import UserRepository  # noqa: E402
from emotions.engine import EmotionEngine  # noqa: E402
from memory.manager import MemoryManager  # noqa: E402
from personality.engine import PersonalityEngine  # noqa: E402
from scheduler.proactive_decision import ProactiveDecisionEngine, ProactiveSignals  # noqa: E402

USER_ID = 31337

_DEBUG_LOG = Path(r"C:\Users\shahu\AppData\Local\Temp\opencode\proactive_tool.log")


def _checkpoint(msg: str) -> None:
    import time as _time

    with _DEBUG_LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"[{_time.strftime('%H:%M:%S')}] {msg}\n")


def _line_between() -> None:
    print("-" * 70)


async def scenario_a_no_context(manager: ConversationManager) -> str:
    """Idle opportunity with no real reason: model should often stay silent."""
    print("  prompt: [idle] 'Kaafi arse se baat nahi hui...' (no context given)")
    response = await manager.generate_proactive_message(USER_ID, "idle")
    return response.text if response else "<SILENCE>"


async def scenario_b_unfinished_thread(manager: ConversationManager) -> str:
    print('  history: user "kal tujhe ek interesting cheez batani hai"')
    await manager._memory.record_exchange(
        USER_ID,
        "kal tujhe ek interesting cheez batani hai",
        "acha aaj bata dena pakka",
        emotion="neutral",
    )
    print("  prompt: [callback] reference the open thing, or stay silent")
    response = await manager.generate_proactive_message(USER_ID, "callback")
    return response.text if response else "<SILENCE>"


async def scenario_c_relevant_memory(manager: ConversationManager) -> str:
    print('  memory:  "Taha Shahud Cloud naam se ek AI project bana raha hai"')
    await manager._memory.long_term.store(
        USER_ID,
        "Taha Shahud Cloud naam se ek AI project bana raha hai",
        category="project",
        importance=0.9,
    )
    print("  [revisit] follow up on something relevant, or stay silent")
    response = await manager.generate_proactive_message(USER_ID, "revisit")
    return response.text if response else "<SILENCE>"


async def run() -> None:
    print("=" * 70)
    print("SAFE REAL-MODEL PROACTIVE TEST (no Discord, no sends)")
    print("=" * 70)
    settings = Settings()
    if not settings.openrouter_api_key:
        print("[ERROR] OPENROUTER_API_KEY missing.")
        return
    # qwen3.7-flash is a reasoning model: give it room to finish reasoning AND
    # still emit the actual (short) message, so a message isn't silently lost.
    settings.openrouter_max_tokens = 3200

    _checkpoint("start")
    tmp = tempfile.TemporaryDirectory()
    tmp_path = Path(tmp.name)
    print(f"[setup] temp database at {tmp_path / 'proactive_test.db'}")
    db = DatabaseConnection(tmp_path / "proactive_test.db")
    users = UserRepository(db)
    memory = MemoryManager(db, settings)
    emotions = EmotionEngine(db, settings)
    initiative = InitiativeRepository(db)
    personality = PersonalityEngine(settings.prompts_dir)
    context = ContextBuilder()
    llm = LLMClient(settings)
    generator = ResponseGenerator(llm, context, settings)
    manager = ConversationManager(
        settings=settings,
        user_repo=users,
        memory_manager=memory,
        emotion_engine=emotions,
        personality_engine=personality,
        response_generator=generator,
        context_builder=context,
        initiative_repo=initiative,
    )
    await users.get_or_create(USER_ID, "taha", "Taha")
    _checkpoint("objects+bot ready")

    results: list[tuple[str, str]] = []

    _line_between()
    print("[D] recent-conversation gate (decision layer, no LLM)")
    decision = ProactiveDecisionEngine(
        settings, users=users, memory=memory, emotions=emotions, initiative=initiative
    )
    await users.record_interaction(USER_ID)
    intent = await decision.decide(USER_ID)
    _checkpoint(f"scenario D done: {intent!r}")
    results.append(("D recent-conversation gate", "BLOCKED (no LLM)" if intent is None else f"unexpected intent {intent!r}"))
    print(f"  decision -> {intent}  (expect None = blocked)")

    # Reset idle so later scenarios can fire.
    await db.execute(
        "UPDATE users SET last_interaction_at = datetime('now', '-300 minutes') WHERE user_id = ?",
        (USER_ID,),
    )

    _line_between()
    print("[A] no-context idle opportunity")
    results.append(("A no-context idle", await scenario_a_no_context(manager)))
    _checkpoint("scenario A done")

    _line_between()
    print("[B] unfinished-thread callback")
    results.append(("B unfinished-thread callback", await scenario_b_unfinished_thread(manager)))
    _checkpoint("scenario B done")

    # clear history so scenario C has a clean conversation
    await db.execute("DELETE FROM conversations WHERE user_id = ?", (USER_ID,))
    await db.execute("UPDATE users SET last_interaction_at = datetime('now', '-300 minutes') WHERE user_id = ?", (USER_ID,))

    _line_between()
    print("[C] relevant-memory revisit")
    results.append(("C relevant-memory revisit", await scenario_c_relevant_memory(manager)))
    _checkpoint("scenario C done")

    await llm.close()
    await db.close()
    tmp.cleanup()
    _checkpoint("cleanup done")

    return results


def main() -> None:
    results = asyncio.run(run())
    _line_between()
    print("\nSUMMARY")
    for name, outcome in results:
        print(f"  {name}:")
        print(f"    {outcome}")
    print("\nDone. Nothing was sent to Discord.")
    # The real LLM client keeps non-daemon HTTP/DB threads alive; force exit so
    # a scripted run always terminates cleanly.
    import os

    os._exit(0)  # noqa: SLF001


if __name__ == "__main__":
    main()