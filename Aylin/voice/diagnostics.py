"""Diagnostics for Discord voice channel resolution and connection failures.

Everything here is read-only: it inspects the live discord.py objects and logs
what it finds. It never mutates guild/channel state and never guesses a channel
- the channel is always the one Discord reports for the owner.

Voice connection failures are usually one of:
  * the bot cannot see the channel            (missing View Channel)
  * the bot cannot join                       (missing Connect, or the channel
                                              is a Stage channel, or Connect
                                              is denied by a channel overwrites)
  * the bot's voice region is unavailable     (no usable endpoint)
  * a thread-safe mode / bot is already in a  (one voice connection per guild)
    different voice channel in that guild

The preflight log below makes each of those visible before we even try.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

import discord

logger = logging.getLogger("aylin.voice.diagnostics")

# Permissions relevant to "can the bot join and speak here".
RELEVANT_PERMISSIONS = (
    "view_channel",
    "connect",
    "speak",
    "use_voice_activation",
    "priority_speaker",
    "mute_members",
    "deafen_members",
    "move_members",
    "stream",
    "use_external_sounds",
)

# Without these three the bot literally cannot join and be heard.
REQUIRED_PERMISSIONS = ("view_channel", "connect", "speak")

# discord.py channel types that are audio-capable or look like a voice channel
# but are NOT discord.VoiceChannel. Looked up defensively so this module works
# across discord.py versions.
NON_VOICE_CHANNEL_TYPES = tuple(
    channel_type
    for channel_type in (
        getattr(discord, "StageChannel", None),
        getattr(discord, "ForumChannel", None),
        getattr(discord, "TextChannel", None),
        getattr(discord, "CategoryChannel", None),
        getattr(discord, "StageForumChannel", None),
        getattr(discord, "Thread", None),
    )
    if channel_type is not None
)


def _explain(exc: BaseException) -> str:
    """
    Give the bare exception type some meaning.

    discord.py's voice handshake fails with `asyncio.TimeoutError()` and an
    empty message, so printing just the type tells the user nothing about what
    actually went wrong. Name the known cases explicitly.
    """
    notes = getattr(exc, "__notes__", None)
    if notes:
        return str(exc) + " | notes: " + "; ".join(str(n) for n in notes)

    if str(exc):
        return str(exc)

    if isinstance(exc, asyncio.TimeoutError):
        return (
            "<no message> | this is discord.py's voice-handshake timeout: the "
            "gateway never confirmed a voice connection before connect_timeout "
            "elapsed. Typical causes: bot lacks the Connect permission in this "
            "channel, the channel is full, the bot is already connected "
            "elsewhere in this guild, or the voice server is unreachable."
        )
    if isinstance(exc, ConnectionError):
        return "<no message> | connection-level failure (closed socket/websocket)"
    return "<no message>"


def format_exception(exc: BaseException, depth: int = 0) -> str:
    """
    Render an exception *and its cause/context chain* as one readable string.

    discord.py often re-raises the interesting error as `__cause__`, so
    printing only the outermost exception hides the actual reason.
    """
    prefix = "  " * depth
    head = f"{prefix}{type(exc).__module__}.{type(exc).__name__}: {_explain(exc)}"
    seen = {id(exc)}
    chain: list[str] = [head]
    for attr in ("__cause__", "__context__"):
        nxt = getattr(exc, attr, None)
        if nxt is None or id(nxt) in seen:
            continue
        seen.add(id(nxt))
        chain.append(
            f"{prefix}caused by -> "
            + format_exception(nxt, depth + 1).lstrip()
        )
        break
    return "\n".join(chain)


def describe_voice_state(member: Optional[discord.Member], guild: discord.Guild) -> str:
    """Describe what Discord currently thinks of a member's voice state."""
    if member is None:
        return "member=<not in cache>"
    voice = member.voice
    if voice is None:
        return f"member={member} voice=<None>"
    channel = voice.channel
    if channel is None:
        # Present but disconnected, or a stale VoiceState object.
        return (
            f"member={member} voice.channel=<None> "
            f"session_id={getattr(voice, 'session_id', None)} "
            f"deaf={getattr(voice, 'deaf', None)} mute={getattr(voice, 'mute', None)} "
            f"self_deaf={getattr(voice, 'self_deaf', None)} "
            f"self_mute={getattr(voice, 'self_mute', None)} "
            "-> voice_state exists but no channel (disconnected or stale)"
        )
    return (
        f"member={member} channel_id={channel.id} channel_name={channel.name} "
        f"channel_type={type(channel).__name__} "
        f"session_id={getattr(voice, 'session_id', None)} "
        f"self_deaf={getattr(voice, 'self_deaf', None)} "
        f"self_mute={getattr(voice, 'self_mute', None)}"
    )


def log_user_voice_scan(bot: discord.Client, user_id: int) -> None:
    """
    Log the guild-by-guild scan used to find the owner's voice channel.

    This is what distinguishes "you are not in voice" from "Discord has no
    voice state cached for you in any guild I can see".
    """
    logger.info(
        "[VOICE_SCAN_START] user_id=%s guilds_visible=%d",
        user_id,
        len(bot.guilds),
    )
    if not bot.guilds:
        logger.warning(
            "[VOICE_SCAN_EMPTY] The bot is in 0 guilds. It is not a member of "
            "any server, so it cannot see your voice channel. Invite it to the "
            "server first."
        )
        return

    for guild in bot.guilds:
        member = guild.get_member(user_id)
        if member is None:
            # Distinct from "cached but not in voice": usually means the Members
            # intent is disabled, or the cache has not filled yet.
            logger.info(
                "[VOICE_SCAN_GUILD] guild_id=%d guild=%s owner_member=NOT_CACHED",
                guild.id,
                guild.name,
            )
            continue

        if member.voice is None:
            logger.info(
                "[VOICE_SCAN_GUILD] guild_id=%d guild=%s member=CACHED_NOT_IN_VOICE",
                guild.id,
                guild.name,
            )
        else:
            logger.info(
                "[VOICE_SCAN_GUILD] guild_id=%d guild=%s %s",
                guild.id,
                guild.name,
                describe_voice_state(member, guild),
            )

    logger.info("[VOICE_SCAN_END] user_id=%s", user_id)


def log_connection_preflight(
    bot: discord.Client,
    voice_channel: discord.VoiceChannel,
    owner_id: int,
) -> None:
    """
    Log everything needed to explain a connect() failure, *before* connecting.

    Covers: bot identity, guild membership, channel identity/type, whether the
    bot is already in voice in this guild, and every relevant permission both
    at guild level and with channel overwrites applied.
    """
    guild = voice_channel.guild
    bot_user = bot.user
    guild_me = guild.me

    logger.info("=" * 72)
    logger.info("[VOICE_PREFLIGHT] connection preflight")
    logger.info(
        "  bot_user_id=%s bot_user=%r intents.voice_states=%s",
        getattr(bot_user, "id", None),
        str(bot_user) if bot_user else "<bot.user is None>",
        getattr(bot.intents, "voice_states", None),
    )
    logger.info(
        "  guild_id=%d guild_name=%r in_bot.guilds=%s",
        guild.id,
        guild.name,
        guild in list(bot.guilds),
    )
    logger.info(
        "  channel_id=%d channel_name=%r channel_type=%s",
        voice_channel.id,
        voice_channel.name,
        type(voice_channel).__name__,
    )
    logger.info(
        "  owner_id=%d owner_cached_in_guild=%s",
        owner_id,
        guild.get_member(owner_id) is not None,
    )

    if guild_me is None:
        logger.error(
            "  guild.me=<None> -> the bot member object is not in this guild's "
            "cache. Permissions cannot be computed."
        )
    else:
        logger.info(
            "  guild.me=%s (id=%s) top_role=%s",
            guild_me,
            guild_me.id,
            guild_me.top_role,
        )
        try:
            perms = guild_me.guild_permissions
            channel_perms = voice_channel.permissions_for(guild_me)
        except Exception as exc:  # diagnostics must never break the connect path
            logger.error(
                "  permissions could not be computed: %s", format_exception(exc)
            )
            perms = channel_perms = None

        if perms is not None and channel_perms is not None:
            logger.info("  guild-level permissions:")
            for name in RELEVANT_PERMISSIONS:
                logger.info(
                    "    %-22s guild=%-5s channel_effective=%-5s",
                    name,
                    getattr(perms, name, "n/a"),
                    getattr(channel_perms, name, "n/a"),
                )

            missing = [
                n for n in REQUIRED_PERMISSIONS
                if not getattr(channel_perms, n, False)
            ]
            if missing:
                logger.error(
                    "  MISSING REQUIRED PERMISSIONS: %s. The bot cannot use this "
                    "channel until an admin grants them (check channel permission "
                    "overwrites too).",
                    ", ".join(missing),
                )
            else:
                logger.info(
                    "  required permissions present: %s",
                    ", ".join(REQUIRED_PERMISSIONS),
                )

            if not getattr(channel_perms, "use_voice_activation", False):
                logger.warning(
                    "  use_voice_activation=False. This only blocks the bot if it "
                    "relies on Request-to-Speak activation; it does not stop a "
                    "normal bot from joining and speaking."
                )

    # Already-connected check: one voice connection per guild.
    existing = getattr(guild, "voice_client", None)
    if existing is None:
        logger.info("  bot_already_in_voice_in_this_guild=False")
    else:
        try:
            connected = existing.is_connected()
            where = str(getattr(existing, "channel", None))
        except Exception as exc:  # pragma: no cover - defensive
            connected, where = "<unknown>", format_exception(exc)
        logger.warning(
            "  bot_already_in_voice_in_this_guild=%s channel=%r "
            "(a bot has only ONE voice connection per guild; disconnect first)",
            connected,
            where,
        )

    logger.info("=" * 72)


def validate_voice_channel(voice_channel: object) -> discord.VoiceChannel:
    """
    Assert the resolved object is a real, joinable discord.VoiceChannel.

    discord.StageChannel and guild-only voice "channels" are different types
    and will fail confusingly inside connect() if passed through blindly.
    """
    if isinstance(voice_channel, discord.VoiceChannel):
        return voice_channel

    described = (
        f"{type(voice_channel).__module__}.{type(voice_channel).__name__}"
        f" name={getattr(voice_channel, 'name', None)!r}"
    )
    for channel_type in NON_VOICE_CHANNEL_TYPES:
        if isinstance(voice_channel, channel_type):
            logger.error(
                "[VOICE_BAD_CHANNEL_TYPE] Resolved channel is %s, not a "
                "discord.VoiceChannel. Stage channels are a different type.",
                type(channel_type).__name__,
            )
            break
    else:
        logger.error(
            "[VOICE_BAD_CHANNEL_TYPE] Resolved channel is %s, not a "
            "discord.VoiceChannel.", described,
        )

    from voice.errors import VoiceChannelTypeError

    raise VoiceChannelTypeError(
        f"The detected channel is {described}, which is not a voice channel."
    )


def revalidate_channel_from_cache(
    bot: discord.Client, voice_channel: discord.VoiceChannel
) -> discord.VoiceChannel:
    """
    Re-fetch the channel through the bot's own cache before connecting.

    Guards against acting on a stale object: we confirm the guild and channel
    the bot itself knows about carry the same IDs, and that the cached channel
    really is a discord.VoiceChannel.
    """
    guild_id = voice_channel.guild.id
    cached_guild = bot.get_guild(guild_id)
    if cached_guild is None:
        logger.warning(
            "[VOICE_STALE_GUILD] guild_id=%d is not in bot.get_guild(); the "
            "voice state is from a guild the bot has since left or cached "
            "stale. Reconnecting the bot usually clears this.",
            guild_id,
        )
        return voice_channel

    if cached_guild is not voice_channel.guild:
        logger.warning(
            "[VOICE_GUILD_OBJECT_MISMATCH] using cached guild object "
            "id=%d (%s) instead of the one attached to the voice state",
            cached_guild.id,
            cached_guild.name,
        )

    cached_channel = cached_guild.get_channel(voice_channel.id)
    if cached_channel is None:
        logger.warning(
            "[VOICE_STALE_CHANNEL] channel_id=%d not present in the bot's "
            "channel cache for guild %s. The channel may have been deleted.",
            voice_channel.id,
            cached_guild.name,
        )
        return voice_channel

    return validate_voice_channel(cached_channel)