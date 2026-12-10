// What made a draft, in a few words: its mode and the models used, and never where they ran.
import { describe, expect, it } from "vitest";
import { rememberModelLabels } from "../api/messages";
import type { RunStatus } from "../api/types";
import { madeLabel, madeMode, modelNames, modelsWords } from "./madeWith";
import { againInput, costShort, currentModeId, modeName } from "./modes";

const OPUS = "us.anthropic.claude-opus-4-6-v1";
const SONNET = "us.anthropic.claude-sonnet-4-6";
const run = (models: Record<string, Record<string, { provider?: "aws" | "openrouter" }>>, mode: string | null = "quality") =>
  ({
    model: Object.keys(models.writer ?? {})[0] ?? null,
    models: Array.from(new Set(Object.values(models).flatMap((m) => Object.keys(m)))),
    mode,
    usage: { by_role: Object.fromEntries(Object.entries(models).map(([role, m]) => [role, { cost_usd: 0.1, models: m }])) },
  }) as unknown as RunStatus;

describe("what made a draft", () => {
  it("takes the models' names as the server gives them, with the mode beside them", () => {
    const status = { ...run({ writer: { [SONNET]: {} } }, "expert"), model_names: ["Sonnet 5.5", "Haiku 5.5"] } as RunStatus;
    expect(modelNames(null, status)).toEqual(["Sonnet 5.5", "Haiku 5.5"]);
    expect(madeLabel(null, status)).toBe("Expert · Models: Sonnet 5.5, Haiku 5.5");
    // The draft's own list wins over the run's.
    expect(madeLabel({ model: SONNET, mode: "professional", model_names: ["Haiku 5.5"] }, status)).toBe("Professional · Model: Haiku 5.5");
  });

  it("builds the names of an older draft from its models' labels, each once, without the word Claude", () => {
    const status = run({ lead: { [OPUS]: {} }, researcher: { [SONNET]: {} }, writer: { [OPUS]: {} } });
    expect(modelNames(null, status)).toEqual(["Opus 4.6", "Sonnet 4.6"]);
    expect(madeLabel(null, status)).toBe("Expert · Models: Opus 4.6, Sonnet 4.6");
    rememberModelLabels([{ model_id: "openrouter/anthropic/claude-haiku-5.5", label: "Claude Haiku 5.5" }]);
    const outside = run({ writer: { "openrouter/anthropic/claude-haiku-5.5": { provider: "openrouter" } } }, "balanced");
    expect(madeLabel(null, outside)).toBe("Professional · Model: Haiku 5.5");
    expect(madeLabel(null, outside)).not.toMatch(/OpenRouter|AWS|outside/i);
  });

  it("reads older mode ids as today's modes, and a draft made before modes as none", () => {
    expect(["quality", "balanced", "low_cost", "expert", "professional", null].map(currentModeId)).toEqual(["expert", "professional", "professional", "expert", "professional", null]);
    expect(modeName("low_cost")).toBe("Professional");
    expect(madeMode({ model: OPUS, models: [OPUS] }, { model: OPUS, models: [OPUS], usage: null } as unknown as RunStatus)).toBeNull();
    expect(madeLabel({ model: OPUS, models: [OPUS] }, { model: OPUS, models: [OPUS], usage: null } as unknown as RunStatus)).toBe("Model: Opus 4.6");
    expect(modelsWords([])).toBe("");
  });

  it("tries a draft again in the same mode, by today's ids, and on the models in force", () => {
    expect(againInput({ request: "Draft it", mode: "quality", usage: null })).toEqual({ request: "Draft it", mode: "expert" });
    expect(againInput({ request: "Draft it", mode: "professional", usage: null })).toEqual({ request: "Draft it", mode: "professional" });
    expect(againInput({ request: "Draft it", mode: null, usage: null })).toEqual({ request: "Draft it" });
  });
});

describe("a mode's cost", () => {
  it("is whole cents under a dollar and dollars from a dollar", () => {
    expect([0.07, 0.53, 0.744, 0.995, 1, 1.5, 1.404].map(costShort)).toEqual(["7¢", "53¢", "74¢", "$1.00", "$1.00", "$1.50", "$1.40"]);
    expect(costShort(null)).toBeNull();
  });
});
