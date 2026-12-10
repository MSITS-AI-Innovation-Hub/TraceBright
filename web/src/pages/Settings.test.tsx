// Settings: one switch, AWS models, shown only where the deployment allows a choice, off by default, and no step
// to confirm either way.
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { ApiError, type Client } from "../api/client";
import { renderWith, sampleClient } from "../test/render";
import { Settings } from "./Settings";

describe("settings", () => {
  it("offers AWS models off, with one short line, and switches either way at once", async () => {
    const { client } = renderWith(<Settings />);
    const toggle = await screen.findByRole("switch", { name: "AWS models" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toHaveAccessibleDescription("Drafts use the models on the agency's AWS account.");
    expect(document.body).not.toHaveTextContent(/OpenRouter|outside/i);
    await userEvent.click(toggle);
    expect(await screen.findByRole("switch", { name: "AWS models", checked: true })).toBeInTheDocument();
    expect(screen.queryByRole("alertdialog")).toBeNull();
    // The server's `on` is the newer models: the opposite of the switch.
    expect((await client.getSettings()).outside_models.on).toBe(false);
    await userEvent.click(screen.getByRole("switch", { name: "AWS models" }));
    expect(await screen.findByRole("switch", { name: "AWS models", checked: false })).toBeInTheDocument();
    expect((await client.getSettings()).outside_models.on).toBe(true);
  });

  it("shows a refusal in the server's own words", async () => {
    const client = sampleClient();
    const refusing = {
      ...client,
      setOutsideModels: async () => {
        throw new ApiError(409, "The models cannot be switched right now.");
      },
    } as Client;
    renderWith(<Settings />, refusing);
    await userEvent.click(await screen.findByRole("switch", { name: "AWS models" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("The models cannot be switched right now.");
    expect(screen.getByRole("switch", { name: "AWS models" })).toHaveAttribute("aria-checked", "false");
  });

  it("runs the check before a demo only when asked, and again on request", async () => {
    const client = sampleClient();
    let asked = 0;
    const counting = {
      ...client,
      getPreflight: async () => {
        asked += 1;
        return client.getPreflight();
      },
    } as Client;
    renderWith(<Settings />, counting);
    const part = await screen.findByRole("region", { name: "Check before a demo" });
    expect(part).toHaveTextContent("Models, runtime, search, library, today's drafts, the last run.");
    expect(asked).toBe(0);
    await userEvent.click(within(part).getByRole("button", { name: "Run check" }));
    expect(await within(part).findByText("Ready for a demo, with 1 thing to note below.")).toBeInTheDocument();
    expect(within(part).getAllByRole("listitem")).toHaveLength(9);
    await userEvent.click(within(part).getByRole("button", { name: "Check again" }));
    expect(asked).toBe(2);
  });

  it("shows no models switch where the deployment offers no choice", async () => {
    const client = { ...sampleClient(), getSettings: async () => ({ outside_models: { allowed: false, on: false } }) } as Client;
    renderWith(<Settings />, client);
    await screen.findByRole("switch", { name: "Classic report view" });
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getAllByRole("switch")).toHaveLength(1);
  });

  it("offers the classic report view, off, remembered on this computer", async () => {
    renderWith(<Settings />);
    const toggle = await screen.findByRole("switch", { name: "Classic report view" });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(toggle).toHaveAccessibleDescription("Reports open as before, with the light table. On this computer only.");
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(localStorage.getItem("tracebright.reportView")).toBe("classic");
    await userEvent.click(toggle);
    expect(localStorage.getItem("tracebright.reportView")).toBeNull();
  });
});
