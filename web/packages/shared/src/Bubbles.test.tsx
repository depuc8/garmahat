import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SimClient } from "./client";
import { MessageBubble } from "./components/Bubbles";
import type { SimMessage } from "./types";

const msg = (kind: string, payload: unknown, id = "m1"): SimMessage => ({
  phoneId: "p1", id, direction: "out", kind, payload: JSON.stringify(payload), at: "2026-12-17T10:00:00Z",
});
const actions = () => ({ onTap: vi.fn(), onShareLocation: vi.fn() });

describe("bubbles", () => {
  it("renders max 3 buttons with truncated titles and taps with exact id and message", async () => {
    const a = actions();
    const m = msg("interactive_buttons", {
      body: "Pick", buttons: [
        { id: "id-1", title: "This title is far too long to fit" }, { id: "id-2", title: "Two" },
        { id: "id-3", title: "Three" }, { id: "id-4", title: "Four" },
      ],
    });
    render(<MessageBubble message={m} actions={a} />);
    expect(screen.getAllByRole("button")).toHaveLength(3);
    const first = screen.getAllByRole("button")[0]!;
    expect(Array.from(first.textContent ?? "").length).toBeLessThanOrEqual(20);
    await userEvent.click(first);
    expect(a.onTap).toHaveBeenCalledWith(m, { id: "id-1", title: first.textContent });
  });

  it("renders a list sheet with max 10 rows", async () => {
    const a = actions();
    const rows = Array.from({ length: 12 }, (_, i) => ({ id: `r${i}`, title: `Row ${i}`, description: "d" }));
    render(<MessageBubble message={msg("interactive_list", { body: "b", button: "Options", rows })} actions={a} />);
    await userEvent.click(screen.getByRole("button", { name: /Options/ }));
    expect(screen.getAllByRole("listitem")).toHaveLength(10);
    await userEvent.click(screen.getByRole("button", { name: /Row 3/ }));
    expect(a.onTap).toHaveBeenCalledWith(expect.anything(), expect.objectContaining({ id: "r3", title: "Row 3" }));
  });

  it("loads one signed URL for audio bubbles without a local upload", async () => {
    const url = "https://media.example.test/outcome.ogg";
    const fetchImpl = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({
      data: { simMediaUrl: JSON.stringify({ url, expiresAt: new Date(Date.now() + 300_000).toISOString() }) },
    })));
    const client = new SimClient({ fetchImpl });
    const mediaKey = "out/c/NOT_FOUND/en-IN.ogg";
    render(<>
      <MessageBubble message={msg("audio", { mediaKey })} actions={actions()} client={client} />
      <MessageBubble message={msg("audio", { mediaKey }, "m2")} actions={actions()} client={client} />
    </>);
    expect(screen.getAllByText("Loading audio…")).toHaveLength(2);
    const players = await screen.findAllByLabelText("Voice message");
    expect(players).toHaveLength(2);
    expect(players.map(p => p.getAttribute("src"))).toEqual([url, url]);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(JSON.parse(String(fetchImpl.mock.calls[0]?.[1]?.body))).toMatchObject({
      query: expect.stringContaining("simMediaUrl"),
      variables: { phoneId: "p1", mediaKey },
    });
  });

  it("shows audio unavailable when signing fails", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(new Error("Unauthorized"));
    render(<MessageBubble message={msg("audio", { mediaKey: "out/c/NOT_FOUND/en-IN.ogg" })}
      actions={actions()} client={new SimClient({ fetchImpl })} />);
    expect(await screen.findByText("Audio unavailable")).toBeInTheDocument();
    expect(screen.queryByLabelText("Voice message")).toBeNull();
  });

  it("location request button opens the picker callback", async () => {
    const a = actions();
    render(<MessageBubble message={msg("location_request", { body: "Where?" })} actions={a} />);
    await userEvent.click(screen.getByRole("button", { name: /Send location/ }));
    expect(a.onShareLocation).toHaveBeenCalled();
  });
});
