"""Live, real-pipeline response diversity check (Ollama primary).

Five meaningfully different messages go through the exact production chain
(container wiring -> EmotionEngine -> ContextBuilder -> ResponseGenerator ->
LLMRouter -> Ollama). Asserts the replies do not collapse into one repeated
template and that no provider/mechanism leaks into the text.

Skips cleanly when Ollama is unreachable or AYLIN_SKIP_LIVE is set.
"""

from __future__ import annotations

import asyncio
import os
import tempfile
import unittest
from pathlib import Path

from app.container import build_container
from config.settings import Settings

SCENARIOS: tuple[tuple[str, str], ...] = (
    ("greeting", "assalamualaikum jaan"),
    ("teasing", "tum mujhe thoda tease kar sakti ho 😂"),
    ("low_mood", "yaar aaj mood bohot off hai"),
    ("everyday", "kya kar rahi ho?"),
    ("one_word", "hmm"),
)

# Mechanism words that must never surface in Aylin's replies.
LEAK_MARKERS = (
    "ollama",
    "openrouter",
    "provider",
    "as an ai",
    "my prompt",
    "context window",
    "memory extraction",
    "reasoning",
)

CHANNEL_ID = 9001  # arbitrary test channel, unique per scenario namespace


def _new_settings(tmp: Path) -> Settings:
    return Settings(
        discord_token="test-token",
        discord_owner_id=1,
        openrouter_api_key="test-key",
        database_path=str(tmp / "aylin_test.db"),
        log_file=str(tmp / "aylin_test.log"),
        ollama_timeout=240.0,
    )


def _cleanup_container(container, loop: asyncio.AbstractEventLoop | None = None) -> None:
    import logging

    root = logging.getLogger("aylin")
    for handler in list(root.handlers):
        if isinstance(handler, logging.FileHandler):
            handler.acquire()
            try:
                handler.flush()
                handler.close()
            finally:
                handler.release()
        root.removeHandler(handler)
    try:
        if loop is not None and loop.is_running() is False:
            loop.run_until_complete(container.database.close())
        else:
            asyncio.run(container.database.close())
    except Exception:
        pass


async def _run_one(manager, prompt: str, tag: str) -> tuple[str, dict]:
    from brain.conversation_manager import ConversationManager

    assert isinstance(manager, ConversationManager)
    reply = await asyncio.wait_for(
        manager.handle_message(
            user_id=1,
            username="taha",
            display_name="Taha",
            content=prompt,
            channel_id=CHANNEL_ID,
        ),
        timeout=260,
    )
    debug = dict(manager._last_debug_info or {})
    text = reply.text if reply else ""
    return text, debug


class ResponseDiversityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if os.environ.get("AYLIN_SKIP_LIVE"):
            raise unittest.SkipTest("live Ollama test skipped via AYLIN_SKIP_LIVE")
        # One persistent loop so the httpx clients and any loop-bound
        # resources created inside the pipeline stay alive across turns.
        cls.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(cls.loop)
        cls._tmp = tempfile.TemporaryDirectory()
        cls.tmp_path = Path(cls._tmp.name)
        cls.container = build_container(_new_settings(cls.tmp_path))
        if not cls.loop.run_until_complete(cls.container.llm_client.health_check()):
            _cleanup_container(cls.container, cls.loop)
            cls.loop.close()
            cls._tmp.cleanup()
            raise unittest.SkipTest("Ollama unreachable — skipping live diversity test")
        # Keep the real pipeline but stop background extraction/summarization
        # so the test stays bounded and isolated from the live database.
        mm = cls.container.memory_manager
        mm._extractor = None
        mm._summarizer = None
        # Warm the loaded model so the first measured scenario is not
        # penalized by cold-start latency.
        try:
            cls.loop.run_until_complete(
                _run_one(cls.container.conversation_manager, "hi", "warmup")
            )
        except Exception:
            pass

    @classmethod
    def tearDownClass(cls) -> None:
        _cleanup_container(cls.container, cls.loop)
        cls.loop.close()
        cls._tmp.cleanup()

    def test_five_scenarios_do_not_collapse_into_one_template(self) -> None:
        manager = self.container.conversation_manager
        results: list[tuple[str, str, str]] = []  # (tag, text, provider)

        for tag, prompt in SCENARIOS:
            text, debug = self.loop.run_until_complete(_run_one(manager, prompt, tag))
            provider = debug.get("provider")
            source = debug.get("final_response_source")
            results.append((tag, text, provider or ""))
            self.assertEqual(source, "LLM", f"[{tag}] reply not produced by the LLM path")
            self.assertEqual(provider, "ollama", f"[{tag}] expected Ollama primary")

        texts = [text for _, text, _ in results]
        unique = len({t.strip() for t in texts if t.strip()})
        self.assertGreaterEqual(
            unique, 2, f"five inputs collapsed into templates (unique={unique})"
        )

        for tag, text, _ in results:
            lowered = text.lower()
            for marker in LEAK_MARKERS:
                self.assertNotIn(
                    marker,
                    lowered,
                    f"[{tag}] mechanism leak detected: {marker!r} in {text!r}",
                )

        # Persist full replies (UTF-8) so they can be reviewed afterward.
        out_file = self.tmp_path / "diversity_outputs.txt"
        with open(out_file, "w", encoding="utf-8") as fh:
            for tag, text, provider in results:
                fh.write(f"[{tag}] provider={provider} len={len(text)}\n{text}\n\n")
        for tag, text, provider in results:
            preview = text.replace("\n", " ")[:120].encode("ascii", "replace").decode("ascii")
            print(f"--- [{tag}] provider={provider} len={len(text)} {preview}")


if __name__ == "__main__":
    unittest.main()