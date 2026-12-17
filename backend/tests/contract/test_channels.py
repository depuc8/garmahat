"""CT-EUM and CT-SIM use identical parsing for recorded-shape and simulated events."""

import hmac
import json
from pathlib import Path

import pytest

from garmahat.adapters.eum_social import parse
from garmahat.adapters.sim import build_inbound_event
from garmahat.contracts.envelope import EventEnvelope
from garmahat.contracts.inbound_message import InboundMessage

FIXTURES = Path(__file__).parents[1] / "fixtures/eum"
PHONE = {"number": "+91 00000 00001"}
CASES = {
    "text": ({"text": "Help"}, {"text": "Help"}),
    "location": (
        {"location": {"lat": 25.6, "lng": 85.1}, "locationName": "Gate"},
        {"location": {"lat": 25.6, "lng": 85.1, "name": "Gate", "source": "whatsapp_pin"}},
    ),
    "audio": (
        {"mediaKey": "clip", "mimeType": "audio/ogg"},
        {"media": {"channel_media_id": "123", "mime_type": "audio/ogg", "is_voice": True}},
    ),
    "image": (
        {"mediaKey": "pic", "mimeType": "image/jpeg"},
        {"media": {"channel_media_id": "345", "mime_type": "image/jpeg", "is_voice": False}},
    ),
    "button_reply": (
        {
            "interactiveId": "F|R|C1|RESP|Y",
            "interactiveTitle": "Yes",
            "contextMessageId": "wamid.ctx",
        },
        {"interactive": {"id": "F|R|C1|RESP|Y", "title": "Yes", "context_message_id": "wamid.ctx"}},
    ),
    "list_reply": (
        {
            "interactiveId": "U|R|C1|1|NOT_FOUND",
            "interactiveTitle": "Not found",
            "contextMessageId": "wamid.ctx",
        },
        {
            "interactive": {
                "id": "U|R|C1|1|NOT_FOUND",
                "title": "Not found",
                "context_message_id": "wamid.ctx",
            }
        },
    ),
}


@pytest.mark.parametrize("kind", CASES)
def test_eum_and_sim(kind: str) -> None:
    data, fields = CASES[kind]
    [actual] = parse(json.loads((FIXTURES / f"{kind}.json").read_text()), b"test")
    expected = InboundMessage(
        channel="whatsapp",
        channel_message_id="wamid." + kind,
        kind=kind,
        sender={"phone_hash": hmac.digest(b"test", b"+910000000001", "sha256").hex()},
        received_at="2026-12-17T06:15:00Z",
        sent_at=1797488000,
        **fields,
    )
    assert actual == expected
    event = build_inbound_event(PHONE, {"kind": kind, **data})
    [sim] = parse(event, b"test")
    assert isinstance(sim, InboundMessage) and sim.channel == "fake"
    assert sim.channel_message_id == "wamid.SIM." + event["messageId"]
    if expected.interactive:
        [tap] = parse(build_inbound_event(PHONE, {"kind": "interactive", **data}), b"test")
        assert tap.kind == kind and tap.interactive == expected.interactive
    if expected.media:
        expected.media.channel_media_id = "sim-" + data["mediaKey"]
    assert sim == expected.model_copy(
        update={
            k: getattr(sim, k) for k in ("channel", "channel_message_id", "sent_at", "received_at")
        }
    )


def test_status() -> None:
    [event] = parse(json.loads((FIXTURES / "status.json").read_text()), b"test")
    assert isinstance(event, EventEnvelope) and event.type == "inbound.status"
    assert event.payload == {"channel_message_id": "wamid.out", "status": "delivered"}
