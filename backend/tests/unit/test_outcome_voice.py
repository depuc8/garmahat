import json
from unittest.mock import Mock

import pytest

from garmahat.adapters.polly import FakePolly
from garmahat.services import messenger


@pytest.fixture
def scenario(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock, Mock, FakePolly]:
    table, s3, invoke = Mock(), Mock(), Mock()
    polly = FakePolly()
    reporter = {"language": "hi-Latn"}
    table.get_item.return_value = {"Item": reporter}
    repo = Mock()
    repo.read_item.return_value = reporter
    monkeypatch.setattr(messenger, "repository", lambda: repo)
    monkeypatch.setattr(messenger.boto3, "resource", lambda _: Mock(Table=lambda _: table))
    monkeypatch.setattr(
        messenger.boto3, "client", lambda name: {"s3": s3, "lambda": invoke, "polly": None}[name]
    )
    monkeypatch.setattr(messenger, "AwsPolly", lambda _: polly)
    monkeypatch.setenv("MESSENGER_ARN", "messenger")
    monkeypatch.setenv("AUDIO_OUT_BUCKET", "audio")
    monkeypatch.delenv("OUTCOME_VOICE_NOTE", raising=False)

    def list_audio(*, Bucket: str, Prefix: str) -> dict:
        assert Bucket == "audio"
        return {
            "Contents": [
                {"Key": call.kwargs["Key"]}
                for call in s3.put_object.call_args_list
                if call.kwargs["Key"].startswith(Prefix)
            ]
        }

    s3.list_objects_v2.side_effect = list_audio
    return table, s3, invoke, polly


def queue_outcome(table: Mock, invoke: Mock) -> dict:
    messenger.contact(
        table,
        {"id": "p", "channel": "sim"},
        "reporter",
        "reporter.closed",
        "offer",
        {"case_id": "c", "case_ref": "GM-0042"},
        outcomes=["NOT_FOUND"],
    )
    assert invoke.invoke.call_args.kwargs["InvocationType"] == "Event"
    return json.loads(invoke.invoke.call_args.kwargs["Payload"])


def bubbles(table: Mock) -> list[dict]:
    rows = (call.kwargs["Item"] for call in table.put_item.call_args_list)
    return [row for row in rows if row["PK"] == "SIMPHONE#p"]


@pytest.mark.parametrize(("lang", "polly_lang"), [("hi-Latn", "hi-IN"), ("en", "en-IN")])
def test_outcome_text_then_cached_audio(
    scenario: tuple[Mock, Mock, Mock, FakePolly], lang: str, polly_lang: str
) -> None:
    table, s3, invoke, polly = scenario
    table.get_item.return_value["Item"]["language"] = lang
    event = queue_outcome(table, invoke)
    assert [row["kind"] for row in bubbles(table)] == ["text"]
    messenger.handler(event, None)
    text, audio = bubbles(table)
    assert (text["kind"], audio["kind"]) == ("text", "audio")
    catalogue = messenger.CATALOGUE["reporter.closed"]
    assert json.loads(text["payload"])["text"] == catalogue[lang]
    assert polly.calls == [(catalogue["hi-Deva" if lang == "hi-Latn" else "en"], polly_lang)]
    key = json.loads(audio["payload"])["mediaKey"]
    assert key == f"out/c/NOT_FOUND/{polly_lang}.ogg"
    s3.put_object.assert_called_once_with(
        Bucket="audio", Key=key, Body=polly.audio, ContentType="audio/ogg", IfNoneMatch="*"
    )

    class AlreadySent(Exception):
        pass

    table.meta.client.exceptions.ConditionalCheckFailedException = AlreadySent

    def duplicate_receipt(*, Item: dict, **kwargs: object) -> None:
        assert Item["PK"].endswith(":voice")
        raise AlreadySent

    table.put_item.side_effect = duplicate_receipt
    table.get_item.return_value = {"Item": {"status": "SENT", "messageId": audio["id"]}}
    messenger.handler(event, None)
    assert len(polly.calls) == 1
    s3.put_object.assert_called_once()
    assert len(bubbles(table)) == 2


@pytest.mark.parametrize("failure", ["polly", "s3", "disabled"])
def test_audio_unavailable_keeps_text(
    scenario: tuple[Mock, Mock, Mock, FakePolly],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    table, s3, invoke, polly = scenario
    if failure == "polly":
        monkeypatch.setattr(polly, "synthesize", Mock(side_effect=RuntimeError("private text")))
    elif failure == "s3":
        s3.put_object.side_effect = RuntimeError("private text")
    else:
        monkeypatch.setenv("OUTCOME_VOICE_NOTE", "false")

    messenger.handler(queue_outcome(table, invoke), None)
    assert [row["kind"] for row in bubbles(table)] == ["text"]
    assert "private text" not in caplog.text
    if failure == "disabled":
        assert not polly.calls
        s3.list_objects_v2.assert_not_called()
    else:
        assert "outcome.voice_failed caseId=c" in caplog.text


def test_eum_uploads_ogg_before_sending_voice(monkeypatch: pytest.MonkeyPatch) -> None:
    from garmahat.adapters.channel import Rendered
    from garmahat.adapters.eum_social import EumSocialAdapter

    client, s3 = Mock(), Mock()
    s3.generate_presigned_url.return_value = "https://s3.test/audio"
    client.post_whatsapp_message_media.return_value = {"mediaId": "audio-id"}
    client.send_whatsapp_message.return_value = {"messageId": "wamid.test"}
    monkeypatch.setattr("garmahat.adapters.eum_social.whatsapp_number", lambda _: "910000000000")
    adapter = EumSocialAdapter(client, "origin", "v22.0", "audio", s3=s3)
    key = "out/c/NOT_FOUND/hi-IN.ogg"
    assert adapter.send("910000000000", Rendered("audio", {"mediaKey": key, "voice": True})) == (
        "wamid.test"
    )
    s3.generate_presigned_url.assert_called_once_with(
        "get_object", Params={"Bucket": "audio", "Key": key}, ExpiresIn=120
    )
    client.post_whatsapp_message_media.assert_called_once_with(
        originationPhoneNumberId="origin",
        sourceS3PresignedUrl={
            "url": "https://s3.test/audio",
            "headers": {"Content-Type": "audio/ogg"},
        },
    )
    assert [call[0] for call in client.mock_calls] == [
        "post_whatsapp_message_media",
        "send_whatsapp_message",
    ]
    assert json.loads(client.send_whatsapp_message.call_args.kwargs["message"])["audio"] == {
        "id": "audio-id",
        "voice": True,
    }
