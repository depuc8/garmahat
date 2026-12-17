import hashlib
import logging

from garmahat.contracts.inbound_message import InboundMessage


def handle(message: InboundMessage) -> None:
    channel = "Simulated phone" if message.channel == "fake" else "WhatsApp"
    digest = hashlib.sha256(message.channel_message_id.encode()).hexdigest()
    logging.getLogger(__name__).info("Intake stub (%s) message_id_hash=%s", channel, digest)
