"""Application dependency injection container."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

from bot.client import AylinBot
from bot.clear_command import ClearCommand
from bot.events import EventHandler
from bot.tts_command import ChatterboxTTSCommand, build_chatterbox_provider
from bot.typing_simulator import TypingSimulator
from bot.voice_session import VoiceSession
from brain.context_builder import ContextBuilder
from brain.conversation_manager import ConversationManager
from brain.initiative import InitiativeEngine
from brain.llm_client import LLMClient
from brain.llm_router import LLMRouter
from brain.ollama_client import OllamaClient
from brain.response_generator import ResponseGenerator
from config.settings import Settings, get_settings
from database.connection import DatabaseConnection, get_database
from database.repositories.initiative_repo import InitiativeRepository
from database.repositories.user_repo import UserRepository
from emotions.engine import EmotionEngine
from memory.manager import MemoryManager
from personality.engine import PersonalityEngine
from scheduler.daily_routines import DailyRoutineScheduler
from scheduler.proactive_decision import ProactiveDecisionEngine
from scheduler.proactive_messenger import ProactiveMessenger
from utils.logging import setup_logging
from voice.discord_voice import DiscordVoiceManager
from voice.interface import VoiceProvider

logger = logging.getLogger("aylin.app")


@dataclass
class ApplicationContainer:
    """Holds all application dependencies."""

    settings: Settings
    database: DatabaseConnection
    llm_client: LLMRouter
    memory_manager: MemoryManager
    emotion_engine: EmotionEngine
    personality_engine: PersonalityEngine
    response_generator: ResponseGenerator
    context_builder: ContextBuilder
    initiative_repo: InitiativeRepository
    initiative_engine: InitiativeEngine
    proactive_decision: ProactiveDecisionEngine
    conversation_manager: ConversationManager
    typing_simulator: TypingSimulator
    event_handler: EventHandler
    proactive_messenger: ProactiveMessenger
    scheduler: DailyRoutineScheduler
    bot: AylinBot
    voice_provider: VoiceProvider
    voice_manager: DiscordVoiceManager
    tts_command: ChatterboxTTSCommand
    clear_command: ClearCommand
    voice_session: VoiceSession


def build_container(settings: Optional[Settings] = None) -> ApplicationContainer:
    """Wire all dependencies and return application container."""
    settings = settings or get_settings()
    setup_logging(settings.log_level, settings.log_file)

    database = get_database(settings.database_path)
    # Local Ollama (qwen3:4b-instruct) is the PRIMARY provider. OpenRouter
    # (qwen/qwen3.7-flash) is the emergency fallback attempted only when
    # Ollama genuinely fails. Everything above this layer sees one interface.
    llm_client = LLMRouter(
        primary=OllamaClient(settings),
        fallback=LLMClient(settings),
        settings=settings,
        primary_provider="ollama",
        fallback_provider="openrouter",
    )
    logger.info(
        "LLM routing: primary=ollama:%s fallback=%s",
        settings.ollama_model,
        (
            f"openrouter:{settings.openrouter_model}"
            if llm_client.fallback_enabled
            else "disabled"
        ),
    )
    context_builder = ContextBuilder()
    personality_engine = PersonalityEngine(settings.prompts_dir)
    response_generator = ResponseGenerator(llm_client, context_builder, settings)
    memory_manager = MemoryManager(database, settings)
    memory_manager.wire_generators(response_generator, personality_engine)
    emotion_engine = EmotionEngine(database, settings)
    user_repo = UserRepository(database)
    initiative_repo = InitiativeRepository(database)
    initiative_engine = InitiativeEngine()
    proactive_decision = ProactiveDecisionEngine(
        settings,
        users=user_repo,
        memory=memory_manager,
        emotions=emotion_engine,
        initiative=initiative_repo,
    )

    conversation_manager = ConversationManager(
        settings=settings,
        user_repo=user_repo,
        memory_manager=memory_manager,
        emotion_engine=emotion_engine,
        personality_engine=personality_engine,
        response_generator=response_generator,
        context_builder=context_builder,
        initiative_engine=initiative_engine,
        initiative_repo=initiative_repo,
    )

    typing_simulator = TypingSimulator(settings)
    # Voice provider setup.
    # NOTE: automatic voice replies are intentionally NOT wired into the
    # EventHandler yet. Chatterbox is reachable only through the temporary
    # owner-only !tts_chatterbox test command until playback is proven.
    chatterbox_provider = build_chatterbox_provider(settings)
    voice_manager = DiscordVoiceManager(owner_id=settings.discord_owner_id)
    voice_provider = chatterbox_provider
    tts_command = ChatterboxTTSCommand(
        settings=settings,
        voice_provider=chatterbox_provider,
        voice_manager=voice_manager,
    )
    logger.info(
        "Chatterbox TTS test command enabled (service_url=%s)",
        chatterbox_provider.service_url,
    )

    clear_command = ClearCommand(settings)

    voice_session = VoiceSession(
        settings=settings,
        voice_manager=voice_manager,
        voice_provider=chatterbox_provider,
        conversation_manager=conversation_manager,
    )

    event_handler = EventHandler(
        conversation_manager=conversation_manager,
        typing_simulator=typing_simulator,
        owner_id=settings.discord_owner_id,
        voice_provider=None,
        voice_manager=None,
    )

    proactive_messenger = ProactiveMessenger(
        conversation_manager=conversation_manager,
        typing_simulator=typing_simulator,
        owner_id=settings.discord_owner_id,
        dm_channel_id=settings.discord_dm_channel_id,
    )

    scheduler = DailyRoutineScheduler(
        settings=settings,
        proactive_messenger=proactive_messenger,
        user_repo=user_repo,
        owner_id=settings.discord_owner_id,
        decision_engine=proactive_decision,
    )

    bot = AylinBot(
        settings=settings,
        event_handler=event_handler,
        tts_command=tts_command,
        clear_command=clear_command,
        voice_session=voice_session,
    )
    proactive_messenger.set_bot(bot)

    logger.info("Application container built successfully")

    return ApplicationContainer(
        settings=settings,
        database=database,
        llm_client=llm_client,
        memory_manager=memory_manager,
        emotion_engine=emotion_engine,
        personality_engine=personality_engine,
        response_generator=response_generator,
        context_builder=context_builder,
        initiative_repo=initiative_repo,
        initiative_engine=initiative_engine,
        proactive_decision=proactive_decision,
        conversation_manager=conversation_manager,
        typing_simulator=typing_simulator,
        event_handler=event_handler,
        proactive_messenger=proactive_messenger,
        scheduler=scheduler,
        bot=bot,
        voice_provider=voice_provider,
        voice_manager=voice_manager,
        tts_command=tts_command,
        clear_command=clear_command,
        voice_session=voice_session,
    )
