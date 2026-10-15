"""Proactive message delivery via Discord."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Optional

import discord

if TYPE_CHECKING:
    from bot.typing_simulator import TypingSimulator
    from brain.conversation_manager import ConversationManager

logger = logging.getLogger("aylin.scheduler.proactive")


class ProactiveMessenger:
    """Sends proactive messages to configured Discord channel."""

    def __init__(
        self,
        conversation_manager: ConversationManager,
        typing_simulator: TypingSimulator,
        owner_id: int,
        dm_channel_id: Optional[int] = None,
    ) -> None:
        self._conversation = conversation_manager
        self._typing = typing_simulator
        self._owner_id = owner_id
        self._dm_channel_id = dm_channel_id
        self._bot: Optional[discord.Client] = None

    def set_bot(self, bot: discord.Client) -> None:
        self._bot = bot

    async def get_dm_channel(self) -> Optional[discord.abc.Messageable]:
        if not self._bot:
            return None

        if self._dm_channel_id:
            channel = self._bot.get_channel(self._dm_channel_id)
            if channel:
                return channel

        user = self._bot.get_user(self._owner_id)
        if user:
            return await user.create_dm()
        return None

    async def send_routine(self, routine_type: str) -> bool:
        channel = await self.get_dm_channel()
        if not channel:
            logger.warning("No DM channel available for proactive message")
            return False

        return await self._conversation.send_proactive_to_channel(
            channel=channel,
            user_id=self._owner_id,
            routine_type=routine_type,
            typing_simulator=self._typing,
        )
