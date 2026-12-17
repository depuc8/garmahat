from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from garmahat.adapters.channel import OutboundMessage, PartyRef
from garmahat.adapters.eum_social import EumSocialAdapter
from garmahat.adapters.sim import SimAdapter
from garmahat.services import messenger

PARTY = PartyRef("p", "reporter", "sim", "hi-Deva")


def test_catalogue() -> None:
    buttons = messenger.render(
        OutboundMessage(PARTY, "reporter.followup.RESP", "k", {"case_id": "c"})
    )
    assert buttons.payload["buttons"][0] == {"id": "F|R|c|RESP|Y", "title": "हाँ"}
    menu = messenger.render(
        OutboundMessage(PARTY, "volunteer.outcome", "k", {"case_id": "c", "epoch": "1"})
    )
    assert menu.payload["rows"][0]["id"] == "U|R|c|1|ITEMS_GIVEN"


@pytest.mark.parametrize(
    ("kind", "count", "length"), [("buttons", 4, 1), ("buttons", 1, 21), ("list", 11, 1)]
)
def test_render_limits(monkeypatch: pytest.MonkeyPatch, kind: str, count: int, length: int) -> None:
    key = "buttons" if kind == "buttons" else "rows"
    choices = [{"id": str(i), "title": {"hi-Deva": "a" * length}} for i in range(count)]
    monkeypatch.setitem(
        messenger.CATALOGUE, "test", {"hi-Deva": "body", "kind": kind, key: choices}
    )
    with pytest.raises(ValueError, match="choice"):
        messenger.render(OutboundMessage(PARTY, "test", "k"))


def test_guardrails() -> None:
    client = Mock()
    adapter = EumSocialAdapter(client, "origin", "v1", "media")
    now = datetime.now(UTC)
    party = PartyRef("p", "volunteer", "whatsapp", last_message_at=now)
    for number in ("+91 00000 00000", "910000009999"):
        with pytest.raises(ValueError, match="simulated"):
            adapter.send_text(number, "test")
        with pytest.raises(ValueError, match="simulated"):
            messenger.send(OutboundMessage(party, "reporter.ack", "k"), None, {}, number=number)
    with pytest.raises(PermissionError, match="Drill"):
        messenger.send(
            OutboundMessage(party, "reporter.ack", "k", mode="drill", drill_id="d"), None, {}
        )
    client.send_whatsapp_message.assert_not_called()


def test_window() -> None:
    now = datetime.now(UTC)
    assert not messenger.window_open(None, now)
    assert not messenger.window_open(now - timedelta(days=1), now)
    assert messenger.window_open(now - timedelta(days=1, seconds=-1), now)


def test_media_routing() -> None:
    client = Mock()
    SimAdapter(None, client, "sim", "media").fetch_media("sim-sim/p/clip", "audio/clip")
    client.copy_object.assert_called_once_with(
        CopySource={"Bucket": "sim", "Key": "sim/p/clip"}, Bucket="media", Key="audio/clip"
    )
    adapter = EumSocialAdapter(client, "origin", "v1", "media")
    adapter.fetch_media("123", "audio/")
    client.get_whatsapp_message_media.assert_called_once_with(
        mediaId="123",
        originationPhoneNumberId="origin",
        destinationS3File={"bucketName": "media", "key": "audio/"},
    )


def test_text_shows_short_ref_but_buttons_keep_case_id() -> None:
    to = PartyRef("vol-1", "volunteer", "sim", "en")
    params = {
        "case_id": "01CASE",
        "case_ref": "GM-0042",
        "epoch": "1",
        "round": "1",
        "volunteer_id": "vol-1",
        "need": "1 × blanket",
        "place": "900 m",
        "minutes": "12",
    }
    rendered = messenger.render(OutboundMessage(to, "volunteer.offer", "r1", params))
    assert "GM-0042" in rendered.payload["body"] and "01CASE" not in rendered.payload["body"]
    assert all("|01CASE|" in b["id"] for b in rendered.payload["buttons"])


def test_closed_window_bed_prompt(monkeypatch: pytest.MonkeyPatch) -> None:
    import json

    from garmahat.adapters import eum_social

    client = Mock()
    client.send_whatsapp_message.return_value = {"messageId": "sent"}
    adapter = EumSocialAdapter(client, "origin", "v1", "media")
    party = PartyRef("p", "caretaker", "whatsapp", "hi-Deva")
    msg = OutboundMessage(party, "volunteer.bed_prompt", "k", {"shelter": "Women Shelter"})
    monkeypatch.setattr(messenger, "whatsapp_number", lambda _: "mock")
    monkeypatch.setattr(eum_social, "whatsapp_number", lambda _: "mock")
    monkeypatch.setattr(messenger, "deliver_once", lambda table, key, deliver: deliver())
    assert messenger.send(msg, None, {"whatsapp": adapter}) == "sent"
    body = json.loads(client.send_whatsapp_message.call_args.kwargs["message"])
    assert body["type"] == "template"
    assert body["template"]["name"] == "gm_bed_prompt_v1"
    assert body["template"]["components"][0]["parameters"][0]["text"] == "Women Shelter"
