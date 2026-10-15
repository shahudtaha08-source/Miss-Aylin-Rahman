"""
Aylin Rahman — Discord AI Companion
Entry point for the application.
"""

from __future__ import annotations

import asyncio
import logging
import signal
import sys
from pathlib import Path

import aiohttp
import discord

# Ensure project root is on sys.path
ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.container import ApplicationContainer, build_container

logger = logging.getLogger("aylin.main")


class AylinApplication:
    """Application lifecycle manager."""

    def __init__(self, container: ApplicationContainer) -> None:
        self._container = container
        self._shutdown_event = asyncio.Event()

    async def start(self) -> None:
        """Start bot and background services."""
        logger.info("Starting Aylin Rahman AI Companion...")
        await self._container.database.connect()
        try:
            # Startup-only Ollama fallback probe (never runs per message).
            await self._container.llm_client.health_check()
        except Exception as exc:
            logger.warning("Ollama fallback health check failed: %s", exc)
        self._container.scheduler.start()

        try:
            await self._container.bot.start(self._container.settings.discord_token)
        except asyncio.CancelledError:
            logger.info("Bot task cancelled")
        except aiohttp.ClientError as exc:
            logger.error(
                "Unable to connect to Discord: %s. Check internet/DNS access and try again.",
                exc,
            )
        except discord.LoginFailure:
            logger.error(
                "Discord rejected the bot token. Check DISCORD_TOKEN in .env and try again."
            )
        finally:
            await self.shutdown()

    async def shutdown(self) -> None:
        """Graceful shutdown of all services."""
        logger.info("Shutting down Aylin...")
        await self._container.scheduler.stop()
        try:
            await self._container.memory_manager.drain_background()
        except Exception as exc:
            logger.warning("Failed to drain background memory tasks: %s", exc)
        await self._container.tts_command.close()
        await self._container.voice_session.close()
        await self._container.llm_client.close()
        await self._container.voice_provider.close()
        await self._container.database.close()
        if not self._container.bot.is_closed():
            await self._container.bot.close()
        self._shutdown_event.set()
        logger.info("Shutdown complete")


async def main() -> None:
    container = build_container()
    app = AylinApplication(container)

    loop = asyncio.get_running_loop()

    def signal_handler():
        logger.info("Received shutdown signal")
        asyncio.create_task(app.shutdown())

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, signal_handler)
        except NotImplementedError:
            pass

    await app.start()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Interrupted by user")
