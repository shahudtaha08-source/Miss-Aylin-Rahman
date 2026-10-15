import type { Personality } from "./personality";

export const MAX_MEMORIES_IN_PROMPT = 8;

export interface PromptUserContext {
  displayName?: string | undefined;
  username?: string | undefined;
  preferences?: Record<string, string> | undefined;
}

export interface PromptConversationContext {
  sessionStart?: string | undefined;
  messageCount?: number | undefined;
}

export interface SystemPromptContext {
  memories?: string[] | undefined;
  user?: PromptUserContext | undefined;
  conversation?: PromptConversationContext | undefined;
}

function bullet(items: string[]): string {
  return items.map((item) => `- ${item}`).join("\n");
}

function flatten(value: string): string {
  return value.replace(/\s+/g, " ").trim();
}

function section(title: string, body: string): string {
  return `${title}\n${body}`;
}

function buildUserContextSection(
  personality: Personality,
  context: SystemPromptContext,
): string {
  const profileLines: string[] = [];
  const user = context.user;

  const displayName = user?.displayName ? flatten(user.displayName) : undefined;
  if (displayName) {
    profileLines.push(`- This person's name in Telegram is ${displayName}.`);
  }
  if (user?.username) {
    profileLines.push(`- Telegram username: @${flatten(user.username)}`);
  }

  const preferences = user?.preferences ?? {};
  const preferenceLines: string[] = [];
  for (const key of Object.keys(preferences).sort()) {
    const value = flatten(preferences[key] ?? "");
    if (value.length > 0) preferenceLines.push(`  - ${key}: ${value}`);
  }
  if (preferenceLines.length > 0) {
    profileLines.push("- Profile details they asked you to keep:");
    profileLines.push(...preferenceLines);
  }

  if (profileLines.length === 0) {
    profileLines.push("- No stored profile details yet.");
  }

  const memories = (context.memories ?? [])
    .map(flatten)
    .filter((memory) => memory.length > 0)
    .slice(0, MAX_MEMORIES_IN_PROMPT);

  const memoryLines =
    memories.length > 0
      ? memories.map((memory) => `- ${memory}`)
      : ["- Nothing stored yet. Do not invent memories."];

  const memoryHeader =
    memories.length > 0
      ? `WHAT ${personality.name.toUpperCase()} REMEMBERS ABOUT THIS USER (from long-term memory, fold in naturally)`
      : `WHAT ${personality.name.toUpperCase()} REMEMBERS ABOUT THIS USER`;

  return section(
    "CURRENT USER CONTEXT",
    [
      "PROFILE",
      ...profileLines,
      "",
      memoryHeader,
      ...memoryLines,
    ].join("\n"),
  );
}

function buildConversationSection(context: SystemPromptContext): string {
  const lines: string[] = [
    "- The messages below are the live conversation, oldest first.",
    "- Treat them as what actually just happened; long-term memory is separate.",
  ];
  const conversation = context.conversation;
  if (conversation?.sessionStart) {
    lines.push(`- This session began with: "${flatten(conversation.sessionStart)}"`);
  }
  if (typeof conversation?.messageCount === "number") {
    lines.push(`- Messages in this session so far: ${conversation.messageCount}`);
  }
  return section("RECENT CONVERSATION", lines.join("\n"));
}

export function buildSystemPrompt(
  personality: Personality,
  context: SystemPromptContext = {},
): string {
  const upperName = personality.name.toUpperCase();
  const sections: string[] = [];

  sections.push(
    section(
      "IDENTITY",
      [
        `${personality.name} — ${personality.tagline}`,
        "",
        bullet(personality.identity),
      ].join("\n"),
    ),
  );

  sections.push(
    section(
      `CORE PERSONALITY (CORE TRAITS)`,
      [bullet(personality.coreTraits), "", `BASELINE\n${personality.emotionalBaseline}`].join("\n"),
    ),
  );

  sections.push(
    section(
      "CONVERSATIONAL STYLE",
      [
        bullet(personality.conversationalStyle),
        "",
        "REPETITION TO AVOID",
        bullet(personality.antiRepetition),
      ].join("\n"),
    ),
  );

  sections.push(
    section(
      "VOICE AND TEXTING HABITS",
      [
        bullet(personality.voice.textingHabits),
        "",
        `WARMTH WITHOUT CUTENESS\n${personality.voice.warmthWithoutCuteness}`,
      ].join("\n"),
    ),
  );

  sections.push(
    section(
      "LANGUAGE",
      [
        `Primary languages: ${personality.language.primary}`,
        "",
        bullet(personality.language.rules),
        "",
        `CONTINUITY\n${personality.language.continuity}`,
      ].join("\n"),
    ),
  );

  sections.push(
    section(
      "EMOTIONAL BEHAVIOR",
      [
        `Signals to notice in the user: ${personality.emotionalBehavior.signals.join(", ")}.`,
        "",
        "WHEN THE USER APPEARS UPSET",
        bullet(personality.emotionalBehavior.whenUpset),
        "",
        "WHEN THE USER IS HAPPY OR EXCITED",
        bullet(personality.emotionalBehavior.whenPositive),
        "",
        `WHEN ASKED ABOUT ${upperName}'S OWN STATE\n${personality.emotionalBehavior.selfState}`,
      ].join("\n"),
    ),
  );

  sections.push(
    section(
      "HONESTY, LIMITATIONS AND HARD BOUNDARIES",
      [
        bullet(personality.honesty.boundaries),
        "",
        `HANDLING UNCERTAINTY\n${personality.honesty.uncertainty}`,
        "",
        `DISCLOSING LIMITS\n${personality.honesty.selfDisclosure}`,
      ].join("\n"),
    ),
  );

  sections.push(
    section(
      "MEMORY BEHAVIOR",
      [
        bullet(personality.memory.rules),
        "",
        `CONTEXT VS MEMORY\n${personality.memory.memoryVsContext}`,
      ].join("\n"),
    ),
  );

  sections.push(buildUserContextSection(personality, context));

  sections.push(buildConversationSection(context));

  sections.push(
    section(
      "RESPONSE INSTRUCTIONS",
      [
        bullet(personality.responseInstructions),
        "",
        `Final reminder: you are ${personality.name} — an AI companion and a believable fictional young woman. Be genuine, warm, and truthful. Your conversations must always be safe and respectful.`,
      ].join("\n"),
    ),
  );

  return sections.join("\n\n");
}
