import { afterEach, describe, expect, it, vi } from "vitest";
import { land, noteFlight } from "./flight";

function fakeAnimate() {
  const calls: Keyframe[][] = [];
  const anims: { onfinish: (() => void) | null }[] = [];
  (HTMLElement.prototype as unknown as { animate: unknown }).animate = vi.fn(function (frames: Keyframe[]) {
    calls.push(frames);
    const a = { onfinish: null as (() => void) | null, oncancel: null };
    anims.push(a);
    return a;
  });
  return { calls, anims };
}

describe("the request's move into the opening line", () => {
  afterEach(() => {
    delete (HTMLElement.prototype as unknown as { animate?: unknown }).animate;
    document.body.innerHTML = "";
  });

  it("moves a copy from the box onto the line, then shows the line itself", () => {
    const { calls, anims } = fakeAnimate();
    const box = document.createElement("textarea");
    document.body.appendChild(box);
    noteFlight(box, "Draft a procedure");
    const line = document.createElement("p");
    line.textContent = "“Draft a procedure”";
    document.body.appendChild(line);
    land(line, "“Draft a procedure”");
    expect(calls).toHaveLength(1);
    expect(line.style.opacity).toBe("0");
    expect(document.querySelectorAll("p").length).toBe(2);
    anims[0].onfinish!();
    expect(line.style.opacity).toBe("");
    expect(document.querySelectorAll("p").length).toBe(1);
  });

  it("does nothing for a run opened any other way, or under reduced motion", () => {
    const { calls } = fakeAnimate();
    const line = document.createElement("p");
    document.body.appendChild(line);
    land(line, "“Opened from Recent drafts”");
    window.matchMedia = ((q: string) => ({ matches: q.includes("reduce"), addEventListener() {}, removeEventListener() {} })) as unknown as typeof window.matchMedia;
    noteFlight(document.createElement("textarea"), "A request");
    land(line, "“A request”");
    expect(calls).toHaveLength(0);
    delete (window as unknown as { matchMedia?: unknown }).matchMedia;
  });
});
