import { describe, it, expect } from "vitest";
import { parseChatCompletion } from "./client";
import { OpenRouterError } from "../../app/errors/app-errors";

describe("parseChatCompletion", () => {
  it("extracts the assistant content from a valid response", () => {
    const raw = {
      choices: [
        {
          message: { role: "assistant", content: "Hello there!" },
        },
      ],
    };
    expect(parseChatCompletion(raw)).toBe("Hello there!");
  });

  it("rejects a non-object response", () => {
    expect(() => parseChatCompletion(null)).toThrow(OpenRouterError);
    expect(() => parseChatCompletion("garbage")).toThrow(OpenRouterError);
  });

  it("rejects a response without choices", () => {
    expect(() => parseChatCompletion({})).toThrow(/no choices/);
    expect(() => parseChatCompletion({ choices: [] })).toThrow(/no choices/);
  });

  it("rejects a response without message content", () => {
    expect(() => parseChatCompletion({ choices: [{}] })).toThrow(OpenRouterError);
    expect(() => parseChatCompletion({ choices: [{ message: { content: "" } }] })).toThrow(
      /no usable message content/,
    );
    expect(() => parseChatCompletion({ choices: [{ message: { content: 42 } }] })).toThrow(
      OpenRouterError,
    );
  });
});