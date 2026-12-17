import "@garmahat/shared/theme.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <main className="gm-soon">
      <h1>Volunteer view</h1>
      <p className="gm-meta">Coming soon.</p>
    </main>
  </StrictMode>,
);
