import "@garmahat/shared/theme.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { App } from "./App";

async function boot() {
  const { worker } = await import("./mocks/browser");
  await worker.start({ onUnhandledFrame: "bypass", quiet: true });
  createRoot(document.getElementById("root")!).render(
    <StrictMode><BrowserRouter><App /></BrowserRouter></StrictMode>,
  );
}
void boot();
