import "@garmahat/shared/theme.css";
import "./report.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { api, MESSAGE_US_URL, mocked } from "./config";

async function boot() {
  if (mocked) {
    const { worker } = await import("./mocks/browser");
    await worker.start({ onUnhandledFrame: "bypass", quiet: true });
  }
  createRoot(document.getElementById("root")!).render(
    <StrictMode><App api={api} mocked={mocked} messageUsUrl={MESSAGE_US_URL} /></StrictMode>,
  );
}
void boot();
