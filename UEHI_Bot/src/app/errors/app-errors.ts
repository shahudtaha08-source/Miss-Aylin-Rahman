export class AppError extends Error {
  constructor(message: string, options?: ErrorOptions) {
    super(message, options);
    this.name = new.target.name;
  }
}

export class ConfigurationError extends AppError {}

export class InputValidationError extends AppError {}

export class DataStoreError extends AppError {}

export class AIServiceError extends AppError {}

export class OpenRouterError extends AIServiceError {
  constructor(
    message: string,
    readonly status: number | undefined,
    readonly retryable: boolean,
  ) {
    super(message);
  }
}

export class OpenRouterAuthError extends OpenRouterError {
  constructor(message: string, status: number) {
    super(message, status, false);
  }
}

export class OpenRouterRateLimitError extends OpenRouterError {
  constructor(message: string, status: number) {
    super(message, status, true);
  }
}

export class OpenRouterTimeoutError extends OpenRouterError {
  constructor(message: string, status?: number) {
    super(message, status, true);
  }
}

export class OpenRouterNetworkError extends OpenRouterError {
  constructor(message: string) {
    super(message, undefined, true);
  }
}

export function isAppError(error: unknown): error is AppError {
  return error instanceof AppError;
}

export function toUserMessage(error: unknown): string {
  if (error instanceof OpenRouterAuthError) {
    return "The AI service is not authorized at the moment. Please try again later.";
  }
  if (error instanceof OpenRouterRateLimitError || error instanceof OpenRouterTimeoutError) {
    return "The AI service is busy right now. Please wait a moment and try again.";
  }
  if (error instanceof AIServiceError) {
    return "I'm having trouble reaching the AI service. Please try again.";
  }
  if (error instanceof InputValidationError) {
    return error.message;
  }
  if (error instanceof ConfigurationError) {
    return "UEHI is not fully configured yet. The maintainer needs to set up an AI provider.";
  }
  if (error instanceof AppError) {
    return "Something went wrong on my side. Please try again.";
  }
  return "An unexpected error occurred. Please try again.";
}