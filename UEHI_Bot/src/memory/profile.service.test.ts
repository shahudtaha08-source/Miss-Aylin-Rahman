import { describe, it, expect, beforeEach } from "vitest";
import { InputValidationError } from "../app/errors/app-errors";
import { ProfileService, MAX_PROFILE_KEYS } from "./profile.service";
import { InMemoryProfileRepository } from "./repositories/in-memory-profile.repository";

describe("ProfileService", () => {
  let service: ProfileService;

  beforeEach(() => {
    service = new ProfileService(new InMemoryProfileRepository());
  });

  it("stores and reads back profile details", async () => {
    await service.set("user-a", "name", "Aylin");
    await service.set("user-a", "style", "short answers");
    const profile = await service.get("user-a");
    expect(profile).toEqual({ name: "Aylin", style: "short answers" });
    expect(service.backend).toBe("in-memory");
  });

  it("overwrites an existing key", async () => {
    await service.set("user-a", "name", "Aylin");
    await service.set("user-a", "name", "Aylin Rahman");
    expect(await service.get("user-a")).toEqual({ name: "Aylin Rahman" });
  });

  it("isolates profiles between users", async () => {
    await service.set("user-a", "name", "Aylin");
    await service.set("user-b", "name", "Sam");
    expect((await service.get("user-a")).name).toBe("Aylin");
    expect((await service.get("user-b")).name).toBe("Sam");
  });

  it("returns an empty profile for a user with nothing stored", async () => {
    expect(await service.get("unknown-user")).toEqual({});
  });

  it("normalises keys to lowercase and collapses whitespace in values", async () => {
    await service.set("user-a", "  Interests ", "  hiking,   tea  ");
    expect(await service.get("user-a")).toEqual({ interests: "hiking, tea" });
  });

  it("removes a stored detail", async () => {
    await service.set("user-a", "name", "Aylin");
    expect(await service.remove("user-a", "NAME")).toBe(true);
    expect(await service.get("user-a")).toEqual({});
    expect(await service.remove("user-a", "name")).toBe(false);
  });

  it("rejects sensitive profile keys", async () => {
    await expect(service.set("user-a", "age", "30")).rejects.toThrow(InputValidationError);
    await expect(service.set("user-a", "phone", "555-1234")).rejects.toThrow(InputValidationError);
    await expect(service.set("user-a", "religion", "x")).rejects.toThrow(InputValidationError);
    expect(await service.get("user-a")).toEqual({});
  });

  it("rejects malformed keys", async () => {
    await expect(service.set("user-a", "", "value")).rejects.toThrow(InputValidationError);
    await expect(service.set("user-a", "not a key", "value")).rejects.toThrow(InputValidationError);
    await expect(service.set("user-a", "averyveryverylongkeyvaluehere", "value")).rejects.toThrow(
      InputValidationError,
    );
  });

  it("rejects empty and oversized values", async () => {
    await expect(service.set("user-a", "name", "   ")).rejects.toThrow(InputValidationError);
    await expect(service.set("user-a", "name", "x".repeat(201))).rejects.toThrow(
      InputValidationError,
    );
  });

  it("caps the number of stored details", async () => {
    for (let index = 0; index < MAX_PROFILE_KEYS; index += 1) {
      await service.set("user-a", `key${index}`, "value");
    }
    await expect(service.set("user-a", "one-more", "value")).rejects.toThrow(InputValidationError);
    await service.set("user-a", "key0", "updated");
    expect((await service.get("user-a")).key0).toBe("updated");
  });
});
