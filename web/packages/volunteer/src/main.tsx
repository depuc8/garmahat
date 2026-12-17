import "@garmahat/shared/theme.css";
import "./volunteer.css";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { auth, client, mocked, subscribe } from "./config";
import { queueOffer } from "./mocks/store";

async function boot() {
  if (mocked) {
    const { worker } = await import("./mocks/browser");
    await worker.start({ onUnhandledFrame: "bypass", quiet: true, serviceWorker: { url: `${import.meta.env.BASE_URL}mockServiceWorker.js` } });
  }
  createRoot(document.getElementById("root")!).render(
    <StrictMode><App auth={auth} client={client} subscribe={subscribe} demoOffer={mocked ? () => queueOffer() : undefined} /></StrictMode>,
  );
}
void boot();
