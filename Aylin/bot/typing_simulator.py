"""Human-like typing delay simulation for Discord."""

from __future__ import annotations

import asyncio
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import discord

from config.settings import Settings
from utils.text_processing import estimate_reading_time_ms


class TypingSimulator:
    """Simulates natural typing delays before sending replies."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def calculate_delay_ms(self, reply_text: str) -> int:
        """Compute delay from base range + per-character estimate."""
        base = random.randint(
            self._settings.typing_delay_min_ms,
            self._settings.typing_delay_max_ms,
        )
        char_delay = estimate_reading_time_ms(
            reply_text,
            self._settings.typing_delay_per_char_ms,
        )
        return min(base + char_delay, 12000)

    async def simulate_typing(
        self,
        channel: discord.abc.Messageable,
        reply_text: str,
    ) -> None:
        """Show typing indicator for computed duration."""
        delay_ms = self.calculate_delay_ms(reply_text)
        async with channel.typing():
            await asyncio.sleep(delay_ms / 1000.0)
