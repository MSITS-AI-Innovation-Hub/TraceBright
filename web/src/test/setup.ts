import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";
import { forgetAhead } from "../lib/ahead";

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  forgetAhead();
  localStorage.setItem("tracebright.key", "sample");
  window.location.hash = "";
  Element.prototype.scrollIntoView = function scrollIntoView() {};
  Element.prototype.scrollTo = function scrollTo(this: Element, options?: ScrollToOptions | number) {
    if (typeof options === "object" && options?.top !== undefined) (this as HTMLElement).scrollTop = options.top;
  } as Element["scrollTo"];
  window.scrollTo = (() => {}) as typeof window.scrollTo;
});

afterEach(() => cleanup());
