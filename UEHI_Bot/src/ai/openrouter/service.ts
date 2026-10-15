import type { Logger } from "../../app/logging/logger";
import { ConfigurationError } from "../../app/errors/app-errors";
import type { AIService, ChatMessage } from "../types";
import { chatWithOpenRouter } from "./client";
import type { EnvConfig } from "../../app/config/env";

export class OpenRouterService implements AIService {
  readonly configured = true;

  constructor(
    private readonly config: EnvConfig,
    private readonly logger: Logger,
  ) {}

  async chat(messages: ChatMessage[]): Promise<string> {
    const { openRouterApiKey, openRouterModel, openRouterMaxTokens, openRouterTimeoutMs } = this.config;
    if (!openRouterApiKey || !openRouterModel) {
      throw new ConfigurationError(
        "OpenRouter is not fully configured. Set both OPENROUTER_API_KEY and OPENROUTER_MODEL.",
      );
    }

    this.logger.debug("OpenRouter request", { model: openRouterModel, messages: messages.length });
    const content = await chatWithOpenRouter({
      apiKey: openRouterApiKey,
      model: openRouterModel,
      messages,
      timeoutMs: openRouterTimeoutMs,
      maxTokens: openRouterMaxTokens,
    });
    this.logger.debug("OpenRouter response", { chars: content.length });
    return content;
  }
}