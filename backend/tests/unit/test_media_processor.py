import io
import json
from unittest.mock import Mock

from botocore.exceptions import ClientError

from garmahat.adapters.sim import SimAdapter
from garmahat.handlers.media_processor import collect, start

REPORT = {
    "caseId": "case",
    "reportId": "message",
    "media": {"channel_media_id": "sim-sim-media/phone/clip"},
}


def test_sim_voice_copy_and_batch_start() -> None:
    s3, transcribe = Mock(), Mock()
    adapter = SimAdapter(None, s3, "sim", "media")
    assert start(adapter, transcribe, "media", "data-key", REPORT) == "case-message"
    s3.copy_object.assert_called_once_with(
        CopySource={"Bucket": "sim", "Key": "sim-media/phone/clip"},
        Bucket="media",
        Key="media/case/message/audio",
    )
    transcribe.start_transcription_job.assert_called_once_with(
        TranscriptionJobName="case-message",
        Media={"MediaFileUri": "s3://media/media/case/message/audio"},
        IdentifyMultipleLanguages=True,
        LanguageOptions=["hi-IN", "en-IN"],
        OutputBucketName="media",
        OutputKey="text/transcribe/case-message.json",
        OutputEncryptionKMSKeyId="data-key",
    )


def test_whatsapp_fetch_and_idempotent_job_start() -> None:
    class Conflict(Exception):
        pass

    adapter = Mock()
    adapter.fetch_media.return_value = "media/case/message/audio"
    transcribe = Mock()
    transcribe.exceptions.ConflictException = Conflict
    transcribe.start_transcription_job.side_effect = [None, Conflict()]
    report = REPORT | {"media": {"channel_media_id": "wa123"}}
    assert start(adapter, transcribe, "media", "key", report) == "case-message"
    assert start(adapter, transcribe, "media", "key", report) == "case-message"
    adapter.fetch_media.assert_called_with("wa123", "media/case/message/audio")
    first, second = transcribe.start_transcription_job.call_args_list
    assert first == second


def word(text: str, end: str) -> dict:
    return {"type": "pronunciation", "end_time": end, "alternatives": [{"content": text}]}


def test_collect_cuts_at_two_minutes() -> None:
    s3, repo = Mock(), Mock()
    repo.get.return_value.state = "NEW"
    payload = {
        "results": {
            "items": [word("मदद", "118"), word("please", "120"), word("omitted", "120.1")],
            "transcripts": [{"transcript": "मदद please omitted"}],
        }
    }
    s3.get_object.return_value = {"Body": io.BytesIO(json.dumps(payload).encode())}
    collect(repo, s3, "media", repo.get.return_value, REPORT, completed=True)
    s3.get_object.assert_called_once_with(Bucket="media", Key="text/transcribe/case-message.json")
    attrs = repo.commit.call_args.args[1]["Update"]["ExpressionAttributeValues"]
    assert attrs[":text"] == {"S": "मदद please"}
    assert attrs[":cut"] == {"BOOL": True}
    assert attrs[":status"] == {"S": "complete"}
    collect(
        repo,
        s3,
        "media",
        repo.get.return_value,
        REPORT | {"transcriptStatus": "complete"},
        completed=True,
    )
    assert repo.commit.call_count == 1


def test_missing_transcript_flags_case() -> None:
    s3, repo = Mock(), Mock()
    case = repo.get.return_value
    case.state, case.flags = "NEW", ["OTHER"]
    s3.get_object.side_effect = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
    collect(repo, s3, "media", repo.get.return_value, REPORT, completed=True)
    repo.update.assert_called_once_with(case, {"state": "NEW", "flags": ["NEEDS_REVIEW", "OTHER"]})
    attrs = repo.commit.call_args.args[1]["Update"]["ExpressionAttributeValues"]
    assert attrs[":status"] == {"S": "unavailable"}


def test_eum_writes_to_the_exact_presigned_key() -> None:
    from garmahat.adapters.eum_social import EumSocialAdapter

    client, s3 = Mock(), Mock()
    s3.generate_presigned_url.return_value = "https://media.s3.example.invalid/object"
    adapter = EumSocialAdapter(client, "origin", "v1", "media", s3=s3)
    key = "media/case/message/audio"
    assert adapter.fetch_media("wa123", key) == key
    s3.generate_presigned_url.assert_called_once_with(
        "put_object",
        Params={"Bucket": "media", "Key": key},
        ExpiresIn=120,
    )
    client.get_whatsapp_message_media.assert_called_once_with(
        mediaId="wa123",
        originationPhoneNumberId="origin",
        destinationS3PresignedUrl={"url": "https://media.s3.example.invalid/object", "headers": {}},
    )
