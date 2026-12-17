from contextlib import closing
from dataclasses import dataclass, field
from typing import Literal, Protocol

from botocore.client import BaseClient

SpeechLanguage = Literal["hi-IN", "en-IN"]


class Polly(Protocol):
    def synthesize(self, text: str, lang: SpeechLanguage) -> bytes: ...


@dataclass(frozen=True)
class AwsPolly:
    client: BaseClient

    def synthesize(self, text: str, lang: SpeechLanguage) -> bytes:
        response = self.client.synthesize_speech(
            Text=text, LanguageCode=lang, Engine="neural", VoiceId="Kajal", OutputFormat="ogg_opus"
        )
        with closing(response["AudioStream"]) as stream:
            return stream.read()


@dataclass
class FakePolly:
    audio: bytes = b"OggS"
    calls: list[tuple[str, SpeechLanguage]] = field(default_factory=list)

    def synthesize(self, text: str, lang: SpeechLanguage) -> bytes:
        self.calls.append((text, lang))
        return self.audio
