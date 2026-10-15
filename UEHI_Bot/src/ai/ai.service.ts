import type { Logger } from "../app/logging/logger";
import type { AIService } from "./types";
import type { EnvConfig } from "../app/config/env";
import { OpenRouterService } from "./openrouter/service";
import { ConfigurationError } from "../app/errors/app-errors";

export class UnconfiguredAIService implements AIService {
  readonly configured = false;

  chat(): Promise<string> {
    return Promise.reject(
      new ConfigurationError(
        "OpenRouter is not configured. Set OPENROUTER_API_KEY and OPENROUTER_MODEL.",
      ),
    );
  }
}

export function createAIService(config: EnvConfig, logger: Logger): AIService {
  if (!config.openRouterApiKey || !config.openRouterModel) {
    return new UnconfiguredAIService();
  }
  return new OpenRouterService(config, logger);
}