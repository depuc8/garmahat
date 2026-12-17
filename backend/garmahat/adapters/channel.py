from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol


@dataclass(frozen=True)
class PartyRef:
    id: str
    role: str
    channel: Literal["sim", "whatsapp", "web"]
    language: str = "en"
    last_message_at: datetime | None = None
    drill_opt_in: bool = False


@dataclass(frozen=True)
class AudioAttachment:
    key: str


@dataclass(frozen=True)
class OutboundMessage:
    to: PartyRef
    key: str
    dedup_key: str
    params: Mapping[str, str] = field(default_factory=dict)
    mode: Literal["real", "drill"] = "real"
    drill_id: str | None = None
    case_ref: str | None = None
    interaction: Literal["location_request"] | None = None
    attachments: tuple[AudioAttachment, ...] = ()


@dataclass(frozen=True)
class Rendered:
    kind: str
    payload: dict

    def __post_init__(self) -> None:
        p = self.payload
        if self.kind in ("interactive_buttons", "interactive_list"):
            menu = self.kind == "interactive_list"
            choices = p["rows" if menu else "buttons"]
            if not 1 <= len(choices) <= (10 if menu else 3):
                raise ValueError("Invalid choice count")
            for choice in choices:
                if (
                    not 1 <= len(choice["title"]) <= (24 if menu else 20)
                    or not 1 <= len(choice["id"]) <= 256
                ):
                    raise ValueError("Invalid choice title or ID")
        if len(p.get("text", "")) > 4096 or len(p.get("body", "")) > 1024:
            raise ValueError("Message too long")


class ChannelAdapter(Protocol):
    def send(self, to: str, message: Rendered, case_ref: str | None = None) -> str: ...
    def fetch_media(self, media_id: str, dest_key: str) -> str: ...
    def mark_read(self, message_id: str) -> None: ...

    def send_text(self, to: str, text: str) -> str:
        return self.send(to, Rendered("text", {"text": text}))

    def send_buttons(self, to: str, body: str, buttons: list[dict]) -> str:
        return self.send(to, Rendered("interactive_buttons", {"body": body, "buttons": buttons}))

    def send_list(self, to: str, body: str, rows: list[dict], button: str = "Choose") -> str:
        return self.send(
            to, Rendered("interactive_list", {"body": body, "rows": rows, "button": button})
        )

    def send_location_request(self, to: str, body: str) -> str:
        return self.send(to, Rendered("location_request", {"body": body}))

    def send_audio(self, to: str, media_id: str) -> str:
        return self.send(to, Rendered("audio", {"mediaKey": media_id}))
