from ulid import ULID

from .channel import ChannelAdapter, Rendered


class FakeAdapter(ChannelAdapter):
    def __init__(self) -> None:
        self.sent: list[tuple[str, Rendered]] = []
        self.read: set[str] = set()

    def send(self, to: str, message: Rendered, case_ref: str | None = None) -> str:
        self.sent.append((to, message))
        return str(ULID())

    def fetch_media(self, media_id: str, dest_key: str) -> str:
        return dest_key

    def mark_read(self, message_id: str) -> None:
        self.read.add(message_id)
