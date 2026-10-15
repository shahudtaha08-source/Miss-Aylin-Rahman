import {
  OpenRouterAuthError,
  OpenRouterError,
  OpenRouterNetworkError,
  OpenRouterRateLimitError,
  OpenRouterTimeoutError,
} from "../../app/errors/app-errors";
import type { ChatMessage } from "../types";

export interface OpenRouterRequestOptions {
  apiKey: string;
  model: string;
  messages: ChatMessage[];
  timeoutMs: number;
  maxTokens: number | undefined;
  temperature?: number;
  fetchFn?: typeof globalThis.fetch;
}

const OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1";
const MAX_ATTEMPTS = 3;
const BASE_DELAY_MS = 600;
const RETRYABLE_STATUSES = new Set([408, 429, 500, 502, 503, 504]);

export async function chatWithOpenRouter(options: OpenRouterRequestOptions): Promise<string> {
  let attempt = 0;
  for (;;) {
    try {
      return await sendOnce(options);
    } catch (error) {
      if (!(error instanceof OpenRouterError) || !error.retryable || attempt >= MAX_ATTEMPTS - 1) {
        throw error;
      }
      attempt += 1;
      const delay = BASE_DELAY_MS * 2 ** (attempt - 1);
      await sleep(delay);
    }
  }
}

async function sendOnce(options: OpenRouterRequestOptions): Promise<string> {
  const { fetchFn = globalThis.fetch } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), options.timeoutMs);

  const payload: Record<string, unknown> = {
    model: options.model,
    temperature: options.temperature ?? 0.7,
    messages: options.messages.map((m) => ({ role: m.role, content: m.content })),
  };
  if (options.maxTokens !== undefined) {
    payload.max_tokens = options.maxTokens;
  }

  let response: Response;
  try {
    response = await fetchFn(`${OPENROUTER_BASE_URL}/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${options.apiKey}`,
      },
      body: JSON.stringify(payload),
      signal: controller.signal,
    });
  } catch (error) {
    if (isAbortError(error)) {
      throw new OpenRouterTimeoutError(`OpenRouter request timed out after ${options.timeoutMs}ms.`);
    }
    throw new OpenRouterNetworkError(`Failed to reach OpenRouter: ${errorMessage(error)}`);
  } finally {
    clearTimeout(timer);
  }

  const rawText = await response.text();
  let body: unknown = null;
  try {
    body = JSON.parse(rawText);
  } catch {
    body = null;
  }

  if (!response.ok) {
    throw errorFromStatus(response.status, body);
  }

  return parseChatCompletion(body);
}

export function parseChatCompletion(raw: unknown): string {
  if (raw === null || typeof raw !== "object") {
    throw new OpenRouterError("OpenRouter returned a non-JSON response.", undefined, false);
  }
  const choices = (raw as Record<string, unknown>).choices;
  if (!Array.isArray(choices) || choices.length === 0) {
    throw new OpenRouterError("OpenRouter response contained no choices.", undefined, false);
  }
  const first = choices[0];
  if (first === null || typeof first !== "object") {
    throw new OpenRouterError("OpenRouter response had an invalid choice entry.", undefined, false);
  }
  const message = (first as Record<string, unknown>).message;
  if (message === null || typeof message !== "object") {
    throw new OpenRouterError("OpenRouter response had no message object.", undefined, false);
  }
  const content = (message as Record<string, unknown>).content;
  if (typeof content !== "string" || content.trim().length === 0) {
    throw new OpenRouterError("OpenRouter response had no usable message content.", undefined, false);
  }
  return content;
}

function errorFromStatus(status: number, body: unknown): OpenRouterError {
  const message = messageFromErrorBody(body);
  if (status === 401 || status === 403) {
    return new OpenRouterAuthError(message ?? "OpenRouter rejected the API key.", status);
  }
  if (status === 429) {
    return new OpenRouterRateLimitError(message ?? "OpenRouter rate limit reached.", status);
  }
  if (status === 408 || status === 504) {
    return new OpenRouterTimeoutError(message ?? "OpenRouter request timed out.", status);
  }
  if (RETRYABLE_STATUSES.has(status)) {
    return new OpenRouterError(message ?? `OpenRouter returned HTTP ${status}.`, status, true);
  }
  return new OpenRouterError(message ?? `OpenRouter returned HTTP ${status}.`, status, false);
}

function messageFromErrorBody(body: unknown): string | undefined {
  if (body === null || typeof body !== "object") return undefined;
  const error = (body as Record<string, unknown>).error;
  if (error !== null && typeof error === "object") {
    const message = (error as Record<string, unknown>).message;
    if (typeof message === "string" && message.length > 0) return message;
  }
  return undefined;
}

function isAbortError(error: unknown): boolean {
  return error instanceof Error && error.name === "AbortError";
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}