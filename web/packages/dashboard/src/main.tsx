import "@garmahat/shared/theme.css";
import "./dashboard.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";
import { startOfferRace, startScenario } from "./mocks/dashStore";

async function boot() {
  const { worker } = await import("./mocks/browser");
  startScenario();
  startOfferRace();
  await worker.start({ onUnhandledFrame: "bypass", quiet: true });
  createRoot(document.getElementById("root")!).render(
    <StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>,
  );
}
void boot();
