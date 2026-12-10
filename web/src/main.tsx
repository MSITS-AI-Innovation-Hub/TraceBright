import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/public-sans/wght.css";
import "@fontsource-variable/public-sans/wght-italic.css";
import "@fontsource-variable/literata/wght.css";
import "@fontsource-variable/literata/wght-italic.css";
import { App } from "./App";
import { getKey } from "./api/client";
import { screenFor } from "./lib/ahead";
import { parseRoute } from "./lib/router";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/desk.css";
import "./styles/sheet.css";
import "./styles/light.css";
import "./styles/stage.css";
import "./styles/show.css";
import "./styles/pages.css";
import "./styles/quotes.css";
import "./styles/home.css";

// The screen the address opens has its code fetched before the first paint (at most a moment), so a reload draws it
// whole from what the page kept, never a placeholder first.
const draw = () =>
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  );
const route = parseRoute(window.location.hash);
if (route.page === "home" || !getKey()) draw();
else void Promise.race([screenFor(route), new Promise((done) => setTimeout(done, 600))]).then(draw);
