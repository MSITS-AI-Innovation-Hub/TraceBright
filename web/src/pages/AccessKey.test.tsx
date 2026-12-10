import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { App } from "../App";
import { getKey } from "../api/client";
import { renderWith, sampleClient } from "../test/render";

describe("access key", () => {
  it("is asked for on the first visit and a wrong key is refused", async () => {
    localStorage.clear();
    renderWith(<App />);
    const box = await screen.findByLabelText("Enter the access key your team gave you.");
    await userEvent.type(box, "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByText("That key was not accepted.")).toBeInTheDocument();
    expect(getKey()).toBeNull();
  });

  it("opens the page once the key is accepted and keeps it", async () => {
    localStorage.clear();
    renderWith(<App />);
    await userEvent.type(await screen.findByLabelText("Enter the access key your team gave you."), "sample");
    await userEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByLabelText("What procedure do you need?")).toBeInTheDocument();
    expect(getKey()).toBe("sample");
  });

  it("goes back to the key screen when the server rejects the key later", async () => {
    let calls = 0;
    const client = sampleClient((inner) => async (url, init) => {
      calls += 1;
      if (calls > 1) return new Response("{}", { status: 401 });
      return inner(url, init);
    });
    renderWith(<App />, client);
    // The first request brings the home page; the next one, for another page, is refused.
    await screen.findByRole("heading", { level: 1, name: /What procedure do you need/ });
    window.location.hash = "#/lessons";
    await waitFor(() => expect(screen.getByLabelText("Enter the access key your team gave you.")).toBeInTheDocument());
    expect(screen.getByText("That key was not accepted.")).toBeInTheDocument();
  });
});
